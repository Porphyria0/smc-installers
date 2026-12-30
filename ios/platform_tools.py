"""Inspect Windows prerequisites and launch bundled, hash-pinned official tools."""
import ctypes
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import winreg
import core

WEBVIEW_ID='{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'


def registry_value(root, path, name):
    for access in (winreg.KEY_READ|winreg.KEY_WOW64_32KEY,winreg.KEY_READ|winreg.KEY_WOW64_64KEY):
        try:
            with winreg.OpenKey(root,path,0,access) as key:return winreg.QueryValueEx(key,name)[0]
        except OSError:pass
    return None


def inspect():
    service=registry_value(winreg.HKEY_LOCAL_MACHINE,r'SYSTEM\CurrentControlSet\Services\Apple Mobile Device Service','ImagePath')
    common=[Path(os.environ.get('CommonProgramFiles','C:/Program Files/Common Files'))/'Apple/Mobile Device Support/MobileDevice.dll',
            Path('C:/Program Files/Common Files/Apple/Mobile Device Support/MobileDevice.dll')]
    webview=False
    for root in (winreg.HKEY_LOCAL_MACHINE,winreg.HKEY_CURRENT_USER):
        value=registry_value(root,'Software\\Microsoft\\EdgeUpdate\\Clients\\'+WEBVIEW_ID,'pv')
        if value and value!='0.0.0.0':webview=True
    return {'apple_driver_present':bool(service or any(p.is_file() for p in common)),
            'webview_present':webview,'platform_supported':os.name=='nt' and ctypes.sizeof(ctypes.c_void_p)==8}


def verify_component(context, key):
    rows=json.loads((core.resource_root()/'platform-files.json').read_text(encoding='utf-8'))
    row=next((r for r in rows if r['key']==key),None)
    if not row:raise core.SetupError('未知组件，未运行任何安装器。')
    base = context.directory.parent if core.compact_package() else core.package_root()
    path=base/'platform-installers'/row['name']
    if core.compact_package() and not path.is_file():
        raise core.SetupError('小更新需要使用原完整包中的电脑组件。请选原包内的 game-files，并保留旁边的 platform-installers 文件夹。')
    context.verify(row,path)
    return path


def launch_component(context, key):
    path=verify_component(context,key)
    context.check()
    # The vendor's own installer owns its EULA, UAC and cancel UI. No silent acceptance.
    return subprocess.Popen([str(path)],cwd=path.parent,shell=False)


def launch_loader(context, temp_parent=None, *, ipa_bytes=None):
    """Always launch the pinned portable runtime, including on the temporary drive path."""
    path = core.verified_tool(context, 'iloader_runtime')
    context.check()
    if temp_parent is None:
        try:
            return subprocess.Popen([str(path)], cwd=path.parent, shell=False)
        except OSError:
            raise core.SetupError('无法打开随包 iLoader '+core.current_loader_version()+'。请先关闭旧版，检查 WebView2 和运行库，再看「安装诊断」。') from None

    temp = loader_temp_directory(temp_parent, ipa_bytes)
    started = False
    try:
        env = os.environ.copy()
        env.update(TMP=str(temp), TEMP=str(temp))
        context.check()
        process = subprocess.Popen([str(path)], cwd=path.parent, env=env, shell=False)
        started = True
        return process
    except OSError as error:
        if getattr(error, 'winerror', None) == 112:
            raise core.SetupError('Windows 报告剩余空间不足（错误 112）。请给系统盘预留少量启动空间，再选择有足够空间的临时磁盘。') from None
        raise core.SetupError('新版 iLoader 未能启动。请解压完整安装包，并确认 Windows 运行组件已安装。') from None
    finally:
        if not started:
            remove_empty_temp(temp)


def loader_temp_directory(parent, ipa_bytes):
    folder = Path(parent)
    if not folder.is_absolute():
        raise core.SetupError('请选择电脑本地磁盘上已有的文件夹。')

    try:
        require_local_drive(folder)
        folder = folder.resolve(strict=True)
        require_local_drive(folder)
        if not folder.is_dir():
            raise core.SetupError('请选择电脑本地磁盘上已有的文件夹。')
        # Reject a clearly insufficient volume. One IPA is a lower bound, not a full space estimate.
        if shutil.disk_usage(folder).free < max(1, ipa_bytes or 0):
            raise core.SetupError('所选电脑磁盘的临时空间不足。请选择空间更大的本地磁盘，Crow 游戏建议至少预留 12 GB。')
        temp = Path(tempfile.mkdtemp(prefix='crow-iloader-', dir=folder))
        try:
            with tempfile.TemporaryFile(dir=temp) as probe:
                probe.write(b'\0')
                probe.flush()
        except OSError:
            remove_empty_temp(temp)
            raise
        return temp
    except (OSError, RuntimeError):
        raise core.SetupError('无法在所选位置创建临时文件夹。请选择有写入权限且空间充足的本地文件夹。') from None


def require_local_drive(folder):
    get_drive_type = ctypes.windll.kernel32.GetDriveTypeW
    get_drive_type.argtypes = [ctypes.c_wchar_p]
    get_drive_type.restype = ctypes.c_uint
    # DRIVE_REMOVABLE = 2, DRIVE_FIXED = 3.
    if get_drive_type(folder.anchor) not in (2, 3):
        raise core.SetupError('请选择电脑本地磁盘上已有的文件夹。')


def remove_empty_temp(folder):
    # Only clean up a new, empty directory when launch cannot proceed.
    try:
        folder.rmdir()
    except OSError:
        pass


def request_start_apple_service():
    """Ask Windows to start only the Apple device service; user handles UAC.

    This does not stop a running service, edit pairing records, or change ACLs.
    Returning means the request was launched, not that the service has started.
    """
    if not registry_value(winreg.HKEY_LOCAL_MACHINE,r'SYSTEM\CurrentControlSet\Services\Apple Mobile Device Service','ImagePath'):
        raise core.SetupError('Apple 驱动服务尚未安装，请先运行随包的 Apple 安装器。')
    exe=Path(os.environ.get('SYSTEMROOT','C:/Windows'))/'System32/sc.exe'
    function=ctypes.windll.shell32.ShellExecuteW
    function.argtypes=[ctypes.c_void_p,ctypes.c_wchar_p,ctypes.c_wchar_p,ctypes.c_wchar_p,ctypes.c_wchar_p,ctypes.c_int]
    function.restype=ctypes.c_void_p
    result=function(None,'runas',str(exe),'start "Apple Mobile Device Service"',None,0)
    if not result or result<=32:
        raise core.SetupError('管理员确认未完成或启动请求被拒绝。请保留当前状态，不会自动清除配对记录。')
    return True
