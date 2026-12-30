"""USB-only device operations, explicitly bound to a selected device and app."""
from contextlib import asynccontextmanager
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import time
import uuid
import zipfile
import zlib

from core import (BLOCK, GAME_PREFIX, STORE_PREFIX, SetupError, inspect_expansions,
                  atomic_json, exclusive_directory,
                  pure_remote_pairing, signed_bundle, game_bundle)


async def rpc(awaitable):
    return await asyncio.wait_for(awaitable, timeout=45)


async def devices():
    from pymobiledevice3.usbmux import list_devices
    rows = await rpc(list_devices())
    return sorted({r.serial for r in rows if r.connection_type == 'USB'})


@asynccontextmanager
async def connect(serial):
    if type(serial) is not str or not serial:
        raise SetupError('请先检测并选择 USB 设备。')
    from pymobiledevice3.lockdown import create_using_usbmux
    client = await rpc(create_using_usbmux(serial=serial, autopair=False, connection_type='USB'))
    try:
        if client.udid != serial or not client.paired:
            raise SetupError('设备不匹配或尚未信任。请确认连接的是所选设备并解锁。如果设备弹出“信任此电脑”，请点“信任”并输入锁屏密码。若电脑弹出 iTunes 提示，按提示完成后回到向导重新检测。')
        yield client
    finally:
        await client.close()


async def applications(serial):
    from pymobiledevice3.services.installation_proxy import InstallationProxyService
    async with connect(serial) as client:
        async with InstallationProxyService(client) as proxy:
            rows = await rpc(proxy.browse(options={'ApplicationType': 'User'}, attributes=[
                'CFBundleIdentifier', 'CFBundleDisplayName', 'CFBundleShortVersionString',
                'CFBundleVersion', 'UIFileSharingEnabled', 'LSSupportsOpeningDocumentsInPlace',
                'UISupportsDocumentBrowser']))
        return {'os': client.product_version, 'apps': [r for r in rows if
                str(r.get('CFBundleIdentifier', '')).startswith((GAME_PREFIX, STORE_PREFIX))]}


async def inspect_device(serial):
    """Read only install-relevant app metadata; never export the full installed-app list."""
    from pymobiledevice3.services.installation_proxy import InstallationProxyService
    async with connect(serial) as client:
        async with InstallationProxyService(client) as proxy:
            rows = await rpc(proxy.browse(options={'ApplicationType':'User'}, attributes=[
                'CFBundleIdentifier','CFBundleDisplayName','CFBundleShortVersionString',
                'CFBundleVersion','UIFileSharingEnabled','LSSupportsOpeningDocumentsInPlace',
                'UISupportsDocumentBrowser']))
        overview = await overview_from_client(client)
        return {'name': await rpc(client.get_value(key='DeviceName')), 'os':client.product_version,
                'apps':[r for r in rows if r.get('CFBundleIdentifier') == GAME_PREFIX or str(r.get('CFBundleIdentifier','')).startswith((GAME_PREFIX+'.',STORE_PREFIX+'.'))],
                'local_vpn_installed':any(r.get('CFBundleIdentifier')=='com.jkcoxson.LocalDevVPN' for r in rows),
                'overview': overview}


# ---- Read-only device profile, minimum requirements and storage estimate ----
# Chip/RAM are estimated from Apple's model identifier (lockdown does not expose RAM directly).
MODEL_TABLE = {
    'iPhone8,1':('iPhone 6s',2,'A9'),'iPhone8,2':('iPhone 6s Plus',2,'A9'),'iPhone8,4':('iPhone SE（第一代）',2,'A9'),
    'iPhone9,1':('iPhone 7',2,'A10'),'iPhone9,3':('iPhone 7',2,'A10'),'iPhone9,2':('iPhone 7 Plus',3,'A10'),'iPhone9,4':('iPhone 7 Plus',3,'A10'),
    'iPhone10,1':('iPhone 8',2,'A11'),'iPhone10,4':('iPhone 8',2,'A11'),'iPhone10,2':('iPhone 8 Plus',3,'A11'),'iPhone10,5':('iPhone 8 Plus',3,'A11'),
    'iPhone10,3':('iPhone X',3,'A11'),'iPhone10,6':('iPhone X',3,'A11'),
    'iPhone11,2':('iPhone XS',4,'A12'),'iPhone11,4':('iPhone XS Max',4,'A12'),'iPhone11,6':('iPhone XS Max',4,'A12'),'iPhone11,8':('iPhone XR',3,'A12'),
    'iPhone12,1':('iPhone 11',4,'A13'),'iPhone12,3':('iPhone 11 Pro',4,'A13'),'iPhone12,5':('iPhone 11 Pro Max',4,'A13'),'iPhone12,8':('iPhone SE（第二代）',3,'A13'),
    'iPhone13,1':('iPhone 12 mini',4,'A14'),'iPhone13,2':('iPhone 12',4,'A14'),'iPhone13,3':('iPhone 12 Pro',6,'A14'),'iPhone13,4':('iPhone 12 Pro Max',6,'A14'),
    'iPhone14,4':('iPhone 13 mini',4,'A15'),'iPhone14,5':('iPhone 13',4,'A15'),'iPhone14,2':('iPhone 13 Pro',6,'A15'),'iPhone14,3':('iPhone 13 Pro Max',6,'A15'),
    'iPhone14,6':('iPhone SE（第三代）',4,'A15'),'iPhone14,7':('iPhone 14',6,'A15'),'iPhone14,8':('iPhone 14 Plus',6,'A15'),
    'iPhone15,2':('iPhone 14 Pro',6,'A16'),'iPhone15,3':('iPhone 14 Pro Max',6,'A16'),'iPhone15,4':('iPhone 15',6,'A16'),'iPhone15,5':('iPhone 15 Plus',6,'A16'),
    'iPhone16,1':('iPhone 15 Pro',8,'A17 Pro'),'iPhone16,2':('iPhone 15 Pro Max',8,'A17 Pro'),
    'iPhone17,3':('iPhone 16',8,'A18'),'iPhone17,4':('iPhone 16 Plus',8,'A18'),'iPhone17,1':('iPhone 16 Pro',8,'A18 Pro'),
    'iPhone17,2':('iPhone 16 Pro Max',8,'A18 Pro'),'iPhone17,5':('iPhone 16e',8,'A18'),
    'iPad11,1':('iPad mini（第五代）',3,'A12'),'iPad11,2':('iPad mini（第五代）',3,'A12'),
    'iPad11,3':('iPad Air（第三代）',3,'A12'),'iPad11,4':('iPad Air（第三代）',3,'A12'),
    'iPad11,6':('iPad（第八代）',3,'A12'),'iPad11,7':('iPad（第八代）',3,'A12'),
    'iPad12,1':('iPad（第九代）',3,'A13'),'iPad12,2':('iPad（第九代）',3,'A13'),
    'iPad13,1':('iPad Air（第四代）',4,'A14'),'iPad13,2':('iPad Air（第四代）',4,'A14'),
    'iPad13,18':('iPad（第十代）',4,'A14'),'iPad13,19':('iPad（第十代）',4,'A14'),
    'iPad13,4':('iPad Pro 11 英寸（第三代）',8,'M1'),'iPad13,5':('iPad Pro 11 英寸（第三代）',8,'M1'),
    'iPad13,6':('iPad Pro 11 英寸（第三代）',8,'M1'),'iPad13,7':('iPad Pro 11 英寸（第三代）',8,'M1'),
    'iPad13,8':('iPad Pro 12.9 英寸（第五代）',8,'M1'),'iPad13,9':('iPad Pro 12.9 英寸（第五代）',8,'M1'),
    'iPad13,10':('iPad Pro 12.9 英寸（第五代）',16,'M1'),'iPad13,11':('iPad Pro 12.9 英寸（第五代）',16,'M1'),
    'iPad14,1':('iPad mini（第六代）',4,'A15'),'iPad14,2':('iPad mini（第六代）',4,'A15'),
    'iPad14,3':('iPad Pro 11 英寸（第四代）',8,'M2'),'iPad14,4':('iPad Pro 11 英寸（第四代）',8,'M2'),
    'iPad14,5':('iPad Pro 12.9 英寸（第六代）',8,'M2'),'iPad14,6':('iPad Pro 12.9 英寸（第六代）',8,'M2'),
    'iPad14,8':('iPad Air 11 英寸（M2）',8,'M2'),'iPad14,9':('iPad Air 11 英寸（M2）',8,'M2'),
    'iPad14,10':('iPad Air 13 英寸（M2）',8,'M2'),'iPad14,11':('iPad Air 13 英寸（M2）',8,'M2'),
    'iPad15,3':('iPad Air 11 英寸（M3）',8,'M3'),'iPad15,4':('iPad Air 11 英寸（M3）',8,'M3'),
    'iPad15,5':('iPad Air 13 英寸（M3）',8,'M3'),'iPad15,6':('iPad Air 13 英寸（M3）',8,'M3'),
    'iPad15,7':('iPad（第十一代）',6,'A16'),'iPad15,8':('iPad（第十一代）',6,'A16'),
    'iPad16,1':('iPad mini（第七代）',8,'A17 Pro'),'iPad16,2':('iPad mini（第七代）',8,'A17 Pro'),
    'iPad16,3':('iPad Pro 11 英寸（M4）',8,'M4'),'iPad16,4':('iPad Pro 11 英寸（M4）',8,'M4'),
    'iPad16,5':('iPad Pro 13 英寸（M4）','storage-m4','M4'),'iPad16,6':('iPad Pro 13 英寸（M4）','storage-m4','M4'),
    'iPad16,7':('iPad Pro 13 英寸（M4）','storage-m4','M4'),'iPad16,8':('iPad Pro 13 英寸（M4）','storage-m4','M4'),
    'iPad16,9':('iPad Pro 13 英寸（M4）','storage-m4','M4'),'iPad16,10':('iPad Pro 13 英寸（M4）','storage-m4','M4'),
}

