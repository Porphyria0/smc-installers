"""Offline tests of the release guide and the two 0.4.3 package layouts."""
import asyncio
from contextlib import asynccontextmanager
import hashlib
import json
from pathlib import Path
import tempfile
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import AsyncMock, Mock, patch

import core
import device
import diagnostics
import guided
import onboarding
import platform_tools
import workflow


def sample(**changes):
    return dict({'CFBundleIdentifier':core.GAME_PREFIX, 'CFBundleShortVersionString':'1.0.18257',
                 'CFBundleVersion':'2062603', 'UIFileSharingEnabled':True,
                 'LSSupportsOpeningDocumentsInPlace':True}, **changes)


@asynccontextmanager
async def using(value):
    yield value


class UpdateTests(unittest.TestCase):
    def test_guide_accessible_without_usb_or_files(self):
        with patch.object(device,'devices',side_effect=AssertionError), patch.object(core,'Context',side_effect=AssertionError):
            doc=onboarding.manual_text()
        for text in ('全能签','签名配置','开启文件访问','不会读取账号内容',
                     '我的 iPad','我的 iPhone',onboarding.FOLDER,onboarding.ACCOUNT,core.GAME_IPA,
                     '不要移动原件','不要发到群里',onboarding.BACKUPS,'24 项','不要开启多开'):
            self.assertIn(text,doc)
        for key,label in onboarding.NAV:
            self.assertIn('【'+label+'】',doc)
            self.assertIn(onboarding.page_text(key),doc)

    def test_lookup_names_have_deliberate_breaks(self):
        self.assertIn('\n随包乌鸦服版本为 1.0.18257，构建号为 2062603。',onboarding.page_text('check'))
        self.assertIn('\n将文件放回游戏目录第一层，名称必须为 smc_login.json。',onboarding.page_text('account'))
        self.assertIn('\n'+core.GAME_IPA+'\n',onboarding.page_text('sign'))

    def test_manifest_and_instructions_agree(self):
        manifest=core.load_manifest()
        self.assertEqual((core.VERSION,core.LOADER_VERSION),('0.4.3','2.4.5'))
        self.assertTrue(onboarding.compatible(sample(),manifest))
        self.assertEqual(manifest['compatible']['name'],core.GAME_IPA)
        for key in ('iloader','iloader_runtime'):
            self.assertEqual(manifest['tools'][key]['version'],core.LOADER_VERSION)
        self.assertEqual(len(manifest['expansion_files']),24)

    def test_missing_folder_and_account_have_distinct_help(self):
        for message in ('全能签开启文件访问','文件共享没开','我的 iPad 找不到游戏文件夹'):
            self.assertEqual(diagnostics.identify_error(message),'file_access')
        for message in ('全能签登录文件在哪','smc_login.json','如何备份账号'):
            self.assertEqual(diagnostics.identify_error(message),'account_location')
        self.assertEqual(diagnostics.identify_error('全能签游戏内扩展包下载失败'),'external_resources')

    def test_scan_refuses_zero_or_more_than_one_device(self):
        for ids in ([],['A','B']):
            with patch.object(device,'devices',new=AsyncMock(return_value=ids)), patch.object(device,'applications') as apps:
                with self.assertRaises(core.SetupError):asyncio.run(onboarding.scan_games())
                apps.assert_not_called()

    def scan(self,rows):
        with patch.object(device,'devices',new=AsyncMock(return_value=['A'])), \
             patch.object(device,'applications',new=AsyncMock(return_value={'apps':rows})):
            return asyncio.run(onboarding.scan_games())

    def test_scan_filters_lookalikes_and_keeps_exact_bundle(self):
        a=sample();b=sample(CFBundleIdentifier=core.GAME_PREFIX+'.TEAM')
        self.assertEqual(self.scan([a,b,sample(CFBundleIdentifier=core.GAME_PREFIX+'impostor')]),('A',[a,b]))
        self.assertIn(b['CFBundleIdentifier'],onboarding.choice_label(b))
        self.assertIn('2062603',onboarding.choice_label(b))
        with self.assertRaises(core.SetupError):self.scan([])
        with self.assertRaises(core.SetupError):self.scan([a,a])

    def test_scan_stops_at_unsupported_version_or_no_share(self):
        with patch.object(device,'check_account_location',new=AsyncMock()) as stat:
            for row in (sample(CFBundleVersion='0'),sample(CFBundleShortVersionString='old')):
                self.assertIn('没有访问',asyncio.run(onboarding.inspect_selected('A',row)))
            for flag in (False,None,'true',1):
                self.assertIn('无法判断',asyncio.run(onboarding.inspect_selected('A',sample(UIFileSharingEnabled=flag))))
            stat.assert_not_awaited()

    def test_statuses_do_not_claim_account_loss_or_contents(self):
        for status,needle in (('present','未打开文件'),('not_seen','本次没查到'),('unexpected','异常')):
            with patch.object(device,'check_account_location',new=AsyncMock(return_value=(status,False))):
                outcome=asyncio.run(onboarding.inspect_selected('A',sample()))
                self.assertIn(needle,outcome)
                self.assertIn('未确认系统',outcome)
                self.assertNotIn('账号丢失',outcome)

    def test_usb_only_and_no_implicit_pairing(self):
        client=Mock(udid='B',paired=True,close=AsyncMock())
        create=AsyncMock(return_value=client)
        with patch.dict('sys.modules',{'pymobiledevice3.lockdown':Mock(create_using_usbmux=create)}):
            with self.assertRaises(core.SetupError):asyncio.run(device.applications('A'))
        create.assert_awaited_once_with(serial='A',autopair=False,connection_type='USB')
        client.close.assert_awaited_once()

    def run_stat(self,stat,changed=None):
        app=Mock(spec=['stat']);app.stat=stat
        client=object();manifest=core.load_manifest()
        service=Mock(create=AsyncMock(return_value=using(app)))
        with patch.dict('sys.modules',{'pymobiledevice3.services.house_arrest':Mock(HouseArrestService=service)}), \
             patch.object(device,'connect',return_value=using(client)), \
             patch.object(device,'validate_game',new=AsyncMock(return_value=changed or sample())) as validate, \
             patch.object(core,'Context',side_effect=AssertionError),patch.object(device,'backup_account',side_effect=AssertionError):
            result=asyncio.run(device.check_account_location('A',core.GAME_PREFIX,manifest))
        validate.assert_awaited_once_with(client,core.GAME_PREFIX,manifest)
        service.create.assert_awaited_once_with(client,core.GAME_PREFIX,documents_only=True)
        stat.assert_awaited_once_with('/Documents/smc_login.json')
        return result

    def test_read_only_stat_regular_file_and_optional_visibility(self):
        stat=lambda:AsyncMock(return_value={'st_ifmt':'S_IFREG','st_size':'32'})
        self.assertEqual(self.run_stat(stat()),('present',True))
        row=sample(LSSupportsOpeningDocumentsInPlace=False)
        self.assertEqual(self.run_stat(stat(),row),('present',False))
        row['UISupportsDocumentBrowser']=True
        self.assertEqual(self.run_stat(stat(),row),('present',True))

    def test_stat_rejects_link_directory_and_empty_file(self):
        for kind,size in [('S_IFLNK',32),('S_IFDIR',32),('S_IFREG',0)]:
            self.assertEqual(self.run_stat(AsyncMock(return_value={'st_ifmt':kind,'st_size':size})),('unexpected',True))

    def test_only_known_absence_maps_to_not_seen(self):
        from pymobiledevice3.exceptions import AfcFileNotFoundError
        self.assertEqual(self.run_stat(AsyncMock(side_effect=AfcFileNotFoundError('test',8))),('not_seen',True))
        with self.assertRaises(PermissionError):self.run_stat(AsyncMock(side_effect=PermissionError()))

    def test_revalidate_before_inspection_and_backup(self):
        service=Mock();client=object()
        with patch.dict('sys.modules',{'pymobiledevice3.services.house_arrest':Mock(HouseArrestService=service)}), \
             patch.object(device,'connect',side_effect=lambda _:using(client)), \
             patch.object(device,'validate_game',new=AsyncMock(side_effect=core.SetupError('test'))):
            with self.assertRaises(core.SetupError):asyncio.run(device.check_account_location('A',core.GAME_PREFIX,{}))
            with self.assertRaises(core.SetupError):asyncio.run(device.backup_before_install(Mock(),'A',core.GAME_PREFIX))
            service.create.assert_not_called()

    def test_live_validation_rejects_changed_or_duplicate_app(self):
        good=sample()
        for rows in ([],[good,good],[sample(CFBundleVersion='0')],[sample(UIFileSharingEnabled='false')]):
            proxy=Mock(browse=AsyncMock(return_value=rows))
            service=Mock(InstallationProxyService=Mock(return_value=using(proxy)))
            with patch.dict('sys.modules',{'pymobiledevice3.services.installation_proxy':service}):
                with self.assertRaises(core.SetupError):
                    asyncio.run(device.validate_game(object(),core.GAME_PREFIX,core.load_manifest()))

    def test_ambiguous_installs_are_not_silently_substituted(self):
        row=sample(CFBundleIdentifier=core.GAME_PREFIX+'.T')
        for wrong in (sample(CFBundleVersion='3'),sample(UIFileSharingEnabled=False)):
            with self.assertRaises(core.SetupError):
                workflow.choose_installed_game({'apps':[wrong,row]},set(),core.GAME_PREFIX,core.load_manifest(),True)
        with self.assertRaises(core.SetupError):
            workflow.choose_installed_game({'apps':[row,row]},set(),row['CFBundleIdentifier'],core.load_manifest(),True)

    def test_copy_only_constant_basename(self):
        book=onboarding.GuideBook.__new__(onboarding.GuideBook)
        book.window=Mock();book.copy=Mock()
        book.copy_name()
        book.window.clipboard_append.assert_called_once_with('smc_login.json')

    def test_no_background_request_when_installation_busy(self):
        book=onboarding.GuideBook.__new__(onboarding.GuideBook)
        book.pending=False;book.outcome=Mock();book.allow_scan=lambda:False
        action=Mock()
        with patch.object(onboarding.threading,'Thread') as thread:book.request('check',action)
        thread.assert_not_called();action.assert_not_called()

    def test_portable_loader_is_verified_before_launch(self):
        context=Mock();runtime=Path('trusted')/'runtime.exe'
        with patch.object(core,'verified_tool',return_value=runtime) as verify, \
             patch.object(platform_tools.subprocess,'Popen') as popen:
            platform_tools.launch_loader(context)
            verify.assert_called_once_with(context,'iloader_runtime')
            popen.assert_called_once_with([str(runtime)],cwd=runtime.parent,shell=False)
            verify.side_effect=core.SetupError('changed')
            with self.assertRaises(core.SetupError):platform_tools.launch_loader(context)
            self.assertEqual(popen.call_count,1)

    def test_existing_game_or_parent_is_selected_without_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);files=base/'game-files';files.mkdir()
            (files/core.GAME_IPA).write_bytes(b'test')
            with self.assertRaises(core.SetupError):core.locate_game_files(base)
            (files/'extend.zip').write_bytes(b'test')
            self.assertEqual(core.locate_game_files(base),files.resolve())
            self.assertEqual(core.locate_game_files(files),files.resolve())
            self.assertEqual(len(list(files.iterdir())),2)

    def test_cancel_compact_directory_selection_has_no_side_effect(self):
        g=guided.Guide.__new__(guided.Guide)
        g.session=workflow.Session('missing');g.compact=True;g.choose_directory=Mock(return_value=False);g.run=Mock()
        g.start(external=True)
        g.run.assert_not_called();self.assertFalse(g.session.external_signing)

    def test_small_package_uses_verified_components_from_selected_full_base(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);app=base/'update';app.mkdir()
            (app/'小更新使用说明.txt').touch()
            context=core.Context(base/'old'/'game-files')
            descriptor={'key':'apple','name':'example.bin','bytes':2,'sha256':hashlib.sha256(b'ok').hexdigest()}
            (app/'platform-files.json').write_text(json.dumps([descriptor]),encoding='utf-8')
            data=context.directory.parent/'platform-installers'/'example.bin'
            with patch.object(core,'package_root',return_value=app),patch.object(core,'resource_root',return_value=app), \
                 patch.object(platform_tools.subprocess,'Popen') as popen:
                with self.assertRaises(core.SetupError):platform_tools.launch_component(context,'apple')
                data.parent.mkdir();data.write_bytes(b'no')
                with self.assertRaises(core.SetupError):platform_tools.launch_component(context,'apple')
                popen.assert_not_called()
                data.write_bytes(b'ok')
                self.assertEqual(platform_tools.verify_component(context,'apple'),data)

    def test_home_clears_selection_and_gates_but_keeps_chosen_directory(self):
        g=guided.Guide.__new__(guided.Guide)
        g.session=workflow.Session('keep',True,'A',core.GAME_PREFIX,external_signing=True)
        g.busy=True;g.status=Mock();g.intro=Mock();g.home_screen();g.intro.assert_not_called()
        g.busy=False;g.home_screen();g.intro.assert_called_once()
        self.assertEqual(g.session,workflow.Session('keep'))


