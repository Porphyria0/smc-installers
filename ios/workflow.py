"""Small explicit foreground-install state. It never treats a journal as device proof."""
from dataclasses import dataclass
from pathlib import Path
from core import SetupError, signed_bundle, game_bundle, GAME_PREFIX, STORE_PREFIX


@dataclass
class Session:
    directory: str
    files_ready: bool = False
    serial: str = ''
    game: str = ''
    store: str = ''
    installation_verified: bool = False
    game_closed_confirmed: bool = False
    resources_completed: bool = False
    store_self_refresh_confirmed: bool = False
    store_ipa_completed: bool = False
    takeover_verified: bool = False
    unplug_refresh_confirmed: bool = False
    external_signing: bool = False

    def select(self, serial, game=''):
        if not serial or type(serial) is not str:
            raise SetupError('请先选择自己的 iPhone 或 iPad。')
        if game:
            (game_bundle(game) if self.external_signing else signed_bundle(game, GAME_PREFIX))
        if serial != self.serial or game != self.game:
            self.serial, self.game = serial, game
            self.store = ''
            self.installation_verified = self.game_closed_confirmed = self.resources_completed = False
            self.reset_renewal()

    def set_external(self, external):
        """Switch install mode cleanly; a mode change invalidates prior device proof."""
        if bool(external) == self.external_signing:
            return
        self.external_signing = bool(external)
        self.game = ''
        self.store = ''
        self.installation_verified = self.game_closed_confirmed = self.resources_completed = False
        self.reset_renewal()

    def change_directory(self, directory):
        if str(Path(directory).resolve()) != str(Path(self.directory).resolve()):
            self.directory = directory
            self.files_ready = self.installation_verified = self.game_closed_confirmed = self.resources_completed = False
            self.reset_renewal()

    def reset_renewal(self):
        self.store_self_refresh_confirmed = self.store_ipa_completed = False
        self.takeover_verified = self.unplug_refresh_confirmed = False

    def need_game(self):
        if not self.files_ready or not self.serial or not self.game:
            raise SetupError('请先完成文件检查、选择设备并验证游戏。')
        (game_bundle(self.game) if self.external_signing else signed_bundle(self.game, GAME_PREFIX))

    def need_resource_write(self):
        self.need_game()
        if not self.installation_verified or not self.game_closed_confirmed:
            raise SetupError('请先验证安装，再打开游戏一次并从多任务划掉。')

    def need_store_write(self):
        self.need_game()
        if not self.installation_verified:
            raise SetupError('请先验证设备上的游戏，再准备续签。')
        signed_bundle(self.store, STORE_PREFIX)
        if not self.store_self_refresh_confirmed:
            raise SetupError('请先在设备上看到 SideStore 自身刷新成功。')

    def need_takeover_verification(self):
        self.need_store_write()
        if not self.store_ipa_completed:
            raise SetupError('请先复制并校验 SideStore 使用的游戏 IPA。')

    def need_unplugged_check(self):
        self.need_takeover_verification()
        if not self.takeover_verified:
            raise SetupError('请先核对 SideStore 接管后的原应用标识、账号和资源。')


def game_choices(snapshot, external=False):
    rows=[]
    for row in snapshot['apps']:
        try:
            if external:game_bundle(row.get('CFBundleIdentifier'))
            else:signed_bundle(row.get('CFBundleIdentifier'), GAME_PREFIX)
        except (SetupError, TypeError):continue
        rows.append(row)
    return rows


def choose_installed_game(snapshot, before, preferred, manifest, external=False):
    installed=game_choices(snapshot, external)
    matching_version=[r for r in installed
          if str(r.get('CFBundleShortVersionString')) == manifest['app_version']
          and str(r.get('CFBundleVersion')) == manifest['app_build']]
    rows=[r for r in matching_version if r.get('UIFileSharingEnabled') is True]
    if preferred:
        selected = [r for r in installed if r['CFBundleIdentifier']==preferred]
        if len(selected)!=1:
            raise SetupError('未能唯一确认刚才选择的游戏。请保留原游戏并重新检测。')
        if selected[0] not in matching_version:
            raise SetupError('所选游戏的版本或构建号与乌鸦服安装包不符。请核对版本和完整应用标识，不要卸载旧游戏。')
        matching=[r for r in rows if r['CFBundleIdentifier']==preferred]
        if len(matching)!=1:raise SetupError('设备未确认这份游戏已开启文件共享。请看「开启文件访问」，先保留旧游戏和账号。')
        return preferred
    if matching_version and not rows:
        raise SetupError('游戏版本符合，但设备未确认文件共享。请看「开启文件访问」，不要先卸载。')
    new=[r for r in rows if r['CFBundleIdentifier'] not in before]
    candidates=new if new else rows
    if len(candidates)!=1:raise SetupError('没有唯一可确认的正确游戏。请保留现状，确认安装成功并明确选择目标应用。')
    return candidates[0]['CFBundleIdentifier']
