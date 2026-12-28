"""Regressions from the fresh account/cancellation/recovery review. Synthetic only."""
import asyncio
from contextlib import nullcontext
import json
from pathlib import Path
import queue
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch
import core
import device
import guided
import platform_tools
from workflow import Session
from tests import FakeAfc


class InlineThread:
    def __init__(self,target,**kwargs):self.target=target
    def start(self):self.target()


def fake_guide(context):
    g=guided.Guide.__new__(guided.Guide)
    g.busy=False;g.active=None;g.stage='choose';g.events=queue.Queue()
    g.main=MagicMock();g.secondary=MagicMock();g.secondary.winfo_children.return_value=[]
    g.status=MagicMock();g.root=MagicMock();g.error=MagicMock();g.context=lambda:context
    g.session=Session(str(context.directory),True,'A','')
    g.clipboard=MagicMock();g.small=MagicMock();g.screen=MagicMock()
    return g


class ReviewRegressions(unittest.TestCase):
    def test_switching_apps_cannot_erase_original_account_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            c=core.Context(folder,manifest={});a=FakeAfc();b=FakeAfc()
            app_a='com.netease.g93na.TEAMA';app_b='com.netease.g93na.TEAMB'
            # Legacy journal with no history map must also migrate both records.
            row=asyncio.run(device.backup_account(c,'A',app_a,a,'preinstall_account_backup'))
            c.save(account_baselines={},pretransfer_account_backup=row)
            del b.files['/Documents/smc_login.json']
            for phase in ('preinstall_account_backup','pretransfer_account_backup'):
                asyncio.run(device.backup_account(c,'A',app_b,b,phase))
            original=c.journal.read_bytes();del a.files['/Documents/smc_login.json']
            with self.assertRaises(core.SetupError):
                asyncio.run(device.backup_account(c,'A',app_a,a,'preinstall_account_backup'))
            self.assertEqual(c.journal.read_bytes(),original)
            self.assertTrue(Path(row['path']).is_file())
            self.assertIn(row,device.account_history(json.loads(original)).values())

    def test_stop_before_worker_initialization_prevents_work_and_callback(self):
        class DeferredThread:
            target=None
            def __init__(self,target,**kwargs):DeferredThread.target=target
            def start(self):pass
        with tempfile.TemporaryDirectory() as folder:
            c=core.Context(folder,manifest={});g=fake_guide(c);fn=MagicMock();done=MagicMock()
            with patch.object(guided.threading,'Thread',DeferredThread):g.run('test',fn,done)
            self.assertTrue(g.busy);self.assertIsNone(g.active)
            g.cancel();DeferredThread.target();g.drain()
            fn.assert_not_called();done.assert_not_called()
            self.assertEqual(g.error.call_args.args[0],'Cancelled')

    def test_stop_during_context_creation_prevents_work(self):
        with tempfile.TemporaryDirectory() as folder:
            c=core.Context(folder,manifest={});g=fake_guide(c);fn=MagicMock();done=MagicMock()
            def initialize():g.cancel();return c
            g.context=initialize
            with patch.object(guided.threading,'Thread',InlineThread):g.run('test',fn,done)
            g.drain();fn.assert_not_called();done.assert_not_called()
            self.assertEqual(g.error.call_args.args[0],'Cancelled')

    def test_lost_same_account_does_not_erase_prior_backup_record(self):
        with tempfile.TemporaryDirectory() as folder:
            context=core.Context(folder,manifest={});app=FakeAfc();bundle='com.netease.g93na.TEAM'
            prior=asyncio.run(device.backup_account(context,'A',bundle,app,'preinstall_account_backup'))
            original=context.journal.read_bytes();del app.files['/Documents/smc_login.json']
            with self.assertRaisesRegex(core.SetupError,'此前已备份'):
                asyncio.run(device.backup_account(context,'A',bundle,app,'preinstall_account_backup'))
            self.assertEqual(context.journal.read_bytes(),original)
            self.assertTrue(Path(prior['path']).is_file())

    def test_cancel_at_final_check_prevents_gui_success_handoff(self):
        with tempfile.TemporaryDirectory() as folder:
            context=core.Context(folder,manifest={'compatible':{}})
            context.verify=lambda *a:Path('synthetic.ipa')
            g=fake_guide(context)
            def last_check(c,name):c.cancel.set();return Path('synthetic-loader.exe')
            with patch.object(guided.threading,'Thread',InlineThread), \
                 patch.object(core,'verified_tool',last_check),patch.object(platform_tools,'launch_loader') as launch:
                g.open_sign_game();g.drain()
            launch.assert_not_called();g.screen.assert_not_called()
            self.assertEqual(g.error.call_args.args[0],'Cancelled')

    def test_missing_account_in_new_phase_preserves_prior_transfer_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            c=core.Context(folder,manifest={});app=FakeAfc();bundle='com.netease.g93na.TEAM'
            asyncio.run(device.backup_account(c,'A',bundle,app,'pretransfer_account_backup'))
            original=c.journal.read_bytes();del app.files['/Documents/smc_login.json']
            with self.assertRaises(core.SetupError):asyncio.run(device.backup_account(c,'A',bundle,app,'preinstall_account_backup'))
            self.assertEqual(c.journal.read_bytes(),original)

    def test_recreated_different_account_cannot_replace_original_baseline(self):
        with tempfile.TemporaryDirectory() as folder:
            c=core.Context(folder,manifest={});app=FakeAfc();bundle='com.netease.g93na.TEAM'
            asyncio.run(device.backup_account(c,'A',bundle,app,'preinstall_account_backup'))
            original=c.journal.read_bytes();app.files['/Documents/smc_login.json']=b'NEW-DIFFERENT-ACCOUNT'
            with self.assertRaises(core.SetupError):asyncio.run(device.backup_account(c,'A',bundle,app,'preinstall_account_backup'))
            self.assertEqual(c.journal.read_bytes(),original)

    def test_late_cancel_before_ui_dispatch_prevents_callback(self):
        with tempfile.TemporaryDirectory() as folder:
            context=core.Context(folder,manifest={});g=fake_guide(context);callback=MagicMock()
            context.cancel.set();g.events.put(('done',('value',callback,context)))
            g.drain();callback.assert_not_called();self.assertEqual(g.error.call_args.args[0],'Cancelled')

    def test_stop_button_can_cancel_a_result_waiting_for_ui_dispatch(self):
        with tempfile.TemporaryDirectory() as folder:
            context=core.Context(folder,manifest={});g=fake_guide(context);callback=MagicMock()
            with patch.object(guided.threading,'Thread',InlineThread):g.run('test',lambda c:'value',callback)
            self.assertIs(g.active,context)
            g.cancel();g.drain()
            callback.assert_not_called();self.assertIsNone(g.active)

    def test_cancel_immediately_before_external_program_does_not_execute(self):
        with tempfile.TemporaryDirectory() as folder:
            c=core.Context(folder,manifest={})
            def verify(*a):c.cancel.set();return Path('synthetic.exe')
            with patch.object(core,'verified_tool',verify),patch.object(platform_tools.subprocess,'Popen') as p:
                with self.assertRaises(core.Cancelled):platform_tools.launch_loader(c)
                p.assert_not_called()
            c.cancel.clear()
            with patch.object(platform_tools,'verify_component',verify),patch.object(platform_tools.subprocess,'Popen') as p:
                with self.assertRaises(core.Cancelled):platform_tools.launch_component(c,'apple')
                p.assert_not_called()

    def test_recovery_is_reachable_and_restores_only_matching_old_tree(self):
        with tempfile.TemporaryDirectory() as folder:
            c=core.Context(folder,manifest={});app=FakeAfc();bundle='com.netease.g93na.TEAM'
            row={'device':'A','bundle':bundle,'phase':'activation_prepared',
                 'backup':'/Documents/extend.crows-backup-a1','stage':'/Documents/extend.crows-staging-a1'}
            asyncio.run(app.rename('/Documents/extend',row['backup']));app.dirs.add(row['stage']);c.save(resource_transfer=row)
            g=fake_guide(c);g.session.game=bundle;g.session.installation_verified=True;g.init_screen=MagicMock()
            async def recovery(context,serial,target):
                self.assertEqual((serial,target),('A',bundle))
                record=device.pending_record(context,serial,target)
                await device.recover_with_app(context,app,record)
            g.run=lambda title,fn,done:done(fn(c))
            with patch.object(guided.messagebox,'askyesno',return_value=True),patch.object(device,'recover_activation',recovery):
                g.recover_resources()
            self.assertEqual(app.files['/Documents/extend/old.npk'],b'OLD_SAFE')
            self.assertIn(row['stage'],app.dirs);g.init_screen.assert_called_once()


if __name__=='__main__':unittest.main()
