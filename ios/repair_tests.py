"""Offline regressions for the iOS wizard. No real USB, user credentials or programs."""
import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import core
import device
from tests import FakeAfc


LOGIN = device.ACCOUNT_FILE
GAME = core.GAME_PREFIX + '.TEST'
OLD = b'{"username":"a","token":"fixture-a","udid":"A"}'
NEW = b'{"username":"b","token":"fixture-b","udid":"B"}'
OTHER = b'{"username":"c","token":"fixture-c","udid":"C"}'


class SwitchRecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.ctx = self.context()
        self.app = FakeAfc()
        self.app.files[LOGIN] = OLD
        self.link = self.app.link
        self.rename = self.app.rename
        self.read = self.app.get_file_contents

    def context(self):
        ctx = core.Context(self.base / 'payload', manifest={})
        ctx.backup_directory = self.base / 'private-backups'
        return ctx

    def switch(self, content=NEW):
        return device.apply_account_switch(self.ctx, 'A', GAME, self.app, content)

    def recover(self):
        return asyncio.run(device.recover_account_switch(self.context(), 'A', GAME, self.app))

    def pending(self):
        return device.has_pending_switch(self.context(), 'A', GAME)

    def test_reopen_account_dialog_recovers_and_blocks_close_during_operation(self):
        import guided
        import time
        from update_tests import sample
        async def stop(src, dest, type_):
            if dest == LOGIN:
                raise OSError('offline')
            return await self.link(src, dest, type_)
        self.app.link = stop
        with self.assertRaises(core.SetupError):
            asyncio.run(self.switch())
        self.app.link = self.link
        root = guided.tk.Tk()
        self.addCleanup(root.destroy)
        root.attributes('-alpha', 0.0)
        guide = guided.Guide(root, auto_probe=False, show_first_run=False, auto_update=False)
        guide.private = self.base
        guide.session.directory = str(self.base / 'payload')
        guide.show_account_backup(auto_scan=False)
        dialog = guide._account_dialog
        dialog.window.attributes('-alpha', 0.0)
        dialog._scan_done(('A', [sample(CFBundleIdentifier=GAME)]))
        self.assertEqual(dialog.import_btn.cget('text'), '核对上次切换')
        self.assertTrue(dialog.undo_btn.instate(['disabled']))

        async def reconnect(context, serial, bundle):
            return await device.recover_account_switch(context, serial, bundle, self.app)

        with (patch.object(device, 'reconnect_account_switch', new=reconnect),
              patch.object(guided.messagebox, 'askyesno', return_value=True),
              patch.object(guided.filedialog, 'askopenfilename', side_effect=AssertionError)):
            dialog.import_btn.invoke()
            self.assertTrue(dialog.pending)
            guide.close()
            self.assertTrue(root.winfo_exists())
            stop_at = time.monotonic() + 4
            while dialog.pending and time.monotonic() < stop_at:
                root.update()
                time.sleep(0.01)
        self.assertFalse(dialog.pending)
        self.assertIn('已把切换前的账号恢复', dialog.message_var.get())
        self.assertEqual(self.app.files[LOGIN], OLD)
        self.assertFalse(self.pending())
        dialog.close()

    def test_validate_before_write(self):
        for raw in (b'{"theme":"dark"}', b'{"token":"x"}', b'{"username":"x"}',
                    b'{"username":"x","token":false}', b'{"username":0,"token":"x"}',
                    b'{"username":"x","token":" "}', b'{"username":"x","token":"x","udid":[]}',
                    b'{"username":"x","token":"x","token":"y"}',
                    b'{"username":"x","token":"x","extra":NaN}'):
            with self.subTest(raw=raw):
                with self.assertRaises(core.SetupError):
                    device.parse_account_backup(raw)
                with self.assertRaises(core.SetupError):
                    asyncio.run(self.switch(raw))
        self.assertEqual(self.app.files[LOGIN], OLD)
        self.assertFalse(self.app.renames)
        self.assertFalse(self.ctx.journal.exists())

    def test_timeout_during_publish_restores_and_checks(self):
        async def stall(src, dest, type_):
            if dest == LOGIN and '.import-' in src:
                await asyncio.Event().wait()
            return await self.link(src, dest, type_)
        self.app.link = stall
        async def timed():
            await asyncio.wait_for(self.switch(), 0.25)
        with self.assertRaisesRegex(core.SetupError, '已把切换前的账号恢复'):
            asyncio.run(timed())
        self.assertEqual(self.app.files[LOGIN], OLD)
        self.assertFalse(self.pending())

    def test_reconnect_after_publish_and_restore_failed_is_target_bound(self):
        async def stop(src, dest, type_):
            if dest == LOGIN:
                raise OSError('offline')
            return await self.link(src, dest, type_)
        self.app.link = stop
        with self.assertRaisesRegex(core.SetupError, '未能自动恢复'):
            asyncio.run(self.switch())
        self.assertTrue(self.pending())
        self.assertNotIn(LOGIN, self.app.files)
        self.app.link = self.link
        with self.assertRaises(core.SetupError):
            asyncio.run(self.switch(OTHER))
        with self.assertRaises(core.SetupError):
            asyncio.run(device.backup_account(self.ctx, 'A', GAME, self.app, 'preinstall_account_backup'))
        for serial, game in (('B', GAME), ('A', core.GAME_PREFIX)):
            self.assertFalse(device.has_pending_switch(self.context(), serial, game))
        self.assertNotIn(LOGIN, self.app.files)
        result = self.recover()
        self.assertEqual(result['state'], 'restored')
        self.assertEqual(self.app.files[LOGIN], OLD)
        self.assertFalse(self.pending())

    def test_timeout_after_device_accepted_publication(self):
        async def stall(src, dest, type_):
            await self.link(src, dest, type_)
            if dest == LOGIN and '.import-' in src:
                await asyncio.Event().wait()
        self.app.link = stall
        async def timed():
            return await asyncio.wait_for(self.switch(), 0.25)
        row = asyncio.run(timed())
        self.assertEqual(self.app.files[LOGIN], NEW)
        self.assertEqual(Path(row['previous']['path']).read_bytes(), OLD)
        self.assertEqual(row['sha256'], device.account_digest(NEW))
        self.assertFalse(self.pending())

    def test_readback_timeout_waits_for_reconnect_without_blind_delete(self):
        async def stall(path):
            if path == LOGIN and self.app.files.get(LOGIN) == NEW:
                await asyncio.Event().wait()
            return await self.read(path)
        self.app.get_file_contents = stall
        async def timed():
            with patch.object(device, 'RECONCILE_SECONDS', 0.1):
                await asyncio.wait_for(self.switch(), 0.25)
        with self.assertRaisesRegex(core.SetupError, '核对'):
            asyncio.run(timed())
        self.assertTrue(self.pending())
        self.assertIn(OLD, self.app.files.values())
        self.assertEqual(self.app.files[LOGIN], NEW)
        self.app.get_file_contents = self.read
        self.assertEqual(self.recover()['state'], 'committed')
        self.assertFalse(self.pending())
        self.assertEqual(self.app.files[LOGIN], NEW)

    def test_late_arrival_and_unreadable_recheck_never_replaced(self):
        for initially_absent in (True, False):
            with self.subTest(absent=initially_absent):
                if initially_absent:
                    self.app.files.pop(LOGIN, None)
                else:
                    self.app.files[LOGIN] = OLD
                async def change(path):
                    if path == LOGIN and self.app.files.get(LOGIN) == OTHER:
                        raise OSError('unable to recheck')
                    raw = await self.read(path)
                    if '.import-' in path:
                        self.app.files[LOGIN] = OTHER
                    return raw
                self.app.get_file_contents = change
                with self.assertRaises(core.SetupError):
                    asyncio.run(self.switch())
                self.assertEqual(self.app.files[LOGIN], OTHER)
                self.assertFalse(self.app.renames)
                self.assertFalse(self.pending())

    def test_race_during_original_rename_preserves_unseen_content(self):
        async def change(src, dest):
            if src == LOGIN:
                self.app.files[LOGIN] = OTHER
            await self.rename(src, dest)
        self.app.rename = change
        with self.assertRaises(core.SetupError):
            asyncio.run(self.switch())
        self.assertIn(OTHER, self.app.files.values())
        self.assertNotEqual(self.app.files.get(LOGIN), NEW)

    def test_new_file_between_check_and_publish_is_never_overwritten(self):
        async def competing(src, dest, type_):
            if dest == LOGIN:
                self.app.files[LOGIN] = OTHER
            await self.link(src, dest, type_)
        self.app.link = competing
        with self.assertRaisesRegex(core.SetupError, '核对'):
            asyncio.run(self.switch())
        self.assertEqual(self.app.files[LOGIN], OTHER)
        self.assertIn(OLD, self.app.files.values())
        self.assertTrue(self.pending())
        with self.assertRaises(core.SetupError):
            self.recover()
        self.assertEqual(self.app.files[LOGIN], OTHER)

    def test_refused_hard_links_stop_before_original_is_moved(self):
        async def refused(src, dest, type_):
            raise PermissionError('not supported')
        self.app.link = refused
        with self.assertRaisesRegex(core.SetupError, '安全写入检查'):
            asyncio.run(self.switch())
        self.assertEqual(self.app.files[LOGIN], OLD)
        self.assertFalse(self.app.renames)
        self.assertFalse(self.pending())

    def test_never_writes_if_journal_unavailable(self):
        self.ctx.save = Mock(side_effect=OSError('full'))
        initial = self.app.files.copy()
        with self.assertRaises(core.SetupError):
            asyncio.run(self.switch())
        self.assertEqual(self.app.files, initial)

    def test_reconcile_after_commit_fails_and_reject_external_change(self):
        save = self.ctx.save
        def stop(**changes):
            if 'account_baselines' in changes:
                raise OSError('full')
            save(**changes)
        self.ctx.save = stop
        with self.assertRaisesRegex(core.SetupError, '已写入手机'):
            asyncio.run(self.switch())
        self.assertTrue(self.pending())
        self.app.files[LOGIN] = OTHER
        with self.assertRaises(core.SetupError):
            self.recover()
        self.assertEqual(self.app.files[LOGIN], OTHER)
        self.assertIn(OLD, self.app.files.values())
        self.app.files[LOGIN] = NEW
        self.assertEqual(self.recover()['state'], 'committed')
        self.assertFalse(self.pending())
        self.assertEqual(json.loads(self.ctx.journal.read_text(encoding='utf-8'))[
            'account_baselines'][device.account_key('A', GAME)]['sha256'], device.account_digest(NEW))