# Some M4 iPad Pro models ship with 8 GB or 16 GB of RAM depending on the storage
# tier, and lockdown never reports RAM. When the capacity cannot pin it down we
# report the range instead of guessing a single number.
M4_RAM_LOW = 8
M4_RAM_HIGH = 16
# TotalDataCapacity is a data volume, not the nominal size printed on the box.
# Leave a gap between tiers instead of guessing the memory of ambiguous devices.
M4_STORAGE_RANGES = ((200, 275, 8), (420, 550, 8), (900, 1100, 16), (1800, 2200, 16))


def resolve_ram(model_row, total_bytes=None):
    """Turn a MODEL_TABLE row's RAM field into (ram_gb, ram_text).

    ram_gb is a number when it can be decided, otherwise None. ram_text is what the
    UI should show: a plain number, a range, or 未知.
    """
    name, ram, chip = model_row
    if ram != 'storage-m4':
        return ram, (f'{ram:g} GB' if ram else '未知')
    total = _as_int(total_bytes)
    if total is not None:
        for lo, hi, gb in M4_STORAGE_RANGES:
            if lo * 10**9 <= total <= hi * 10**9:
                return gb, f'{gb} GB（按储存容量估算）'
    return None, f'{M4_RAM_LOW} 或 {M4_RAM_HIGH} GB（按储存容量）'

MIN_IOS = '13.0'
MIN_IOS_TUPLE = (13, 0)
MIN_RAM_GB = 3.0
MIN_BATTERY_PERCENT = 20
WORKING_RESERVE_BYTES = int(1.5 * 1024 ** 3)
RECOMMENDED_FREE_BYTES = 12 * 1024 ** 3
GIB = 1024 ** 3


def mask_identifier(value, head=3, tail=4):
    text = str(value or '')
    if not text:
        return '—'
    if len(text) <= head + tail + 1:
        return '已隐藏'
    return text[:head] + '…' + text[-tail:]


def lookup_model(product_type, total_bytes=None):
    row = MODEL_TABLE.get(str(product_type or ''))
    if row:
        name, ram, chip = row
        ram_gb, ram_text = resolve_ram(row, total_bytes)
        return (name, ram_gb, chip, ram_text)
    return (str(product_type or '未知机型'), None, '未识别', '未知')


def _as_int(value):
    try:
        number = int(float(value))
        return number if number >= 0 else None
    except (TypeError, ValueError):
        return None


async def _quick_value(client, domain):
    try:
        data = await asyncio.wait_for(client.get_value(domain=domain), timeout=4)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


async def overview_from_client(client):
    """Read-only device profile from an already-open lockdown client (no pairing, no writes)."""
    values = dict(getattr(client, 'all_values', {}) or {})
    product_type = str(values.get('ProductType') or '')
    battery = await _quick_value(client, 'com.apple.mobile.battery')
    disk = await _quick_value(client, 'com.apple.disk_usage')
    total = _as_int(disk.get('TotalDataCapacity')) or _as_int(disk.get('TotalDiskCapacity')) or _as_int(disk.get('TotalSystemCapacity')) or 0
    # Data volume only. A reported 0 means the data volume really is full and must be
    # shown as insufficient; it must never fall back to the system volume's free space.
    # Only an absent/invalid field falls through to the legacy name, and if nothing is
    # known we report None (unknown) instead of 0.
    free = _as_int(disk.get('TotalDataAvailable'))
    if free is None:
        free = _as_int(disk.get('AmountDataAvailable'))
    if free is not None and total and free > total:
        free = total
    model_name, ram_gb, chip, ram_text = lookup_model(product_type, total)
    capacity = _as_int(battery.get('BatteryCurrentCapacity'))
    if capacity is not None and capacity > 100:
        capacity = None
    charging = bool(battery.get('BatteryIsCharging'))
    ios = str(values.get('ProductVersion') or getattr(client, 'product_version', '') or '')
    build = str(values.get('BuildVersion') or '')
    device_name = str(values.get('DeviceName') or '')
    return {
        'name': device_name or model_name,
        'model': model_name,
        'product_type': product_type or '未知',
        'chip': chip,
        'ram_gb': ram_gb,
        'ram_text': ram_text,
        'ios': ios,
        'build': build,
        'device_class': str(values.get('DeviceClass') or ('iPad' if product_type.startswith('iPad') else 'iPhone' if product_type.startswith('iPhone') else '')),
        'serial_masked': mask_identifier(values.get('SerialNumber') or ''),
        'udid_masked': mask_identifier(values.get('UniqueDeviceID') or '', 4, 4),
        'region': str(values.get('RegionInfo') or ''),
        'total_bytes': total,
        'free_bytes': free,
        'used_bytes': max(0, total - free) if (total and free is not None) else 0,
        'battery': capacity,
        'charging': charging,
        'trusted': True,
    }


async def device_overview(serial):
    async with connect(serial) as client:
        return await overview_from_client(client)


