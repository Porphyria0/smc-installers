"""GitHub update channel for the installer package and the bundled iLoader.

Checks the official iLoader releases and the app's own GitHub Releases, downloads
the matching Windows files, verifies them, and replaces the local copies. The
game payload (game-files/), vendor installers and the original iLoader archive
are never touched.

Original work: 卟啉君. Revision: 王八、寒枭.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import time
import zipfile

import core

# Where app update zips are published as GitHub Release assets.
# Keep this to a single line when the distribution repo changes.
APP_UPDATE_REPO = 'zzzcbz/smc-installers'
ILOADER_REPO = 'nab138/iloader'
GITHUB_API = 'https://api.github.com/repos'
GITHUB_UA = 'CrowIOSInstaller-Updater'

ILOADER_SETUP_NAME = 'iloader-windows-x64.exe'
ILOADER_MSI_NAME = 'iloader-windows-x64.msi'
ILOADER_RUNTIME_NAME = 'iloader-runtime-windows-x64.exe'
UPDATE_ZIP_RE = re.compile(r'^(Crow|crow|SMC|smc)[^\n]*\.(zip)$')

# Files and folders the app updater is allowed to replace. Everything else
# (game-files, platform-installers, licenses, the iloader-2.4.8 archive, user
# settings and private backups) is left alone.
APP_REPLACE_ALLOW = {
    'Crow-iOS-Installer.exe',
    '启动安装向导.exe',
    'manifest.json',
    'THIRD_PARTY_NOTICES.txt',
    '使用说明.txt',
    'FILE_SHA256.json',
    'VALIDATION.json',
    '_internal',
    'docs',
    'source',
    'tools',
}


class UpdateError(core.SetupError):
    """User-visible update failure (network, verification, replacement)."""


def parse_version(value):
    """Turn 'v2.4.8' / '2.4.8' / '0.4.3-rc1' into a comparable tuple."""
    text = str(value or '').strip().lstrip('vV')
    parts = []
    for chunk in re.split(r'[.+\-_]', text):
        if chunk.isdigit():
            parts.append(int(chunk))
        elif chunk:
            head = re.match(r'\d+', chunk)
            parts.append(int(head.group()) if head else 0)
    return tuple(parts) if parts else (0,)


def is_newer(candidate, current):
    return parse_version(candidate) > parse_version(current)


def _request_json(url, timeout=20, allow_missing=False):
    import requests
    try:
        response = requests.get(url, timeout=timeout, headers={
            'Accept': 'application/vnd.github+json',
            'User-Agent': GITHUB_UA,
        })
    except Exception as exc:
        raise UpdateError('连接 GitHub 失败：' + str(exc)[:160] + '\n请检查网络后重试。') from exc
    if response.status_code == 404:
        if allow_missing:
            return None
        raise UpdateError('在 GitHub 上没有找到该仓库的 Release 发布。')
    if response.status_code == 403 and 'rate limit' in response.text.lower():
        raise UpdateError('GitHub 查询次数超限，请稍后再试（约几分钟后恢复）。')
    if response.status_code != 200:
        raise UpdateError(f'GitHub 返回了错误状态 {response.status_code}，请稍后再试。')
    try:
        return response.json()
    except Exception as exc:
        raise UpdateError('GitHub 返回的内容不是有效数据。') from exc


def _release_payload(repo, allow_missing=False):
    data = _request_json(f'{GITHUB_API}/{repo}/releases/latest', allow_missing=allow_missing)
    if data is None:
        return {
            'tag': '', 'version': '', 'notes': '', 'url': f'https://github.com/{repo}/releases',
            'published_at': '', 'assets': [], 'missing': True,
        }
    assets = []
    for row in data.get('assets') or []:
        name = str(row.get('name') or '')
        assets.append({
            'name': name,
            'size': int(row.get('size') or 0),
            'url': row.get('browser_download_url') or '',
            'api_url': row.get('url') or '',
            'digest': str(row.get('digest') or ''),
        })
    return {
        'tag': str(data.get('tag_name') or data.get('name') or '').strip(),
        'version': str(data.get('tag_name') or '').strip().lstrip('vV'),
        'notes': str(data.get('body') or '').strip(),
        'url': data.get('html_url') or '',
        'published_at': data.get('published_at') or '',
        'assets': assets,
        'missing': False,
    }


def _find_asset(release, *names):
    wanted = {n.lower() for n in names}
    for asset in release['assets']:
        if asset['name'].lower() in wanted:
            return asset
    return None


def check_iloader_update():
    """Return {'current', 'latest', 'available', ...} for the bundled iLoader."""
    current = core.current_loader_version()
    release = _release_payload(ILOADER_REPO)
    latest = release['version'] or release['tag'].lstrip('vV')
    setup = _find_asset(release, ILOADER_SETUP_NAME)
    msi = _find_asset(release, ILOADER_MSI_NAME)
    available = bool(latest) and is_newer(latest, current)
    return {
        'kind': 'iloader',
        'title': 'iLoader',
        'current': current,
        'latest': latest or current,
        'available': available,
        'release_url': release['url'],
        'notes': release['notes'],
        'published_at': release['published_at'],
        'setup': setup,
        'msi': msi,
        'ready': bool(setup),
    }


def check_app_update():
    """Return {'current', 'latest', 'available', ...} for this installer package."""
    current = core.VERSION
    release = _release_payload(APP_UPDATE_REPO, allow_missing=True)
    latest = release['version'] or release['tag'].lstrip('vV')
    bundle = None
    for asset in release['assets']:
        if UPDATE_ZIP_RE.match(asset['name']) or asset['name'].lower().endswith('-update.zip'):
            bundle = asset
            break
    if bundle is None:
        bundle = _find_asset(release, 'Crow-iOS-update.zip', 'update.zip', 'Crow-iOS-All-in-One.zip')
    if release.get('missing') or not latest:
        return {
            'kind': 'app',
            'title': '安装器本体',
            'current': current,
            'latest': current,
            'available': False,
            'ready': False,
            'release_url': release['url'],
            'notes': '这个仓库还没有发布过 GitHub Release。\n'
                     f'发布更新包后，这里会自动检测到。仓库：{APP_UPDATE_REPO}',
            'published_at': '',
            'bundle': bundle,
            'missing_release': True,
        }
    available = bool(latest) and is_newer(latest, current) and bool(bundle)
    return {
        'kind': 'app',
        'title': '安装器本体',
        'current': current,
        'latest': latest or current,
        'available': available,
        'release_url': release['url'],
        'notes': release['notes'],
        'published_at': release['published_at'],
        'bundle': bundle,
        'ready': bool(bundle),
        'missing_release': False,
    }


def check_all_updates():
    """Check both channels. Each channel may fail independently."""
    out = {'checked_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'any_available': False, 'errors': []}
    for key, fn in (('app', check_app_update), ('iloader', check_iloader_update)):
        try:
            out[key] = fn()
        except UpdateError as exc:
            out[key] = {'kind': key, 'available': False, 'error': str(exc)}
            out['errors'].append(str(exc))
        else:
            if out[key].get('available'):
                out['any_available'] = True
    return out


def _download(url, dest, *, expected_size=0, expected_sha='', progress=None, timeout=(20, 120)):
    import requests
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + '.part')
    digest = hashlib.sha256()
    done = 0
    try:
        with requests.get(url, stream=True, timeout=timeout, headers={'User-Agent': GITHUB_UA}) as response:
            if response.status_code != 200:
                raise UpdateError(f'下载失败（HTTP {response.status_code}）：{url}')
            total = int(response.headers.get('Content-Length') or expected_size or 0)
            with part.open('wb') as stream:
                for block in response.iter_content(256 * 1024):
                    if not block:
                        continue
                    stream.write(block)
                    digest.update(block)
                    done += len(block)
                    if progress:
                        progress(done, total)
        if expected_size and done != expected_size:
            raise UpdateError(f'下载大小不符（{done} / {expected_size} 字节），已取消。')
        sha = digest.hexdigest()
        if expected_sha and sha.lower() != expected_sha.lower().removeprefix('sha256:'):
            raise UpdateError('下载文件 SHA-256 校验失败，已取消。')
        os.replace(part, dest)
        return {'path': str(dest), 'bytes': done, 'sha256': sha}
    finally:
        try:
            if part.exists():
                part.unlink()
        except OSError:
            pass


def _asset_digest(asset):
    raw = str(asset.get('digest') or '').strip()
    if not raw:
        return ''
    if ':' in raw:
        raw = raw.split(':', 1)[1]
    return raw.strip()


def update_local_loader_manifest(version, *, setup=None, runtime=None):
    """Refresh manifest.json tool pins after an iLoader replacement."""
    targets = []
    for root in (core.resource_root(), core.package_root() / 'source'):
        candidate = root / 'manifest.json'
        if candidate.is_file() and candidate not in targets:
            targets.append(candidate)
    for path in targets:
        try:
            data = json.loads(path.read_text(encoding='utf-8-sig'))
        except Exception:
            continue
        tools = data.setdefault('tools', {})
        if setup is not None:
            tools.setdefault('iloader', {}).update({
                'name': ILOADER_SETUP_NAME,
                'version': str(version),
                'bytes': setup['bytes'],
                'sha256': setup['sha256'],
                'url': setup.get('url') or tools.get('iloader', {}).get('url', ''),
            })
        if runtime is not None:
            tools.setdefault('iloader_runtime', {}).update({
                'name': ILOADER_RUNTIME_NAME,
                'version': str(version),
                'bytes': runtime['bytes'],
                'sha256': runtime['sha256'],
            })
        data['iloader_verified_date'] = time.strftime('%Y-%m-%d')
        text = json.dumps(data, ensure_ascii=False, indent=2) + '\n'
        try:
            path.write_text(text, encoding='utf-8', newline='\n')
        except OSError:
            pass


def _extract_iloader_runtime(msi_path, work_dir):
    """Try to pull iloader.exe out of the MSI. Best effort; returns a Path or None."""
    msi_path = Path(msi_path)
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    # 1) 7z / 7zr can open MSI and NSIS containers
    for tool in ('7z.exe', '7zr.exe', '7za.exe'):
        exe = shutil.which(tool) or str(core.package_root() / 'tools' / tool)
        if not Path(exe).is_file():
            continue
        try:
            import subprocess
            subprocess.run([exe, 'x', '-y', f'-o{work_dir}', str(msi_path)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90)
        except Exception:
            continue
        for name in ('iloader.exe', 'Iloader.exe', 'iLoader.exe'):
            hit = next(work_dir.rglob(name), None)
            if hit and hit.stat().st_size > 1024 * 1024:
                return hit
    # 2) Windows administrative install (no elevation required on most systems)
    try:
        import subprocess
        target = work_dir / 'msi-extract'
        target.mkdir(parents=True, exist_ok=True)
        subprocess.run(['msiexec', '/a', str(msi_path), '/qn', f'TARGETDIR={target}'],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
        hit = next(target.rglob('iloader.exe'), None)
        if hit and hit.stat().st_size > 1024 * 1024:
            return hit
    except Exception:
        pass
    return None


def apply_iloader_update(info, *, progress=None, log=None):
    """Download and replace tools/iloader*.exe. Returns a summary dict."""
    def say(text):
        if log:
            log(text)

    if not info.get('ready'):
        raise UpdateError('这个 iLoader 版本没有提供 Windows 安装文件，无法自动更新。')
    tools = core.package_root() / 'tools'
    tools.mkdir(parents=True, exist_ok=True)
    staging = core.package_root() / 'updates' / ('iloader-' + str(info.get('latest') or 'new'))
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)

    setup = info.get('setup') or {}
    say('正在下载 iLoader 安装文件…')
    setup_file = _download(
        setup['url'], staging / ILOADER_SETUP_NAME,
        expected_size=setup.get('size') or 0, expected_sha=_asset_digest(setup), progress=progress)
    runtime_file = None
    msi = info.get('msi')
    if msi and msi.get('url'):
        say('正在下载 iLoader 运行时容器（MSI）…')
        msi_path = staging / ILOADER_MSI_NAME
        _download(msi['url'], msi_path, expected_size=msi.get('size') or 0,
                  expected_sha=_asset_digest(msi), progress=progress)
        say('正在从 MSI 解出 iloader.exe 运行时…')
        extracted = _extract_iloader_runtime(msi_path, staging / 'extract')
        if extracted is not None:
            target = staging / ILOADER_RUNTIME_NAME
            shutil.copy2(extracted, target)
            runtime_file = {'bytes': target.stat().st_size,
                            'sha256': hashlib.sha256(target.read_bytes()).hexdigest()}
        else:
            say('未能自动解出运行时；已更新安装版，运行时保留原文件。')

    say('正在替换 tools 里的 iLoader 文件…')
    replaced = []
    # backup first
    backup = core.package_root() / 'updates' / ('backup-' + time.strftime('%Y%m%d-%H%M%S'))
    backup.mkdir(parents=True, exist_ok=True)
    for name in (ILOADER_SETUP_NAME, ILOADER_RUNTIME_NAME):
        old = tools / name
        if old.is_file():
            shutil.copy2(old, backup / name)
    shutil.copy2(setup_file['path'], tools / ILOADER_SETUP_NAME)
    replaced.append(ILOADER_SETUP_NAME)
    if runtime_file is not None:
        shutil.copy2(staging / ILOADER_RUNTIME_NAME, tools / ILOADER_RUNTIME_NAME)
        replaced.append(ILOADER_RUNTIME_NAME)

    new_setup = {'bytes': (tools / ILOADER_SETUP_NAME).stat().st_size,
                 'sha256': hashlib.sha256((tools / ILOADER_SETUP_NAME).read_bytes()).hexdigest(),
                 'url': setup.get('url') or ''}
    new_runtime = None
    if runtime_file is not None:
        new_runtime = {'bytes': runtime_file['bytes'], 'sha256': runtime_file['sha256']}
    update_local_loader_manifest(info.get('latest'), setup=new_setup, runtime=new_runtime)
    say('iLoader 已更新到 ' + str(info.get('latest')))
    return {
        'kind': 'iloader',
        'version': info.get('latest'),
        'replaced': replaced,
        'backup': str(backup),
        'runtime_updated': new_runtime is not None,
        'staging': str(staging),
    }


def _default_replace_names():
    return sorted(APP_REPLACE_ALLOW)


def apply_app_update(bundle_info, *, progress=None, log=None, staging_root=None):
    """Download the app update zip and replace the packaged (non-game) files."""
    def say(text):
        if log:
            log(text)

    asset = (bundle_info or {}).get('bundle') or {}
    if not asset.get('url'):
        raise UpdateError('这个版本没有提供更新压缩包，无法自动更新。')
    root = core.package_root()
    staging = Path(staging_root) if staging_root else (root / 'updates' / ('app-' + str(bundle_info.get('latest') or 'new')))
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)

    say('正在下载更新包…')
    downloaded = _download(
        asset['url'], staging / asset['name'],
        expected_size=asset.get('size') or 0, expected_sha=_asset_digest(asset), progress=progress)

    say('正在解压更新包…')
    unpack = staging / 'unpacked'
    unpack.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(downloaded['path']) as archive:
        for member in archive.namelist():
            name = member.replace('\\', '/')
            if name.startswith('/') or '..' in name.split('/'):
                raise UpdateError('更新包里含有异常路径，已停止。')
        archive.extractall(unpack)

    # allow a single top-level folder wrapper
    entries = [p for p in unpack.iterdir()]
    if len(entries) == 1 and entries[0].is_dir() and not (unpack / 'update.json').is_file():
        source_root = entries[0]
    else:
        source_root = unpack

    plan = _default_replace_names()
    meta_path = source_root / 'update.json'
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding='utf-8-sig'))
            if isinstance(meta.get('replace'), list) and meta['replace']:
                plan = [str(x).replace('\\', '/').strip('/') for x in meta['replace']]
        except Exception:
            pass

    backup = root / 'updates' / ('backup-' + time.strftime('%Y%m%d-%H%M%S'))
    backup.mkdir(parents=True, exist_ok=True)
    say('正在备份当前文件…')
    applied = []
    for rel in plan:
        rel = rel.replace('\\', '/').strip('/')
        if not rel or rel.split('/')[0] not in APP_REPLACE_ALLOW:
            say('跳过不允许替换的路径：' + rel)
            continue
        src = source_root / rel
        if not src.exists():
            continue
        dst = root / rel
        # backup
        if dst.exists():
            target = backup / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            if dst.is_dir():
                shutil.copytree(dst, target, dirs_exist_ok=True)
            else:
                shutil.copy2(dst, target)
        # replace
        if src.is_dir():
            if dst.exists():
                shutil.rmtree(dst, ignore_errors=True)
            shutil.copytree(src, dst)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            # running exe cannot be overwritten; rename aside first
            if dst.suffix.lower() == '.exe' and dst.exists():
                aside = dst.with_suffix(dst.suffix + '.old')
                try:
                    if aside.exists():
                        aside.unlink()
                except OSError:
                    pass
                os.replace(dst, aside)
            shutil.copy2(src, dst)
        applied.append(rel)

    say('更新包已写入。重启安装器后生效。')
    return {
        'kind': 'app',
        'version': bundle_info.get('latest'),
        'applied': applied,
        'backup': str(backup),
        'staging': str(staging),
        'restart_required': True,
    }
