"""Read-only release checks for the Windows wizard and its bundled iLoader.

The running installer never downloads, launches or rewrites update packages.
Use a separately extracted distribution with its own pinned launcher.

Original work: 卟啉君. Revision: 王八、寒枭.
"""
from __future__ import annotations

import re
import time

import core

# Where app update zips are published as GitHub Release assets: the original
# project repository. iLoader comes from its own official repository.
APP_UPDATE_REPO = 'Porphyria0/smc-installers'
ILOADER_REPO = 'nab138/iloader'
GITHUB_API = 'https://api.github.com/repos'
GITHUB_UA = 'CrowIOSInstaller-Updater'

ILOADER_SETUP_NAME = 'iloader-windows-x64.exe'
ILOADER_MSI_NAME = 'iloader-windows-x64.msi'
AUTO_APPLY_ENABLED = False
AUTO_APPLY_BLOCKED_REASON = '这里只查询版本。请从下载汇总获取新版，解压到新文件夹，不要覆盖旧包或单独替换工具。'
DOWNLOAD_PAGE = 'https://pd.qq.com/s/7sowhwjzks'
RELEASE_PAGES = {'app': f'https://github.com/{APP_UPDATE_REPO}/releases',
                 'iloader': f'https://github.com/{ILOADER_REPO}/releases'}


class UpdateError(core.SetupError):
    """A failed version check never blocks offline installation."""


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


def _request_json(url, timeout=(4, 8), allow_missing=False):
    import requests
    try:
        response = requests.get(url, timeout=timeout, allow_redirects=False, headers={
            'Accept': 'application/vnd.github+json',
            'User-Agent': GITHUB_UA,
        })
    except Exception as exc:
        raise UpdateError('未能连接 GitHub。可稍后重试，离线安装不受影响。') from exc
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
    if not isinstance(data, dict) or not isinstance(data.get('assets'), list):
        raise UpdateError('发布信息不完整，请打开官方发布页核对。')
    assets = []
    for row in data['assets']:
        if not isinstance(row, dict) or type(row.get('size')) is not int:
            continue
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
        'url': f'https://github.com/{repo}/releases',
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


def _trusted_sha256(asset):
    """Return the release-published SHA-256, or '' when the asset has none."""
    if not asset:
        return ''
    match = re.fullmatch(r'sha256:([a-fA-F0-9]{64})', str(asset.get('digest') or '').strip())
    return match.group(1).lower() if match else ''


def _asset_ready(asset, require_digest=True):
    """An asset is usable only when it has a URL, a size and (by default) a trusted SHA-256."""
    if not asset or not asset.get('url'):
        return False
    if int(asset.get('size') or 0) <= 0:
        return False
    if require_digest and not _trusted_sha256(asset):
        return False
    return True


def check_iloader_update():
    """Return {'current', 'latest', 'available', ...} for the bundled iLoader."""
    current = core.current_loader_version()
    release = _release_payload(ILOADER_REPO)
    latest = release['version'] or release['tag'].lstrip('vV')
    setup = _find_asset(release, ILOADER_SETUP_NAME)
    msi = _find_asset(release, ILOADER_MSI_NAME)
    # A Windows setup without a release-published SHA-256 is not a usable update.
    ready = _asset_ready(setup)
    available = bool(latest) and is_newer(latest, current) and ready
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
        'ready': ready,
        'trusted_sha256': _trusted_sha256(setup),
    }


def _pick_ios_bundle(release):
    """Only label identifiable iOS wizard releases as available."""
    version = re.escape(str(release.get('version') or ''))
    names = re.compile(
        rf'Crow-iOS-(?:Installer-{version}-(?:Small-Update|All-in-One-Windows-x64)|update(?:-{version})?)\.zip',
        re.IGNORECASE)
    candidates = [item for item in release['assets'] if names.fullmatch(item['name'])]
    # prefer an asset that carries a release-published SHA-256
    for asset in candidates:
        if _asset_ready(asset):
            return asset
    return candidates[0] if candidates else None


def check_app_update():
    """Return {'current', 'latest', 'available', ...} for this installer package."""
    current = core.VERSION
    release = _release_payload(APP_UPDATE_REPO, allow_missing=True)
    latest = release['version'] or release['tag'].lstrip('vV')
    bundle = _pick_ios_bundle(release)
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
    ready = _asset_ready(bundle)
    available = bool(latest) and is_newer(latest, current) and ready
    notes = release['notes']
    if bundle is not None and not ready:
        notes = (notes + '\n' if notes else '') + (
            '未找到有效的 SHA-256 摘要或文件大小，请从官方发布页核对版本。')
    return {
        'kind': 'app',
        'title': '安装器本体',
        'current': current,
        'latest': latest or current,
        'available': available,
        'release_url': release['url'],
        'notes': notes,
        'published_at': release['published_at'],
        'bundle': bundle,
        'ready': ready,
        'trusted_sha256': _trusted_sha256(bundle),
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


def apply_app_update(*_args, **_kwargs):
    """Reject even a direct call from a previous UI or a partially upgraded package."""
    raise UpdateError(AUTO_APPLY_BLOCKED_REASON)


def apply_iloader_update(*_args, **_kwargs):
    raise UpdateError(AUTO_APPLY_BLOCKED_REASON)