def minimum_requirements(manifest):
    ipa = _as_int(((manifest or {}).get('compatible') or {}).get('bytes')) or 0
    assets = sum(_as_int(row.get('bytes')) or 0 for row in (manifest or {}).get('expansion_files') or [])
    need = ipa + assets
    return {
        'ipa_bytes': ipa, 'assets_bytes': assets, 'need_bytes': need,
        'min_free_bytes': need + WORKING_RESERVE_BYTES,
        'rec_free_bytes': max(RECOMMENDED_FREE_BYTES, need + WORKING_RESERVE_BYTES),
        'min_ios': MIN_IOS, 'min_ios_tuple': MIN_IOS_TUPLE,
        'min_ram_gb': MIN_RAM_GB, 'min_battery': MIN_BATTERY_PERCENT,
    }


def _ios_tuple(text):
    parts = re.findall(r'\d+', str(text or ''))
    if not parts:
        return None
    major = int(parts[0])
    minor = int(parts[1]) if len(parts) > 1 else 0
    return (major, minor)


def evaluate_device(info, manifest):
    """Compare a device profile against the installer's minimum/recommended requirements."""
    info = info or {}
    req = minimum_requirements(manifest)
    checks = []
    # iOS / iPadOS
    ios = str(info.get('ios') or '')
    version = _ios_tuple(ios)
    if version is not None:
        ok = version >= req['min_ios_tuple']
        value = 'iOS/iPadOS ' + ios + (('（' + str(info.get('build')) + '）') if info.get('build') else '')
        checks.append({'key': 'ios', 'label': '系统版本', 'value': value, 'need': '≥ ' + req['min_ios'],
                       'level': 'ok' if ok else 'fail', 'status': '达标' if ok else '版本过低'})
    else:
        checks.append({'key': 'ios', 'label': '系统版本', 'value': '未识别', 'need': '≥ ' + req['min_ios'],
                       'level': 'unknown', 'status': '未识别'})
    # RAM (estimated from model table; a range is shown when storage decides it)
    ram = info.get('ram_gb')
    ram_text = str(info.get('ram_text') or '')
    if ram:
        ok = float(ram) >= req['min_ram_gb']
        shown = ram_text or f'{float(ram):g} GB'
        checks.append({'key': 'ram', 'label': '运行内存', 'value': shown, 'need': f'≥ {req["min_ram_gb"]:g} GB',
                       'level': 'ok' if ok else 'fail', 'status': '达标' if ok else '内存偏低'})
    else:
        checks.append({'key': 'ram', 'label': '运行内存', 'value': ram_text or '未识别（按机型表估算）',
                       'need': f'≥ {req["min_ram_gb"]:g} GB',
                       'level': 'unknown', 'status': '未识别'})
    # Storage. free=0 is a real "data volume full" and must read as 空间不足;
    # only an unknown (None) value may read as 未识别.
    raw_free = info.get('free_bytes')
    free = _as_int(raw_free)
    free_known = free is not None
    if not free_known:
        free = 0
    total = _as_int(info.get('total_bytes')) or 0
    if free_known:
        if free >= req['rec_free_bytes']:
            level, status = 'ok', '空间充足'
        elif free >= req['min_free_bytes']:
            level, status = 'warn', '空间偏紧'
        else:
            level, status = 'fail', '空间不足'
        value = f'{free / GIB:.1f} GB 可用' + (f'（共 {total / GIB:.1f} GB）' if total else '')
        need = f'≥ {req["min_free_bytes"] / GIB:.1f} GB（建议 {req["rec_free_bytes"] / GIB:.0f} GB）'
        checks.append({'key': 'storage', 'label': '可用储存', 'value': value, 'need': need, 'level': level, 'status': status})
    else:
        checks.append({'key': 'storage', 'label': '可用储存', 'value': '未识别', 'need': f'≥ {req["min_free_bytes"] / GIB:.1f} GB',
                       'level': 'unknown', 'status': '未识别'})
    # Battery
    battery = _as_int(info.get('battery'))
    if battery is not None:
        ok = battery >= req['min_battery']
        checks.append({'key': 'battery', 'label': '电池电量', 'value': f'{battery}%' + (' · 充电中' if info.get('charging') else ''),
                       'need': f'≥ {req["min_battery"]}%', 'level': 'ok' if ok else 'warn', 'status': '达标' if ok else '电量偏低'})
    else:
        checks.append({'key': 'battery', 'label': '电池电量', 'value': '未识别', 'need': f'≥ {req["min_battery"]}%',
                       'level': 'unknown', 'status': '未识别'})
    levels = [row['level'] for row in checks]
    if 'fail' in levels:
        overall, short, verdict = 'fail', '低于最低配置', '低于最低配置，可能安装失败，请先处理标红项目'
    elif 'warn' in levels or 'unknown' in levels:
        overall, short, verdict = 'warn', '配置偏低' if 'warn' in levels else '配置待确认', '基本满足最低配置，但有项目偏低或未识别，请查看详情'
    else:
        overall, short, verdict = 'ok', '满足最低配置', '满足最低配置，可以继续安装'
    if free_known:
        if free >= req['rec_free_bytes']:
            storage_level, storage_short, storage_text = 'ok', '空间充足', '空间充足，足够下载与安装'
        elif free >= req['min_free_bytes']:
            storage_level, storage_short, storage_text = 'warn', '空间偏紧', f'空间偏紧：够下载安装，但建议至少预留 {req["rec_free_bytes"] / GIB:.0f} GB'
        else:
            storage_level, storage_short, storage_text = 'fail', '空间不足', f'空间不足：至少还需要约 {(req["min_free_bytes"] - free) / GIB:.1f} GB 才能安全安装'
    else:
        storage_level, storage_short, storage_text = 'unknown', '空间未知', '未能读取可用储存空间，请在手机「设置 → 通用 → iPhone 储存空间」核对'
    storage = {
        'ipa_bytes': req['ipa_bytes'], 'assets_bytes': req['assets_bytes'], 'need_bytes': req['need_bytes'],
        'min_free_bytes': req['min_free_bytes'], 'rec_free_bytes': req['rec_free_bytes'],
        'free_bytes': free if free_known else None, 'total_bytes': total, 'level': storage_level, 'short': storage_short, 'text': storage_text,
    }
    if storage_level == 'fail' and overall != 'fail':
        overall, short, verdict = 'fail', '空间不足', '可用储存不足，可能无法完成下载/安装，请先清理空间'
    elif storage_level == 'warn' and overall == 'ok':
        overall, short, verdict = 'warn', '空间偏紧', '基本满足要求，但储存空间偏紧，建议再清理一些空间'
    return {'overall': overall, 'short': short, 'verdict': verdict, 'checks': checks, 'storage': storage,
            'requirements': {k: v for k, v in req.items() if k != 'min_ios_tuple'}}


def format_gb(value, digits=1):
    try:
        return f'{float(value) / GIB:.{digits}f} GB'
    except (TypeError, ValueError):
        return '—'


async def verify_assets_present(context, serial, bundle):
    """Quick post-signing presence/size check; does not claim to rehash all resource bytes."""
    game_bundle(bundle)
    from pymobiledevice3.services.house_arrest import HouseArrestService
    async with connect(serial) as client:
        await validate_game(client,bundle,context.manifest)
        async with await HouseArrestService.create(client,bundle) as app:
            for row in context.manifest['expansion_files']:
                if await regular_file(app,'/Documents/extend/'+row['relative']) != row['bytes']:
                    raise SetupError('资源文件缺少或大小不符；请先完成游戏资源导入。')
    return len(context.manifest['expansion_files'])


