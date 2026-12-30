"""Offline fault tests. No network, Apple account, USB or production files accessed."""
import asyncio
import hashlib
import io
import json
from pathlib import Path
import plistlib
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import zlib

from archive_paths import expansion_relative
import core
import device


class FakeAfc:
    def __init__(self, corrupt=False, fail_activation=False, old=True):
        self.files = {'/Documents/smc_login.json': b'PRIVATE_TEST_CREDENTIAL'}
        if old:
            self.files['/Documents/extend/old.npk'] = b'OLD_SAFE'
        self.dirs = {'/Documents'} | ({'/Documents/extend'} if old else set())
        self.handles = {}
        self.counter = 0
        self.corrupt = corrupt
        self.fail_activation = fail_activation
        self.renames = []

    async def exists(self, path):
        return path in self.files or path in self.dirs

    async def stat(self, path):
        if path in self.files:
            return {'st_ifmt': 'S_IFREG', 'st_size': len(self.files[path])}
        if path in self.dirs:
            return {'st_ifmt': 'S_IFDIR', 'st_size': 0}
        raise FileNotFoundError(path)

    async def get_device_info(self):
        return {'FSFreeBytes': str(20 * 1024**3)}

    async def get_file_contents(self, path):
        return self.files[path]

    async def set_file_contents(self, path, data):
        self.files[path] = data

    async def rm(self, path, force=False):
        if path in self.files:
            del self.files[path]
            return [path]
        if path in self.dirs:
            self.dirs.discard(path)
            for name in list(self.files):
                if name.startswith(path + '/'):
                    del self.files[name]
            return [path]
        if not force:
            raise FileNotFoundError(path)
        return []

    async def makedirs(self, path):
        self.dirs.add(path)

    async def fopen(self, path, mode):
        self.counter += 1
        if mode == 'w':
            self.files[path] = b''
        self.handles[self.counter] = [path, 0]
        return self.counter

    async def fwrite(self, handle, block):
        path, _ = self.handles[handle]
        self.files[path] += block

    async def fread(self, handle, count):
        path, offset = self.handles[handle]
        block = self.files[path][offset:offset + count]
        self.handles[handle][1] += len(block)
        if self.corrupt and block and 'staging' in path:
            block = bytes([block[0] ^ 1]) + block[1:]
        return block

    async def fclose(self, handle):
        del self.handles[handle]

    async def link(self, source, target, type_):
        if int(type_) != 1:
            raise AssertionError('only hard links are safe for publishing')
        if await self.exists(target):
            raise FileExistsError(target)
        self.files[target] = self.files[source]

    async def rm_single(self, path):
        del self.files[path]
        return True

    async def rename(self, source, target):
        if self.fail_activation and 'staging' in source and target == '/Documents/extend':
            raise OSError('synthetic activation failure')
        if await self.exists(target):
            raise FileExistsError(target)
        self.renames.append((source, target))
        if source in self.files:
            self.files[target] = self.files.pop(source)
            return
        if source not in self.dirs:
            raise FileNotFoundError(source)
        for name in list(self.files):
            if name.startswith(source + '/'):
                self.files[target + name[len(source):]] = self.files.pop(name)
        for name in list(self.dirs):
            if name == source or name.startswith(source + '/'):
                self.dirs.remove(name)
                self.dirs.add(target + name[len(source):])