def check_layout():
    """Inspect Tk's own widget rectangles and callbacks. No USB operations, installs or browser."""
    root=tk.Tk()
    errors=[]
    counts=[]
    try:
        root.attributes('-alpha',0.0)
        app=guided.Guide(root)
        root.report_callback_exception=lambda typ,err,tb:errors.append(typ.__name__)

        def visible(widget,stage):
            if isinstance(widget,(tk.Button,ttk.Button,ttk.Combobox,ttk.Label,tk.Label)):
                if (not widget.winfo_ismapped() or widget.winfo_height()+2 < widget.winfo_reqheight()
                    or isinstance(widget,(tk.Button,ttk.Button)) and widget.winfo_width()+2 < widget.winfo_reqwidth()):
                    errors.append(f'{stage}:{widget.winfo_class()}:{str(widget.cget("text"))[:32] if not isinstance(widget,ttk.Combobox) else "list"}')
            for child in widget.winfo_children():
                if not isinstance(child,tk.Toplevel) and child.winfo_manager():
                    visible(child,stage)

        def settle():
            root.update_idletasks()
            root.update()
            root.update_idletasks()

        for size in ('1090x805','1010x690','900x610'):
            root.geometry(size)
            settle()
            visible(root,'home-'+size)
            counts.append([root.winfo_width(),root.winfo_height()])
            for stage in (app.renew_options,app.vpn_screen,app.manual_finish):
                stage()
                settle()
                visible(root,app.stage+'-'+size)
            app.home_screen()
            settle()
        with patch.object(device,'devices',side_effect=AssertionError), patch.object(core,'Context',side_effect=AssertionError):
            app.show_book('sign')
            book=app.book
            book.window.attributes('-alpha',0.0)
            book.window.geometry('750x560')
            for key,_ in onboarding.NAV:
                book.nav[key].invoke()
                settle()
                visible(book.window,'page-'+key)
                ranges=book.text.tag_ranges('identifier')
                if key in ('account','sign','check','access') and not ranges:errors.append('no-token-'+key)
                for start,end in zip(ranges[::2],ranges[1::2]):
                    if book.text.count(start,f'{end}-1c','displaylines'):
                        errors.append('wrapped-token-'+key)
                if onboarding.PAGES[key][0] not in book.text.get('1.0','end') or book.text.winfo_height()<90:
                    errors.append('page-content-'+key)
            if not book.check.instate(['disabled']) or book.pending:
                errors.append('unsolicited-check')
            book.close()
            app.session.external_signing=True
            app.choose({'name':'演示设备','os':'演示','apps':[sample(),sample(CFBundleIdentifier=core.GAME_PREFIX+'.B')]})
            settle()
            visible(root,'choose')
            if app.game_box.current()!=-1:errors.append('automatic-multiple')
            app.home_screen()
            settle()
            visible(root,'return')
        return {'passed':not errors,'layout_errors':errors[:24],'tested_client_sizes':counts,'compact':app.compact,
                'pages':len(onboarding.NAV),'device_operations':0,'tk_scaling':round(float(root.tk.call('tk','scaling')),2)}
    finally:
        root.destroy()