async def validate_game(client, bundle, manifest):
    from pymobiledevice3.services.installation_proxy import InstallationProxyService
    game_bundle(bundle)
    async with InstallationProxyService(client) as proxy:
        rows = await rpc(proxy.browse(options={'ApplicationType': 'User'}, attributes=[
            'CFBundleIdentifier', 'CFBundleShortVersionString', 'CFBundleVersion', 'UIFileSharingEnabled',
            'LSSupportsOpeningDocumentsInPlace', 'UISupportsDocumentBrowser']))
    matches = [r for r in rows if r.get('CFBundleIdentifier') == bundle]
    if len(matches) != 1:
        raise SetupError('未能唯一确认所选游戏。请保留旧游戏，重新检测并选择正确版本。')
    app = matches[0]
    if str(app.get('CFBundleShortVersionString')) != manifest['app_version'] or str(app.get('CFBundleVersion')) != manifest['app_build']:
        raise SetupError('目标应用版本或构建号不符；请使用本包 game-files 中的 Crow 兼容 IPA 安装，保留旧游戏和存档。')
    if app.get('UIFileSharingEnabled') is not True:
        raise SetupError('设备未确认这份游戏已开启文件共享。请先看「开启文件访问」，不要卸载旧游戏。')
    return app


async def check_account_location(serial, bundle, manifest):
    """Revalidate the chosen app and inspect metadata only. No backup, journal or file read."""
    from pymobiledevice3.services.house_arrest import HouseArrestService
    from pymobiledevice3.exceptions import AfcFileNotFoundError
    game_bundle(bundle)
    async with connect(serial) as client:
        row = await validate_game(client, bundle, manifest)
        visible = (row.get('LSSupportsOpeningDocumentsInPlace') is True
                   or row.get('UISupportsDocumentBrowser') is True)
        async with await rpc(HouseArrestService.create(client, bundle, documents_only=True)) as app:
            try:
                info = await rpc(app.stat('/Documents/smc_login.json'))
            except AfcFileNotFoundError:
                return 'not_seen', visible
            if info.get('st_ifmt') != 'S_IFREG' or int(info.get('st_size', 0)) <= 0:
                return 'unexpected', visible
            return 'present', visible


async def regular_file(app, name, maximum=None):
    meta = await rpc(app.stat(name))
    if meta.get('st_ifmt') != 'S_IFREG' or (maximum is not None and int(meta['st_size']) > maximum):
        raise SetupError('目标文件类型或大小异常，已停止。')
    return int(meta['st_size'])


async def free_space(app, required):
    info = await rpc(app.get_device_info())
    available = info.get('FSFreeBytes')
    if available is None:
        raise SetupError('无法确认设备剩余空间，未开始写入。')
    if int(available) < required + 128 * 1024**2:
        raise SetupError(f'设备剩余空间不足，本步骤还需约 {required / 1024**3:.1f} GB，另留 128 MB。')


async def read_hash(context, app, path, size):
    if await regular_file(app, path) != size:
        raise SetupError('USB 文件大小不符。')
    handle = await rpc(app.fopen(path, 'r'))
    digest = hashlib.sha256()
    done = 0
    try:
        while done < size:
            context.check()
            block = await rpc(app.fread(handle, min(BLOCK, size - done)))
            if not block or len(block) > size - done:
                raise SetupError('USB 读回未完成。')
            digest.update(block)
            done += len(block)
            context.emit(f'USB 读回校验：{done / 1024**2:.0f}/{size / 1024**2:.0f} MB', done / max(1, size))
    finally:
        await rpc(app.fclose(handle))
    return digest.hexdigest()


def account_history(journal):
    """Keep preservation evidence per device AND app across phase-slot changes.

    All rows (current baseline plus every historical phase record) are returned so
    old backups stay reachable for recovery; use current_account_record() for the
    single authoritative row that gates later backups and imports.
    """
    history=dict(journal.get('account_baselines',{}))
    for phase in ('preinstall_account_backup','pretransfer_account_backup'):
        row=journal.get(phase,{})
        if row.get('present') and row.get('device') and row.get('bundle'):
            key=hashlib.sha256((row['device']+'|'+row['bundle']).encode()).hexdigest()
            history.setdefault(key,row)
    return history


def account_key(serial, bundle):
    return hashlib.sha256((serial+'|'+bundle).encode()).hexdigest()


def current_account_record(journal, serial, bundle):
    """The single authoritative record for this device+app.

    account_baselines holds the newest known account (updated by every successful
    backup and switch). Historical rows from older phase slots stay in the journal
    for recovery but never gate new work, otherwise a completed switch would block
    the very backups that should follow it.
    """
    key = account_key(serial, bundle)
    row = dict(journal.get('account_baselines', {}).get(key) or {})
    if row.get('present'):
        return row
    # fall back to the most recent phase slot that mentions this device+app
    best = {}
    for phase in ('preinstall_account_backup', 'pretransfer_account_backup'):
        slot = journal.get(phase, {})
        if slot.get('present') and slot.get('device') == serial and slot.get('bundle') == bundle:
            if not best or str(slot.get('changed_at', '')) >= str(best.get('changed_at', '')):
                best = dict(slot)
    return best


async def read_login_file(context, app):
    """Read only the selected login file, with a finite byte count and two matching stats."""
    remote = '/Documents/smc_login.json'
    size = await regular_file(app, remote, 1024**2)
    if size <= 0:
        raise SetupError('账号文件为空或大小异常，已停止。请保留原游戏和备份。')
    context.check()
    handle = await rpc(app.fopen(remote, 'r'))
    try:
        data = bytearray()
        while len(data) < size:
            context.check()
            left = min(65536, size - len(data))
            block = await rpc(app.fread(handle, left))
            if not isinstance(block, (bytes, bytearray)) or not 0 < len(block) <= left:
                raise SetupError('账号文件读取不完整，已停止。请保留原游戏和备份。')
            data.extend(block)
    finally:
        await rpc(app.fclose(handle))
    if len(data) != size or await regular_file(app, remote, 1024**2) != size:
        raise SetupError('账号文件大小发生变化，已停止。请彻底退出游戏再检查。')
    context.check()
    return bytes(data)