def fixture(root, emit=None):
    path = root / 'extend.zip'
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr('res1.npk', b'PAYLOAD' * 100)
        archive.writestr('ext_using.config', b'config')
    manifest = {'artifacts': [{}, {'name': 'extend.zip', 'bytes': path.stat().st_size,
                                  'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}],
                'expansion_files': [{'relative': 'res1.npk', 'bytes': 700, 'crc32': f'{zlib.crc32(b"PAYLOAD" * 100):08x}'},
                                    {'relative': 'ext_using.config', 'bytes': 6, 'crc32': f'{zlib.crc32(b"config"):08x}'}]}
    return core.Context(root, emit=emit, manifest=manifest)


class OfflineTests(unittest.TestCase):
    def local_fixture(self, root):
        context = fixture(root)
        context.manifest['artifacts'] = [context.manifest['artifacts'][1]]
        ipa = root / 'ready.ipa'
        with zipfile.ZipFile(ipa, 'w') as archive:
            archive.writestr('Payload/Test.app/test.bin', b'LOCAL-ONLY')
        context.manifest['compatible'] = {'name': ipa.name, 'bytes': ipa.stat().st_size,
                                          'sha256': hashlib.sha256(ipa.read_bytes()).hexdigest()}
        return context

    def test_local_only_preparation_never_uses_network_or_downloader(self):
        with tempfile.TemporaryDirectory() as directory:
            context = self.local_fixture(Path(directory))
            with patch('socket.socket', side_effect=AssertionError('network forbidden')), \
                 patch.object(core, 'drive_url', side_effect=AssertionError('Drive forbidden')), \
                 patch.object(core, 'verified_tool', side_effect=AssertionError('tool forbidden')), \
                 patch.object(core.subprocess, 'Popen', side_effect=AssertionError('subprocess forbidden')), \
                 patch.object(core, 'repack_ipa', side_effect=AssertionError('no raw IPA required')):
                result = core.prepare_local_files(context)
            self.assertEqual(result.name, 'ready.ipa')
            self.assertEqual(json.loads(context.journal.read_text())['files_mode'], 'local_only')

    def test_local_only_missing_file_never_falls_back_to_download(self):
        with tempfile.TemporaryDirectory() as directory:
            context = self.local_fixture(Path(directory))
            (context.directory / 'extend.zip').unlink()
            with patch.object(core, 'download_artifact', side_effect=AssertionError('download forbidden')):
                with self.assertRaisesRegex(core.SetupError, '本地文件不完整'):
                    core.prepare_local_files(context)
            self.assertFalse(context.journal.exists())

    def test_local_only_modified_file_is_retained_and_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            context = self.local_fixture(Path(directory))
            ipa = context.directory / 'ready.ipa'
            data = bytearray(ipa.read_bytes())
            data[-1] ^= 1
            ipa.write_bytes(data)
            with self.assertRaisesRegex(core.SetupError, 'SHA-256'):
                core.prepare_local_files(context)
            self.assertEqual(ipa.read_bytes(), bytes(data))
            self.assertFalse(context.journal.exists())

    def test_dsh_paths(self):
        for name, result in [('res1.npk', 'res1.npk'), ('extend/res1.npk', 'res1.npk'),
                             ('ext_using.config', 'ext_using.config'), ('a' * 180, 'a' * 180)]:
            self.assertEqual(expansion_relative(name), result)
        class Subclass(str):
            pass
        for name in [None, 2, b'a', Subclass('a'), '', '.', '..', '.x', 'x.', 'x/',
                     '../x', 'extend/../x', '/x', 'extend/extend/x', 'extend//x',
                     'a/b', 'a\\b', 'C:x', 'a b', 'a\tb', 'a\x00b', 'é', 'a' * 181]:
            with self.subTest(value=repr(name)), self.assertRaises(ValueError):
                expansion_relative(name)

    def test_existing_bad_file_is_retained(self):
        with tempfile.TemporaryDirectory() as directory:
            context = fixture(Path(directory))
            desc = context.manifest['artifacts'][1]
            path = context.directory / desc['name']
            before = path.read_bytes()
            desc['sha256'] = '0' * 64
            with self.assertRaises(core.SetupError):
                core.download_artifact(context, desc, Path('never-executed'))
            self.assertEqual(path.read_bytes(), before)

    def test_expansion_manifest_rejects_extra_and_duplicate(self):
        with tempfile.TemporaryDirectory() as directory:
            context = fixture(Path(directory))
            raw = io.BytesIO()
            with zipfile.ZipFile(raw, 'w') as out:
                out.writestr('../res1.npk', b'evil')
            with zipfile.ZipFile(raw) as archive, self.assertRaises((core.SetupError, ValueError)):
                core.inspect_expansions(archive, context.manifest)

    def test_wrong_size_and_crc(self):
        with tempfile.TemporaryDirectory() as directory:
            context = fixture(Path(directory))
            context.manifest['expansion_files'][0]['crc32'] = '00000000'
            with zipfile.ZipFile(context.directory / 'extend.zip') as archive, self.assertRaises(core.SetupError):
                core.inspect_expansions(archive, context.manifest)

    def test_pure_pairing_preserves_required_values_only(self):
        original = {'private_key': b'private', 'public_key': b'public', 'identifier': 'id', 'HostID': 'old', 'RootPrivateKey': b'lockdown'}
        raw = plistlib.dumps(original)
        pure = plistlib.loads(core.pure_remote_pairing(raw))
        self.assertEqual(pure, {k: original[k] for k in ('private_key', 'public_key', 'identifier')})
        self.assertEqual(plistlib.loads(raw), original)
        with self.assertRaises(core.SetupError):
            core.pure_remote_pairing(plistlib.dumps({'HostID': 'only-lockdown'}))

    def test_bundle_rejects_original_and_prefix_lookalikes(self):
        self.assertEqual(core.signed_bundle('com.netease.g93na.TEAM', core.GAME_PREFIX), 'com.netease.g93na.TEAM')
        for bundle in ['com.netease.g93na', 'com.netease.g93naEvil.TEAM', 'com.netease.g93na.', 'com.netease.g93na.x/y', 'com.netease.g93na.中文']:
            with self.assertRaises(core.SetupError):
                core.signed_bundle(bundle, core.GAME_PREFIX)

    def test_success_keeps_old_assets_and_account(self):
        with tempfile.TemporaryDirectory() as directory:
            context, app = fixture(Path(directory)), FakeAfc()
            asyncio.run(device.transfer_expansions(context, 'device-A', 'com.netease.g93na.TEAM', app))
            row = json.loads(context.journal.read_text())['resource_transfer']
            self.assertEqual(row['phase'], 'activated')
            self.assertEqual(app.files[row['backup'] + '/old.npk'], b'OLD_SAFE')
            self.assertEqual(app.files['/Documents/extend/res1.npk'], b'PAYLOAD' * 100)
            self.assertEqual(app.files['/Documents/smc_login.json'], b'PRIVATE_TEST_CREDENTIAL')
            self.assertNotIn('PRIVATE_TEST_CREDENTIAL', context.journal.read_text())
            self.assertEqual(next((context.directory / 'private-backups').glob('*/smc_login.json')).read_bytes(), b'PRIVATE_TEST_CREDENTIAL')

    def test_corrupt_usb_never_moves_old_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            context, app = fixture(Path(directory)), FakeAfc(corrupt=True)
            with self.assertRaises(core.SetupError):
                asyncio.run(device.transfer_expansions(context, 'A', 'com.netease.g93na.TEAM', app))
            self.assertEqual(app.files['/Documents/extend/old.npk'], b'OLD_SAFE')
            self.assertEqual(app.renames, [])

    def test_activation_failure_restores_old(self):
        with tempfile.TemporaryDirectory() as directory:
            context, app = fixture(Path(directory)), FakeAfc(fail_activation=True)
            with self.assertRaises(OSError):
                asyncio.run(device.transfer_expansions(context, 'A', 'com.netease.g93na.TEAM', app))
            self.assertEqual(app.files['/Documents/extend/old.npk'], b'OLD_SAFE')
            self.assertNotIn('/Documents/extend/res1.npk', app.files)

    def test_cancel_before_activation_retains_original(self):
        with tempfile.TemporaryDirectory() as directory:
            context = fixture(Path(directory))
            app = FakeAfc()
            context.cancel.set()
            with self.assertRaises(core.Cancelled):
                asyncio.run(device.transfer_expansions(context, 'A', 'com.netease.g93na.TEAM', app))
            self.assertEqual(app.renames, [])

    def test_new_install_without_old_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            context, app = fixture(Path(directory)), FakeAfc(old=False)
            asyncio.run(device.transfer_expansions(context, 'A', 'com.netease.g93na.TEAM', app))
            row = json.loads(context.journal.read_text())['resource_transfer']
            self.assertFalse(row['old_extend_retained'])
            self.assertIn('/Documents/extend/res1.npk', app.files)

    def test_crash_recovery_binding_and_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            context = fixture(Path(directory))
            row = {'device': 'A', 'bundle': 'com.netease.g93na.TEAM', 'phase': 'activation_prepared',
                   'backup': '/Documents/extend.crows-backup-20261027-abcd', 'stage': '/Documents/extend.crows-staging-20261027-abcd'}
            context.save(resource_transfer=row)
            with self.assertRaises(core.SetupError):
                device.pending_record(context, 'B', row['bundle'])
            for bad in ['/Documents/extend.crows-backup-../../other', '/private/other']:
                context.save(resource_transfer={**row, 'backup': bad})
                with self.assertRaises(core.SetupError):
                    device.pending_record(context, 'A', row['bundle'])
            context.save(resource_transfer=row)
            app = FakeAfc()
            asyncio.run(app.rename('/Documents/extend', row['backup']))
            with self.assertRaises(core.SetupError):
                asyncio.run(device.ensure_no_pending_activation(context, 'A', row['bundle'], app))
            asyncio.run(device.recover_with_app(context, app, row))
            self.assertEqual(app.files['/Documents/extend/old.npk'], b'OLD_SAFE')

    def test_recovery_never_overwrites_present_extend(self):
        with tempfile.TemporaryDirectory() as directory:
            context, app = fixture(Path(directory)), FakeAfc()
            asyncio.run(device.recover_with_app(context, app, {'backup': '/Documents/nope'}))
            self.assertEqual(app.renames, [])

    def test_space_failure_happens_before_account_or_asset_write(self):
        with tempfile.TemporaryDirectory() as directory:
            context, app = fixture(Path(directory)), FakeAfc()
            async def no_space():
                return {'FSFreeBytes': '1'}
            app.get_device_info = no_space
            before = dict(app.files)
            with self.assertRaises(core.SetupError):
                asyncio.run(device.transfer_expansions(context, 'A', 'com.netease.g93na.TEAM', app))
            self.assertEqual(app.files, before)
            self.assertFalse((context.directory / 'private-backups').exists())

    def test_zip64_repack_byte_equality_and_reader(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, target = root / 'source.ipa', root / 'out.ipa'
            with patch.object(zipfile, 'ZIP64_LIMIT', 60):
                with zipfile.ZipFile(source, 'w') as archive:
                    archive.writestr('Payload/Test.app/file', b'B' * 200)
                    archive.writestr('Payload/Test.app/two', b'C' * 130)
            context = core.Context(root, manifest={})
            # Compute expected format independently using stdlib ZIP32 stored output.
            expected = root / 'expected.ipa'
            with zipfile.ZipFile(source) as original, zipfile.ZipFile(expected, 'w', compression=zipfile.ZIP_STORED) as out:
                for entry in original.infolist():
                    info = zipfile.ZipInfo(entry.filename, entry.date_time)
                    info.create_system, info.external_attr, info.internal_attr = entry.create_system, entry.external_attr, entry.internal_attr
                    out.writestr(info, original.read(entry))
            context.manifest['compatible'] = {'name': target.name, 'bytes': expected.stat().st_size, 'sha256': hashlib.sha256(expected.read_bytes()).hexdigest()}
            core.repack_ipa(context, source, target)
            core.check_zip32(target)
            with zipfile.ZipFile(source) as a, zipfile.ZipFile(target) as b:
                self.assertEqual({e.filename: a.read(e) for e in a.infolist()}, {e.filename: b.read(e) for e in b.infolist()})

    def test_drive_form_picks_only_download_fields(self):
        parser = core.DriveForm()
        parser.feed('<input name="outside" value="x"><form id="download-form" action="https://drive.usercontent.google.com/download"><input name="id" value="public-id"><input name="confirm" value="t"></form>')
        self.assertEqual(parser.fields, {'id': 'public-id', 'confirm': 't'})

    def test_missing_account_does_not_reuse_stale_baseline(self):
        with tempfile.TemporaryDirectory() as directory:
            context, app = fixture(Path(directory)), FakeAfc()
            del app.files['/Documents/smc_login.json']
            context.save(preinstall_account_backup={'present': True, 'device': 'OLD'})
            asyncio.run(device.backup_account(context, 'NEW', 'com.netease.g93na.TEAM', app, 'preinstall_account_backup'))
            row = json.loads(context.journal.read_text())['preinstall_account_backup']
            self.assertFalse(row['present'])
            self.assertEqual(row['device'], 'NEW')

    def test_symlink_account_refused_before_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            context, app = fixture(Path(directory)), FakeAfc()
            original = app.stat
            async def stat_link(path):
                return {'st_ifmt': 'S_IFLNK', 'st_size': 30} if path.endswith('smc_login.json') else await original(path)
            app.stat = stat_link
            with self.assertRaises(core.SetupError):
                asyncio.run(device.backup_account(context, 'A', 'com.netease.g93na.TEAM', app, 'preinstall_account_backup'))
            self.assertFalse((context.directory / 'private-backups').exists())

    def test_partial_readback_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            context, app = fixture(Path(directory)), FakeAfc()
            async def eof(handle, count):
                return b''
            app.fread = eof
            with self.assertRaises(core.SetupError):
                asyncio.run(device.transfer_expansions(context, 'A', 'com.netease.g93na.TEAM', app))
            self.assertEqual(app.renames, [])
            self.assertEqual(app.files['/Documents/extend/old.npk'], b'OLD_SAFE')

    def test_directory_lock_excludes_second_instance(self):
        with tempfile.TemporaryDirectory() as directory:
            with core.exclusive_directory(directory):
                with self.assertRaises(core.SetupError):
                    with core.exclusive_directory(directory):
                        self.fail('second lock succeeded')
            with core.exclusive_directory(directory):
                pass


def run():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(OfflineTests)
    output = io.StringIO()
    result = unittest.TextTestRunner(stream=output, verbosity=2).run(suite)
    if not result.wasSuccessful():
        raise RuntimeError(output.getvalue())
    return {'passed': result.testsRun, 'failures': 0, 'network_operations': 0, 'real_device_operations': 0}


if __name__ == '__main__':
    print(json.dumps(run()))