async def backup_account(context, serial, bundle, app, phase):
    require_resolved_switch(context, serial, bundle)
    import json
    journal = json.loads(context.journal.read_text(encoding='utf-8')) if context.journal.exists() else {}
    history=account_history(journal)
    current = current_account_record(journal, serial, bundle)
    remote = '/Documents/smc_login.json'
    if not await rpc(app.exists(remote)):
        if current.get('present'):
            raise SetupError('此前已备份过这个游戏的账号，但现在设备上找不到账号文件。已保留原备份和校验记录，请先确认应用与存档，不继续覆盖。')
        result = {'present': False, 'device': serial, 'bundle': bundle}
        history[account_key(serial, bundle)] = result
        context.save(account_baselines=history,**{phase: result})
        return result
    content = await read_login_file(context, app)
    current_sha = hashlib.sha256(content).hexdigest()
    # Only the authoritative current record may gate this backup. Older rows stay in
    # the journal for recovery and must not block a follow-up backup after a switch.
    if current.get('present') and current.get('sha256') != current_sha:
        raise SetupError('当前账号文件与此前保存的账号摘要不同。已保留原备份和记录，请先确认账号变化，不自动把新文件当成原账号。')
    # A fresh private path, never included in distributable packages or diagnostic exports.
    root = getattr(context,'backup_directory',context.directory / 'private-backups') / (time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8])
    root.mkdir(parents=True, exist_ok=False)
    target = root / 'smc_login.json'
    with target.open('xb') as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    if target.read_bytes() != content:
        raise SetupError('本机账号备份回读不一致，未开始后续写入。')
    result = {'present': True, 'device': serial, 'bundle': bundle, 'path': str(target),
              'sha256': hashlib.sha256(content).hexdigest(),
              'changed_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'source': phase}
    history[account_key(serial, bundle)] = result
    context.save(account_baselines=history,**{phase: result})
    context.emit('账号已备份到本机 private-backups；不会上传或写入公开日志。')
    return result


# ---- Explicit account backup export / import (account switching) ----
# The backup file is smc_login.json itself: a plain JSON file, byte-for-byte.
# No wrapper, no base64, no conversion of any kind.
ACCOUNT_FILE = '/Documents/smc_login.json'
ACCOUNT_BACKUP_SUFFIX = '.json'
# One size limit for every account artefact (device file, exported file, imported file).
ACCOUNT_BACKUP_MAX_BYTES = 1024 ** 2
ACCOUNT_BACKUP_FILE_LIMIT = ACCOUNT_BACKUP_MAX_BYTES


def account_digest(content):
    return hashlib.sha256(bytes(content)).hexdigest()


def _account_content(content):
    if not isinstance(content, (bytes, bytearray)):
        raise SetupError('账号内容格式异常，已停止。')
    content = bytes(content)
    if not 0 < len(content) <= ACCOUNT_BACKUP_MAX_BYTES:
        raise SetupError('账号文件为空或大小异常，已停止。请保留原游戏和备份。')
    return content


def build_account_backup(content, **_unused):
    """Return smc_login.json bytes unchanged (the backup file is the file itself)."""
    return _account_content(content)


def _unique_object(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError('duplicate field')
    return data


def _invalid_number(_):
    raise ValueError('non-finite number')


def parse_account_backup(raw):
    """Check the login record, preserving BOM, spacing and extra game fields verbatim."""
    content = _account_content(raw)
    try:
        data = json.loads(content.decode('utf-8-sig'), object_pairs_hook=_unique_object,
                          parse_constant=_invalid_number)
    except (ValueError, RecursionError):
        raise SetupError('账号备份不是有效的 JSON。请重新选择游戏导出的 smc_login.json。') from None
    if not isinstance(data, dict):
        raise SetupError('所选文件不是游戏账号备份。')
    # The game owns the opaque token. Do not convert credentials or synthesize missing fields.
    user, token = data.get('username'), data.get('token')
    if (not isinstance(user, str) or not re.fullmatch(r'[A-Za-z0-9_.@-]{1,128}', user)
            or not isinstance(token, str) or not re.fullmatch(r'[\x21-\x7e]+', token)):
        raise SetupError('所选文件缺少有效账号名或登录凭据。请选择原始 smc_login.json，其他格式先用存档中转站转换。')
    if 'udid' in data and (not isinstance(data['udid'], str)
                           or not re.fullmatch(r'[\x21-\x7e]{1,256}', data['udid'])):
        raise SetupError('账号备份中的设备字段无效，请重新导出或用存档中转站转换。')
    return {'content': content, 'sha256': account_digest(content), 'size': len(content)}


def read_backup_bytes(path):
    with Path(path).open('rb') as stream:
        return _account_content(stream.read(ACCOUNT_BACKUP_MAX_BYTES + 1))


async def export_account_from_app(context, app):
    """Read smc_login.json from an already-open app container. Read-only."""
    if not await rpc(app.exists(ACCOUNT_FILE)):
        raise SetupError('手机上这个游戏还没有账号登录文件（smc_login.json）。请先用你的账号打开一次游戏并完成登录，再回来导出。')
    content = await read_login_file(context, app)
    return {'content': content, 'sha256': account_digest(content), 'size': len(content)}


async def export_account_backup(context, serial, bundle, note=''):
    from pymobiledevice3.services.house_arrest import HouseArrestService
    game_bundle(bundle)
    async with connect(serial) as client:
        await validate_game(client, bundle, context.manifest)
        context.check()
        async with await rpc(HouseArrestService.create(client, bundle, documents_only=True)) as app:
            row = await export_account_from_app(context, app)
    row['backup'] = build_account_backup(row['content'])
    row.update(serial=serial, bundle=bundle)
    return row


def _write_private_backup(context, content, tag):
    base = Path(getattr(context, 'backup_directory', context.directory / 'private-backups'))
    name = time.strftime('%Y%m%d-%H%M%S') + '-' + tag + '-' + uuid.uuid4().hex[:8]
    root = base / name
    root.mkdir(parents=True, exist_ok=False)
    target = root / 'smc_login.json'
    with target.open('xb') as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    if target.read_bytes() != content:
        raise SetupError('本机账号备份回读不一致，已停止，未改动手机上的账号。')
    return target


# An intent is saved before the first remote rename. It survives a process exit,
# even if the user opens the wizard from another game-files directory next time.
RECONCILE_SECONDS = 5
PENDING_MESSAGE = ('上次切换结果待核对。请勿打开或卸载游戏。连接原设备、选择原游戏，'
                   '点「核对上次切换」。请保留手机文件和电脑上的 private-backups 文件夹。')


def _backup_root(context):
    return Path(getattr(context, 'backup_directory', context.directory / 'private-backups'))


def _intent_path(context, serial, bundle):
    return _backup_root(context) / '.switches' / account_key(serial, bundle) / 'pending.json'


def has_pending_switch(context, serial, bundle):
    return pending_in(_backup_root(context), serial, bundle)


def pending_in(backup_root, serial, bundle):
    try:
        (backup_root / '.switches' / account_key(serial, bundle) / 'pending.json').stat()
    except FileNotFoundError:
        return False
    except OSError:
        return True  # a locked or unreadable record must not authorize a fresh swap
    return True


def require_resolved_switch(context, serial, bundle):
    if has_pending_switch(context, serial, bundle):
        raise SetupError(PENDING_MESSAGE)


async def _remote_bytes(app, path):
    """None means confirmed absent. Read errors and malformed files always propagate."""
    if not await rpc(app.exists(path)):
        return None
    size = await regular_file(app, path, ACCOUNT_BACKUP_MAX_BYTES)
    raw = _account_content(await rpc(app.get_file_contents(path)))
    if len(raw) != size or await regular_file(app, path, ACCOUNT_BACKUP_MAX_BYTES) != size:
        raise SetupError('核对时文件大小发生变化。')
    return raw


def _load_copy(context, path, digest):
    target = Path(path).resolve(strict=True)
    if (target.name != 'smc_login.json' or target.parent.parent != _backup_root(context).resolve()
            or account_digest(data := read_backup_bytes(target)) != digest):
        raise SetupError('本机备份与切换记录不一致，已停止。请保留现有文件。')
    return data


async def _link_exclusive(app, source, target):
    # AFC rename has no portable NOREPLACE guarantee. A hard link publishes
    # a complete verified file only when the destination name is still free.
    from pymobiledevice3.services.afc import AfcLinkType
    await rpc(app.link(source, target, AfcLinkType.HARDLINK))


async def _unlink_copy(app, path, expected):
    # Never recursively remove a directory or remove a different file.
    if await _remote_bytes(app, path) == expected:
        await rpc(app.rm_single(path))


class _AccountSwitch:
    def __init__(self, context, serial, bundle, app):
        self.context, self.serial, self.bundle, self.app = context, serial, bundle, app
        self.intent = _intent_path(context, serial, bundle)
        self.record = {'device': serial, 'bundle': bundle}

    def phase(self, name, **details):
        self.record.update(phase=name, updated_at=time.strftime('%Y-%m-%d %H:%M:%S'))
        self.context.save(account_switch_phase={**self.record, **details})

    def load(self):
        # Never use an arbitrary remote path from a journal. Rebuild only our two
        # names for the original transaction, after checking the device and game.
        with self.intent.open('rb') as stream:
            payload = stream.read(32769)
        if len(payload) > 32768:
            raise SetupError(PENDING_MESSAGE)
        row = json.loads(payload)
        if (row.get('device') != self.serial or row.get('bundle') != self.bundle
                or not re.fullmatch('[0-9a-f]{32}', row.get('token', ''))):
            raise SetupError(PENDING_MESSAGE)
        self.record = row
        self.paths(row['token'])
        self.new = _load_copy(self.context, row['backup_path'], row['new_sha256'])
        parse_account_backup(self.new)
        self.old = None
        if row['old_sha256']:
            self.old = _load_copy(self.context, row['previous_path'], row['old_sha256'])
        elif row['previous_path']:
            raise SetupError(PENDING_MESSAGE)

    def paths(self, token):
        self.temp = ACCOUNT_FILE + '.import-' + token
        self.aside = ACCOUNT_FILE + '.crows-old-' + token
        self.record.update(token=token, temp=self.temp, old_remote=self.aside)

    async def prepare(self, content, note, expect_current_sha):
        self.phase('verify-target')
        self.context.check()
        self.new = content
        self.old = (await read_login_file(self.context, self.app)
                    if await rpc(self.app.exists(ACCOUNT_FILE)) else None)
        old_sha = account_digest(self.old) if self.old is not None else ''
        if expect_current_sha is not None and (not old_sha or old_sha != str(expect_current_sha).lower()):
            raise SetupError('手机上的账号文件与切换记录不一致，已停止写入。请先核对当前账号。')
        self.paths(uuid.uuid4().hex)
        self.record.update(old_sha256=old_sha, new_sha256=account_digest(content),
                           note=' '.join(str(note or '').split())[:60], previous_path='')
        self.phase('read-old')
        if self.old is not None:
            self.record['previous_path'] = str(_write_private_backup(self.context, self.old, 'before-switch'))
        self.record['backup_path'] = str(_write_private_backup(self.context, content, 'imported'))
        self.phase('backup-old')
        self.phase('write-temp')
        if await rpc(self.app.exists(self.temp)) or await rpc(self.app.exists(self.aside)):
            raise SetupError('手机上已存在同名暂存文件，已停止。')
        handle = await rpc(self.app.fopen(self.temp, 'w'))
        try:
            for offset in range(0, len(content), 65536):
                self.context.check()
                await rpc(self.app.fwrite(handle, content[offset:offset + 65536]))
        finally:
            await rpc(self.app.fclose(handle))
        if await _remote_bytes(self.app, self.temp) != content:
            raise SetupError('暂存账号读回与所选文件不一致，已停止。')
        self.phase('verify-temp')
        # Test the capability without touching the account. Do not fall back
        # to a destructive rename when a device refuses exclusive creation.
        trial = self.temp + '.check'
        try:
            await _link_exclusive(self.app, self.temp, trial)
            if await _remote_bytes(self.app, trial) != self.new:
                raise SetupError(PENDING_MESSAGE)
            await rpc(self.app.rm_single(trial))
        except Exception:
            raise SetupError('设备未通过安全写入检查。未替换账号，请保留原游戏和备份，检查文件访问与连接。') from None
        if await _remote_bytes(self.app, ACCOUNT_FILE) != self.old:
            raise SetupError('替换前手机上的账号文件发生变化，已停止写入，请保留现有文件。')
        self.context.check()
        _load_copy(self.context, self.record['backup_path'], self.record['new_sha256'])
        if self.old is not None:
            _load_copy(self.context, self.record['previous_path'], self.record['old_sha256'])
        self.phase('replace')
        atomic_json(self.intent, self.record)

    async def replace(self):
        if self.old is not None:
            await rpc(self.app.rename(ACCOUNT_FILE, self.aside))
            # The game may have changed the file between the last read and rename.
            if await _remote_bytes(self.app, self.aside) != self.old:
                raise SetupError('替换时手机上的账号已变化。')
        self.context.check()
        if await rpc(self.app.exists(ACCOUNT_FILE)):
            raise SetupError('替换时手机上出现了另一个账号文件，已停止。')
        await _link_exclusive(self.app, self.temp, ACCOUNT_FILE)
        self.phase('verify-new')
        if await _remote_bytes(self.app, ACCOUNT_FILE) != self.new:
            raise SetupError('写入后账号内容待核对。')

    async def commit(self):
        row = self.record
        previous = {'present': self.old is not None, 'path': row['previous_path'], 'sha256': row['old_sha256']}
        if self.old is not None:
            previous.update(device=self.serial, bundle=self.bundle)
        try:
            self.phase('record')
            _load_copy(self.context, row['backup_path'], row['new_sha256'])
            if self.old is not None:
                _load_copy(self.context, row['previous_path'], row['old_sha256'])
            journal = self.context.journal
            history = account_history(json.loads(journal.read_text(encoding='utf-8')) if journal.exists() else {})
            when = row['updated_at']
            history[account_key(self.serial, self.bundle)] = {
                'present': True, 'device': self.serial, 'bundle': self.bundle,
                'path': row['backup_path'], 'sha256': row['new_sha256'],
                'source': 'account_switch', 'changed_at': when}
            summary = {'device': self.serial, 'bundle': self.bundle, 'previous': previous,
                       'new_sha256': row['new_sha256'], 'new_backup_path': row['backup_path'],
                       'changed_at': when, 'note': row['note']}
            self.context.save(account_baselines=history, account_switch=summary,
                              account_switch_phase={**row, 'phase': 'done'})
            self.intent.unlink()
        except Exception:
            raise SetupError('新账号已写入手机并读回，但本机记录未完成。' + PENDING_MESSAGE) from None
        for path, data in ((self.aside, self.old), (self.temp, self.new)):
            if data is not None:
                try:
                    await _unlink_copy(self.app, path, data)
                except (Exception, asyncio.CancelledError):
                    pass  # a verified private backup and the committed journal are durable
        return {'serial': self.serial, 'bundle': self.bundle, 'previous': previous,
                'backup_path': row['backup_path'], 'sha256': row['new_sha256'],
                'note': row['note'], 'changed_at': when}

    async def reconcile(self):
        """Inspect the live paths after cancellation, ambiguous RPC completion or restart."""
        self.load()
        live = await _remote_bytes(self.app, ACCOUNT_FILE)
        aside = await _remote_bytes(self.app, self.aside)
        staged = await _remote_bytes(self.app, self.temp)
        if staged is not None and staged != self.new:
            raise SetupError(PENDING_MESSAGE)
        if live == self.new:
            if aside is not None and aside != self.old:
                raise SetupError(PENDING_MESSAGE)
            return {'state': 'committed', 'result': await self.commit()}
        restored = False
        if live is None and self.old is not None and aside == self.old:
            # Do not delete the live account to "make room". An unexpected file
            # belongs to the player, even when a previous operation timed out.
            if await rpc(self.app.exists(ACCOUNT_FILE)):
                raise SetupError(PENDING_MESSAGE)
            await _link_exclusive(self.app, self.aside, ACCOUNT_FILE)
            live = await _remote_bytes(self.app, ACCOUNT_FILE)
            restored = True
        if live != self.old or (aside is not None and aside != self.old):
            raise SetupError(PENDING_MESSAGE)
        if aside is not None:
            await _unlink_copy(self.app, self.aside, self.old)
        self.phase('failed', restored=restored)
        self.intent.unlink()
        if restored:
            message = '手机上现在有账号文件。已把切换前的账号恢复回手机，并已读回核对。'
        elif live is None:
            message = '切换前和当前均未找到账号文件，所选备份没有生效。'
        else:
            message = '已核对手机上的原账号文件，所选备份没有生效。'
        return {'state': 'restored' if restored else 'unchanged', 'message': message}


async def recover_account_switch(context, serial, bundle, app):
    switch = _AccountSwitch(context, serial, bundle, app)
    with exclusive_directory(switch.intent.parent):
        if not switch.intent.is_file():
            raise SetupError('没有找到这台设备和这份游戏的待核对记录。')
        try:
            return await switch.reconcile()
        except (Exception, asyncio.CancelledError):
            raise SetupError('未能自动恢复。' + PENDING_MESSAGE) from None


async def apply_account_switch(context, serial, bundle, app, content, note='',
                               expect_current_sha=None, expect_content_sha=None):
    parsed = parse_account_backup(content)
    if expect_content_sha is not None and parsed['sha256'] != str(expect_content_sha).lower():
        raise SetupError('要写入的备份文件与切换记录里的摘要不一致，已停止。请重新选择备份文件。')
    switch = _AccountSwitch(context, serial, bundle, app)
    with exclusive_directory(switch.intent.parent):
        require_resolved_switch(context, serial, bundle)
        try:
            await switch.prepare(parsed['content'], note, expect_current_sha)
        except SetupError:
            raise
        except (Exception, asyncio.CancelledError):
            raise SetupError('未能完成备份或替换前校验，尚未替换游戏账号。请检查空间和连接。') from None
        try:
            await switch.replace()
        except (Exception, asyncio.CancelledError):
            # wait_for cancels the inner task. Handle that cancellation while the
            # container is still open, with a separate finite reconciliation budget.
            try:
                result = await asyncio.wait_for(switch.reconcile(), timeout=RECONCILE_SECONDS)
            except (Exception, asyncio.CancelledError):
                raise SetupError('未能自动恢复。' + PENDING_MESSAGE) from None
            if result['state'] == 'committed':
                return result['result']
            raise SetupError(result['message']) from None
        return await switch.commit()


async def reconnect_account_switch(context, serial, bundle):
    game_bundle(bundle)
    from pymobiledevice3.services.house_arrest import HouseArrestService
    async with connect(serial) as client:
        await validate_game(client, bundle, context.manifest)
        async with await rpc(HouseArrestService.create(client, bundle, documents_only=True)) as app:
            return await recover_account_switch(context, serial, bundle, app)


async def import_account_backup(context, serial, bundle, content, note='',
                               expect_current_sha=None, expect_content_sha=None):
    content = parse_account_backup(content)['content']
    game_bundle(bundle)
    from pymobiledevice3.services.house_arrest import HouseArrestService
    async with connect(serial) as client:
        await validate_game(client, bundle, context.manifest)
        context.check()
        async with await rpc(HouseArrestService.create(client, bundle, documents_only=True)) as app:
            return await apply_account_switch(context, serial, bundle, app, content, note=note,
                                             expect_current_sha=expect_current_sha,
                                             expect_content_sha=expect_content_sha)


async def backup_before_install(context, serial, bundle):
    game_bundle(bundle)
    from pymobiledevice3.services.house_arrest import HouseArrestService
    async with connect(serial) as client:
        await validate_game(client, bundle, context.manifest)
        context.check()
        async with await rpc(HouseArrestService.create(client, bundle, documents_only=True)) as app:
            return await backup_account(context, serial, bundle, app, 'preinstall_account_backup')


async def verify_install(context, serial, bundle, *, require_backup=False):
    require_resolved_switch(context, serial, bundle)
    from pymobiledevice3.services.house_arrest import HouseArrestService
    import json
    async with connect(serial) as client:
        await validate_game(client, bundle, context.manifest)
        old = json.loads(context.journal.read_text(encoding='utf-8')) if context.journal.exists() else {}
        history=account_history(old)
        key=hashlib.sha256((serial+'|'+bundle).encode()).hexdigest()
        # account_history already migrates legacy phase rows by device AND app.
        baseline = history.get(key,{})
        if require_backup and baseline.get('present') is not True:
            raise SetupError('没有找到本机对应的账号备份记录，未确认续签结果。请保留原游戏。')
        if baseline.get('present'):
            if baseline.get('device') != serial or baseline.get('bundle') != bundle:
                raise SetupError('安装后的设备/应用与安装前备份不一致。请保持同一 Apple 账户和应用标识。')
            async with await rpc(HouseArrestService.create(client, bundle, documents_only=True)) as app:
                if not await rpc(app.exists('/Documents/smc_login.json')):
                    raise SetupError('原账号文件未找到；已保留备份，请先确认应用标识，勿创建新角色。')
                raw = await read_login_file(context, app)
                if hashlib.sha256(raw).hexdigest() != baseline['sha256']:
                    raise SetupError('账号文件与安装前不同，已停止；请检查本机备份，不会自动覆盖账号。')
    context.save(installation_verified=True, selected_device=serial, game_bundle=bundle)
    context.emit('已核对目标应用版本、构建号及账号保留情况。', 1)


async def transfer_expansions(context, serial, bundle, app):
    """Accept a connected AFC-compatible object; shared by production and fault tests."""
    archive_path = context.verify(context.manifest['artifacts'][1])
    with zipfile.ZipFile(archive_path) as archive:
        entries = inspect_expansions(archive, context.manifest)
        await free_space(app, sum(e.file_size for e in entries.values()))
        await backup_account(context, serial, bundle, app, 'pretransfer_account_backup')
        stamp = time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8]
        stage = '/Documents/extend.crows-staging-' + stamp
        backup = '/Documents/extend.crows-backup-' + stamp
        target = '/Documents/extend'
        await rpc(app.makedirs(stage))
        context.save(resource_transfer={'device': serial, 'bundle': bundle, 'stage': stage,
                                       'backup': backup, 'phase': 'copying', 'verified_files': 0})
        total = len(entries)
        for i, (name, entry) in enumerate(entries.items()):
            context.check()
            remote = stage + '/' + name
            handle = await rpc(app.fopen(remote, 'w'))
            written = 0
            try:
                with archive.open(entry) as stream:
                    while block := stream.read(BLOCK):
                        context.check()
                        await rpc(app.fwrite(handle, block))
                        written += len(block)
                        context.emit(f'导入 {i + 1}/{total}：{name} {written / 1024**2:.0f}/{entry.file_size / 1024**2:.0f} MB', (i + written / max(1, entry.file_size)) / total)
            finally:
                await rpc(app.fclose(handle))
            if written != entry.file_size or await regular_file(app, remote) != entry.file_size:
                raise SetupError('扩展文件传输大小不符，旧资源尚未替换。')
            handle = await rpc(app.fopen(remote, 'r'))
            crc = 0
            done = 0
            try:
                while done < entry.file_size:
                    context.check()
                    block = await rpc(app.fread(handle, min(BLOCK, entry.file_size - done)))
                    if not block or len(block) > entry.file_size - done:
                        raise SetupError('扩展资源 USB 读回中断，旧资源尚未替换。')
                    crc = zlib.crc32(block, crc)
                    done += len(block)
                    context.emit(f'读回 {i + 1}/{total}：{name} {done / 1024**2:.0f}/{entry.file_size / 1024**2:.0f} MB', (i + done / max(1, entry.file_size)) / total)
            finally:
                await rpc(app.fclose(handle))
            if (crc & 0xFFFFFFFF) != entry.CRC:
                raise SetupError('扩展资源 USB CRC 不符，旧资源尚未替换。')
        context.check()
        # Persist all paths BEFORE moving the old folder; the recovery button covers a process crash.
        receipt = {'device': serial, 'bundle': bundle, 'stage': stage, 'backup': backup,
                   'phase': 'activation_prepared', 'verified_files': total}
        context.save(resource_transfer=receipt)
        moved_old = False
        if await rpc(app.exists(target)):
            if (await rpc(app.stat(target))).get('st_ifmt') != 'S_IFDIR':
                raise SetupError('现有 extend 不是普通目录，未替换。')
            await rpc(app.rename(target, backup))
            moved_old = True
        try:
            # Deliberately no cancellation point inside this short activation transaction.
            await rpc(app.rename(stage, target))
        except BaseException:
            if moved_old and not await rpc(app.exists(target)) and await rpc(app.exists(backup)):
                await rpc(app.rename(backup, target))
            raise
        receipt['phase'] = 'activated'
        receipt['old_extend_retained'] = moved_old
        context.save(resource_transfer=receipt)
        context.emit(f'{total} 项扩展资源均已读回校验并激活；旧资源目录已保留。', 1)


async def install_resources(context, serial, bundle):
    from pymobiledevice3.services.house_arrest import HouseArrestService
    async with connect(serial) as client:
        await validate_game(client, bundle, context.manifest)
        async with await HouseArrestService.create(client, bundle) as app:
            await ensure_no_pending_activation(context, serial, bundle, app)
            await transfer_expansions(context, serial, bundle, app)


def pending_record(context, serial, bundle):
    import json
    data = json.loads(context.journal.read_text(encoding='utf-8')) if context.journal.exists() else {}
    row = data.get('resource_transfer', {})
    if row.get('phase') != 'activation_prepared':
        return None
    if row.get('device') != serial or row.get('bundle') != bundle:
        raise SetupError('待恢复记录属于另一设备/应用，请先选择原设备与原应用。')
    # Journal path strings never grant arbitrary remote filesystem access.
    for key, prefix in (('backup', '/Documents/extend.crows-backup-'), ('stage', '/Documents/extend.crows-staging-')):
        value = row.get(key, '')
        suffix = value.removeprefix(prefix)
        if not value.startswith(prefix) or not suffix or any(c not in '0123456789abcdef-' for c in suffix):
            raise SetupError('恢复记录路径无效，未操作设备目录。')
    return row


async def ensure_no_pending_activation(context, serial, bundle, app):
    row = pending_record(context, serial, bundle)
    if row and not await rpc(app.exists('/Documents/extend')) and await rpc(app.exists(row['backup'])):
        raise SetupError('上次激活被中断；请先点击“恢复中断前的资源目录”。')


async def recover_activation(context, serial, bundle):
    from pymobiledevice3.services.house_arrest import HouseArrestService
    game_bundle(bundle)
    row = pending_record(context, serial, bundle)
    if not row:
        raise SetupError('没有需要恢复的激活记录。')
    async with connect(serial) as client:
        await validate_game(client, bundle, context.manifest)
        async with await HouseArrestService.create(client, bundle) as app:
            await recover_with_app(context, app, row)


async def recover_with_app(context, app, row):
    target = '/Documents/extend'
    if await rpc(app.exists(target)):
        context.emit('当前 extend 目录存在；未移动或删除任何目录，请检测资源。')
        return
    if not await rpc(app.exists(row['backup'])) or (await rpc(app.stat(row['backup']))).get('st_ifmt') != 'S_IFDIR':
        raise SetupError('旧资源备份目录不存在或类型不符，未执行恢复。')
    await rpc(app.rename(row['backup'], target))
    context.save(resource_transfer={**row, 'phase': 'old_restored'})
    context.emit('已恢复中断前的资源目录，暂存资源仍保留。')


async def prepare_pairing(context, serial, bundle):
    from pymobiledevice3.services.house_arrest import HouseArrestService
    signed_bundle(bundle, STORE_PREFIX)
    async with connect(serial) as client:
        async with await HouseArrestService.create(client, bundle) as app:
            source = '/Documents/PairingFile_RemoteRP.plist'
            if not await rpc(app.exists(source)):
                raise SetupError('SideStore 内还没有这台设备的配对文件。请在 iLoader 点击“管理配对文件”，再点 SideStore 旁边的“放置”，回来重试。')
            await regular_file(app, source, 65536)
            raw = await rpc(app.get_file_contents(source))
            encoded = pure_remote_pairing(raw)
            target = '/Documents/RemotePairing-Only.mobiledevicepairing'
            if await rpc(app.exists(target)):
                await regular_file(app, target, 65536)
                if await rpc(app.get_file_contents(target)) != encoded:
                    raise SetupError('已有不同的纯远程配对文件，未覆盖；请在 SideStore 确认当前配对来源。')
            else:
                await rpc(app.set_file_contents(target, encoded))
            if await rpc(app.get_file_contents(target)) != encoded or await rpc(app.get_file_contents(source)) != raw:
                raise SetupError('配对文件回读失败。')
    context.save(pairing_export_prepared=True, sidestore_bundle=bundle)
    context.emit('纯 RP 配对文件已放入同一个 SideStore 容器；原文件及密钥不变，未导出到电脑。', 1)


async def stage_sidestore_ipa(context, serial, bundle):
    from pymobiledevice3.services.house_arrest import HouseArrestService
    signed_bundle(bundle, STORE_PREFIX)
    descriptor = context.manifest['compatible']
    path = context.verify(descriptor)
    async with connect(serial) as client:
        async with await HouseArrestService.create(client, bundle) as app:
            target = '/Documents/' + path.name
            if await rpc(app.exists(target)):
                if await read_hash(context, app, target, descriptor['bytes']) != descriptor['sha256']:
                    raise SetupError('SideStore 中有不同的同名 IPA，未覆盖。')
                context.emit('SideStore 中的兼容 IPA 已核对一致。', 1)
                return
            await free_space(app, descriptor['bytes'])
            stage = target + '.partial-' + uuid.uuid4().hex
            handle = await rpc(app.fopen(stage, 'w'))
            digest = hashlib.sha256()
            done = 0
            try:
                with path.open('rb') as stream:
                    while block := stream.read(BLOCK):
                        context.check()
                        digest.update(block)
                        await rpc(app.fwrite(handle, block))
                        done += len(block)
                        context.emit(f'复制兼容 IPA：{done / 1024**2:.0f}/{descriptor["bytes"] / 1024**2:.0f} MB', done / descriptor['bytes'])
            finally:
                await rpc(app.fclose(handle))
            if done != descriptor['bytes'] or digest.hexdigest() != descriptor['sha256']:
                raise SetupError('传输时源文件摘要不符，未激活暂存 IPA。')
            if await read_hash(context, app, stage, descriptor['bytes']) != descriptor['sha256']:
                raise SetupError('IPA 的 USB 读回校验失败。')
            await rpc(app.rename(stage, target))
    context.save(sidestore_ipa_transferred=True, sidestore_bundle=bundle)
    context.emit('兼容 IPA 已放入 SideStore 并通过完整 SHA-256 读回校验。', 1)
