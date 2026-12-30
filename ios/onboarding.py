"""Offline instructions and a separate, explicitly requested, read-only USB check."""
import asyncio
import queue
import threading
import tkinter as tk
from tkinter import ttk

import core
import device
from workflow import game_choices

ACCOUNT = 'smc_login.json'
FOLDER = 'Super Mecha Champions'
LOCATION = '文件  →  浏览  →  我的 iPad  →  Super Mecha Champions'
BACKUPS = r'%LOCALAPPDATA%\CrowIOSInstaller\private-backups'
WARNING = '旧账号只有这一份时，先别卸载或覆盖游戏。登录文件含有凭据，不要发到群里。'
NAV = (('sign', '全能签安装'), ('access', '开启文件访问'),
       ('account', '账号位置与备份'), ('check', '只查账号文件'))

# Reused in the plain text release guide and in the window. Keep each action separate.
PAGES = {
    'sign': (
        '用全能签安装，再回电脑导入资源',
        '适合已有全能签和有效签名证书的玩家。只想找回原账号，请先看「账号位置与备份」。',
        (
            ('1   找到游戏安装包', '在完整版里打开游戏文件夹（game-files）。将下面的文件传到自己的手机或平板。\n存入苹果自带的「文件」，不用解压。\n' + core.GAME_IPA),
            ('2   导入全能签', '点全能签的「设置」→「导入文件」，选择游戏安装包（IPA）。\n也可以从「文件」里把安装包共享给全能签。'),
            ('3   打开签名配置', '点底部「资源」→ 上方「应用（App）」。点游戏安装包，选「签名」。\n选择自己的有效证书。不要开启多开。'),
            ('4   先核对原账号', '首次安装保留默认应用标识（Bundle Identifier）。已有角色要先单独备份。\n更新时沿用原签名身份和完整应用标识，包括后缀。没有备份或无法确认时先停下。'),
            ('5   开启文件访问', '点「更多设置」，下滑打开「开启文件访问」。部分版本直接在「签名配置」下方显示。\n找不到开关时点本页上方「开启文件访问」，别随意改其他选项。'),
            ('6   签名并安装', '点「立即签名」。完成后在「已签名」里选游戏，点「安装」。\n若已勾选「签名后立即安装」，按系统提示操作一次即可。要求删除旧游戏时取消。'),
            ('7   打开一次游戏', '看到游戏初始画面后，打开多任务，把游戏卡片向上划掉。迁移旧账号时先不要创建新角色。'),
            ('8   回向导导入资源', '首页点「已用全能签安装，只导入资源」。接数据线，解锁并信任电脑。核对游戏和设备，按提示确认游戏已关闭。等 24 项资源全部读回校验通过。'),
        ),
        '全能签路线不需要在 iLoader 登录，也不配置 SideStore 续签。证书有效期和续签请在原签名工具里确认。'),
    'access': (
        '「我的 iPad」里没有游戏文件夹',
        '先检查位置和安装版本。电脑能读到文件，不一定代表平板的「文件」也能显示它。',
        (
            ('1   确认在设备本地找', '打开一次乌鸦服，再从多任务划掉。打开系统「文件」，展开左侧边栏。\n在「位置」选「我的 iPad」或「我的 iPhone」。不要停在「最近项目」、云盘或「下载」。'),
            ('2   搜英文名', '先搜 Super Mecha Champions（机动都市阿尔法），也可以搜 smc_login。\n签名时改过名字的，也找一下改后的名字。找到文件就先备份，不用重新签名。'),
            ('3   仍然没有时先保住账号', '点上方「只查账号文件」。电脑能读到时，打开电脑上的「Apple 设备」。\n点「文件」→ 游戏 →「文稿」。选中 smc_login.json 后点「存储」。'),
            ('4   全能签里怎样打开', '点「资源」→「应用」→ 游戏安装包 →「签名」。先看「签名配置」下方。\n有「更多设置」就点进去，向下找「开启文件访问」并打开。菜单随版本变化。'),
            ('5   让设置生效', '开关只影响接下来签名的安装包。旧号已备份或首次安装，才按「全能签安装」重新签名并安装。沿用原证书和原应用标识，不要多开。安装后再启动一次游戏并彻底退出。'),
            ('6   仍没有开关或没有备份', '先保留能用的游戏。记录全能签版本和游戏版本。求助时只截签名设置区域，遮住证书、设备编号、邮箱和验证码。不要自己新建同名文件夹。'),
        ),
        '电脑也看不到该游戏时，当前安装包可能未开放共享。打不开目录不代表账号已丢失。别尝试删除重装。'),
    'account': (
        '找到登录文件，先复制一份',
        LOCATION,
        (
            ('1   先彻底退出游戏', '从多任务界面划掉游戏。打开苹果自带的「文件」，展开边栏，点「我的 iPad」。用手机时选「我的 iPhone」。'),
            ('2   打开游戏目录', '找机动都市阿尔法的英文名 Super Mecha Champions。打开后就能看到第一层。\n如果文件扩展名被隐藏，搜索 smc_login 即可。'),
            ('实机目录节选', 'Super Mecha Champions\n    ├─ smc_login.json     ← 账号登录文件\n    ├─ extend                 游戏资源文件夹\n    ├─ crows                   游戏文件夹\n    └─ log.txt                  游戏日志'),
            ('3   复制到游戏目录以外', '长按 smc_login.json，点「拷贝」。返回「我的 iPad」，新建备份文件夹。\n打开备份文件夹，在空白处长按并粘贴。不要移动原件。两台设备各留一份。'),
            ('4   需要导入时', '确认两边都已备份。需要跨平台转换的，先转成苹果设备使用的格式。\n将文件放回游戏目录第一层，名称必须为 smc_login.json。\n不要放进 extend 或 crows，也不要再建一层 Documents（文稿）。'),
            ('5   核对角色', '重新打开游戏，核对昵称和玩家编号。出现新角色、文件不一致或不确定哪个账号时，先停下，保留原件和备份。'),
            ('在电脑上找向导备份', '首页「电脑账号备份」打开的是这台电脑保存的副本。每次备份分别存放。首次安装或未生成登录文件时，可能还没有副本。\n' + BACKUPS),
            ('用安装器自动备份 / 换号', '不用手动找目录：在向导首页最下方点「备份 / 切换账号」。先点「导出当前账号备份…」保存当前账号（保存的就是 smc_login.json 本身，纯 JSON 文件）；需要换号时，划掉游戏后点「选择备份并切换账号…」直接导入这个 .json 文件。导入前会自动备份当前账号，可点「导回切换前的账号」；备份文件含登录凭据，不要发给别人。\nPC（Nightfall）或安卓的备份不能直接导入 iPhone：先点同一条上的「存档中转站」（或账号窗口里的同名按钮），在浏览器里本地转换成 iOS 的 smc_login.json，再回来导入。'),
        ),
        WARNING),
    'check': (
        '检查设备上的账号文件',
        '不需要游戏安装包。检查不会读取账号内容、替你备份、签名或导入资源。',
        (
            ('1   连接一台设备', '用数据线连接一台 iPhone 或 iPad。解锁设备，按系统提示信任自己的电脑。先在多任务中划掉游戏。'),
            ('2   检测已装的游戏', '点「检测设备」。同名游戏可能有不同版本，请核对完整的应用标识。\n随包乌鸦服版本为 1.0.18257，构建号为 2062603。'),
            ('3   查看结果', '选择要检查的游戏，点「检查所选游戏」。只查询应用共享设置和登录文件的类型及大小。不检查登录是否有效。'),
        ),
        '如果电脑未识别设备，请确认已安装 Apple 设备驱动，并检查数据线和信任状态。'),
}


def page_text(key):
    title, lead, sections, note = PAGES[key]
    return '\n\n'.join([title, lead, *(h + '\n' + p for h, p in sections), note])


def manual_text():
    header = ('乌鸦服  ·  全能签与账号指南  ' + core.VERSION + '\n' + core.CREDITS + '\n' + WARNING)
    chapters = [f'【{label}】\n\n' + page_text(key) for key, label in NAV]
    return '\n\n\n'.join([header, *chapters]) + '\n'


def compatible(row, manifest):
    return (str(row.get('CFBundleShortVersionString')) == manifest['app_version']
            and str(row.get('CFBundleVersion')) == manifest['app_build'])


def sharing_hint(row):
    if row.get('UIFileSharingEnabled') is not True:
        return '电脑文件共享未确认'
    if (row.get('LSSupportsOpeningDocumentsInPlace') is True
            or row.get('UISupportsDocumentBrowser') is True):
        return '电脑共享与「文件」访问已声明'
    return '电脑共享已开启，设备「文件」访问待确认'


def choice_label(row):
    return (f"{row.get('CFBundleShortVersionString', '版本未知')}  /  {row.get('CFBundleVersion', '构建号未知')}  ·  "
            f"{row.get('CFBundleDisplayName') or FOLDER}  ·  {row['CFBundleIdentifier']}")


async def scan_games():
    serials = await device.devices()
    if len(serials) != 1:
        raise core.SetupError('请只连接要检查的那一台设备。解锁并确认信任电脑后，再点「检测设备」。')
    serial = serials[0]
    rows = game_choices(await device.applications(serial), external=True)
    if not rows:
        raise core.SetupError('没有检测到可识别的游戏。请核对已安装的版本和应用标识。自定义标识可能不在列表里。')
    if len({r['CFBundleIdentifier'] for r in rows}) != len(rows):
        raise core.SetupError('检测结果有重复的应用标识。请先确认安装情况，不要卸载游戏。')
    return serial, rows


async def inspect_selected(serial, row):
    manifest = core.load_manifest()
    if not compatible(row, manifest):
        return '所选版本或构建号与随包乌鸦服不符。没有访问它的目录。请先核对同名游戏。'
    if row.get('UIFileSharingEnabled') is not True:
        return '设备未确认这份游戏已开启电脑文件共享。无法判断账号文件是否存在。请看「开启文件访问」，不要卸载游戏。'
    status, visible = await device.check_account_location(serial, row['CFBundleIdentifier'], manifest)
    result = {
        'present': '已找到 smc_login.json。它在游戏共享目录的第一层。未打开文件，也未创建备份。',
        'not_seen': '本次没查到 smc_login.json。首次使用时可能还没生成。若有旧号，先核对同名应用，不要创建新角色。',
        'unexpected': '检测到同名项目，但类型或大小异常。请先保留现状，不要覆盖或删除。',
    }[status]
    return result + '\n' + (
        '应用已声明支持系统「文件」。可在「我的 iPad」或「我的 iPhone」中搜索游戏英文名。'
        if visible else '未确认系统「文件」访问。请先在电脑「Apple 设备」里查看游戏文稿，按「开启文件访问」排查。')


class GuideBook:
    """One modal per user request. Device reads are opt-in and never alter installer state."""

    NAVY = '#102a43'
    BG = '#edf3f7'
    CARD = '#ffffff'
    BORDER = '#d5e2eb'
    INK = '#16324a'
    BODY = '#3f5d76'
    TEAL = '#0b7a73'
    TEAL_DARK = '#065e59'
    TEAL_SOFT = '#dcefee'

    def __init__(self, parent, key, backups, allow_scan):
        self.window = win = tk.Toplevel(parent)
        win.title('全能签与账号指南  ·  乌鸦服  ·  ' + core.CREDITS)
        win.transient(parent)
        win.configure(bg=self.BG)
        w, h = min(960, win.winfo_screenwidth() - 48), min(700, win.winfo_screenheight() - 112)
        win.geometry(f'{w}x{h}+{max(0, (win.winfo_screenwidth() - w) // 2)}+{max(0, (win.winfo_screenheight() - h) // 2 - 12)}')
        win.minsize(min(w, 750), min(h, 560))
        self.allow_scan, self.backups = allow_scan, backups
        self.pending = False
        self.events = queue.Queue()
        self.serial, self.rows = '', []
        self.nav = {}
        header = tk.Frame(win, bg=self.NAVY, padx=20, pady=12)
        header.pack(fill='x')
        tk.Label(header, text='▍全能签与账号指南', bg=self.NAVY, fg='white',
                 font=('Microsoft YaHei UI', 15, 'bold')).pack(side='left')
        tk.Label(header, text=core.CREDITS, bg=self.NAVY, fg='#a9d6d3',
                 font=('Microsoft YaHei UI', 9)).pack(side='right')
        tabs = tk.Frame(win, bg=self.BG, padx=18, pady=10)
        tabs.pack(fill='x')
        for page, label in NAV:
            button = tk.Button(tabs, text=label, font=('Microsoft YaHei UI', 10, 'bold'),
                               command=lambda k=page: self.show(k), bd=0, cursor='hand2',
                               padx=14, pady=7, activebackground=self.TEAL_SOFT, activeforeground=self.TEAL_DARK)
            button.pack(side='left', padx=(0, 6))
            self.nav[page] = button
        self.bottom = tk.Frame(win, bg=self.BG, padx=18, pady=10)
        self.bottom.pack(side='bottom', fill='x')
        ttk.Button(self.bottom, text='返回向导', command=self.close).pack(side='right')
        self.copy = ttk.Button(self.bottom, text='复制登录文件名', command=self.copy_name)
        self.copy.pack(side='left')
        ttk.Button(self.bottom, text='查看电脑备份', command=self.backups).pack(side='left', padx=8)
        tk.Label(self.bottom, text=f'原创 {core.ORIGINAL_AUTHOR} · 修改 {core.MODIFIERS}', bg=self.BG, fg='#7b8fa1',
                 font=('Microsoft YaHei UI', 8)).pack(side='left', padx=6)
        self.panel = tk.Frame(win, bg='#e4eff4', padx=14, pady=10, highlightthickness=1, highlightbackground=self.BORDER)
        controls = tk.Frame(self.panel, bg='#e4eff4')
        controls.pack(fill='x', pady=(0, 6))
        self.detect = ttk.Button(controls, text='检测设备', command=self.scan)
        self.detect.pack(side='left')
        self.check = ttk.Button(controls, text='检查所选游戏', command=self.check_game)
        self.check.pack(side='right')
        self.games = ttk.Combobox(controls, state='readonly')
        self.games.pack(side='left', fill='x', expand=True, padx=8)
        self.games.bind('<<ComboboxSelected>>', lambda _: self.selection())
        self.outcome = tk.StringVar(value='尚未检测。先连接一台设备，再点「检测设备」。')
        label = tk.Label(self.panel, textvariable=self.outcome, justify='left', anchor='w',
                         bg='#e4eff4', fg='#0e494d', padx=2, pady=2,
                         font=('Microsoft YaHei UI', 10), wraplength=w - 110)
        label.pack(fill='x')
        label.bind('<Configure>', lambda e: label.configure(wraplength=max(120, e.width - 36)))
        self.text_card = tk.Frame(win, bg=self.CARD, highlightthickness=1, highlightbackground=self.BORDER)
        self.text_card.pack(fill='both', expand=True, padx=18, pady=(0, 4))
        self.pane = self.text_card
        self.text = t = tk.Text(self.text_card, bd=0, wrap='char', padx=24, pady=16, width=24, height=6,
                                font=('Microsoft YaHei UI', 11), fg=self.BODY, bg=self.CARD, cursor='arrow',
                                spacing2=5, relief='flat')
        bar = ttk.Scrollbar(self.text_card, command=t.yview)
        t.configure(yscrollcommand=bar.set)
        bar.pack(side='right', fill='y')
        t.pack(side='left', fill='both', expand=True)
        t.tag_configure('title', font=('Microsoft YaHei UI', 17, 'bold'), foreground=self.INK, spacing3=8)
        t.tag_configure('lead', font=('Microsoft YaHei UI', 11, 'bold'), foreground=self.TEAL_DARK, spacing3=10)
        t.tag_configure('step', font=('Microsoft YaHei UI', 11, 'bold'), foreground='#105965', spacing1=12, spacing3=4)
        t.tag_configure('note', foreground='#8a5300', background='#fff4dc', spacing1=12, spacing3=10)
        t.tag_configure('identifier', foreground=self.TEAL_DARK, background='#d7f0e9',
                        font=('Microsoft YaHei UI', 11, 'bold'))
        win.bind('<Escape>', lambda _: self.close())
        win.protocol('WM_DELETE_WINDOW', self.close)
        self.show(key)
        win.grab_set()
        win.focus_set()

    def show(self, key):
        if self.pending:
            return
        title, lead, sections, note = PAGES[key]
        for page, button in self.nav.items():
            if page == key:
                button.configure(bg=self.TEAL, fg='white')
            else:
                button.configure(bg='#dbe8ef', fg='#234e6a')
        self.panel.pack_forget()
        if key == 'check':
            self.panel.pack(side='bottom', fill='x', padx=18, pady=(0, 8), before=self.text_card)
            self.check.configure(state='normal' if self.games.current() >= 0 else 'disabled')
        self.copy.configure(text='复制登录文件名')
        t = self.text
        t.configure(state='normal')
        t.delete('1.0', 'end')
        t.insert('end', title + '\n', 'title')
        t.insert('end', lead + '\n', 'lead')
        for subtitle, paragraph in sections:
            t.insert('end', subtitle + '\n', 'step')
            t.insert('end', paragraph + '\n')
        t.insert('end', note, 'note')
        for token in (ACCOUNT, core.GAME_IPA, '1.0.18257', '2062603'):
            pos = '1.0'
            while pos := t.search(token, pos, stopindex='end', exact=True):
                end = t.index(f'{pos}+{len(token)}c')
                t.tag_add('identifier', pos, end)
                pos = end
        t.configure(state='disabled')
        t.yview_moveto(0)

    def copy_name(self):
        self.window.clipboard_clear()
        self.window.clipboard_append(ACCOUNT)
        self.copy.configure(text='已复制 smc_login.json')

    def selection(self):
        index = self.games.current()
        if self.pending or not 0 <= index < len(self.rows):
            self.check.configure(state='disabled')
            return
        row = self.rows[index]
        self.outcome.set('已选  ' + choice_label(row) + '\n' + sharing_hint(row) + '。请核对后再检查。')
        self.check.configure(state='normal')

    def scan(self):
        if self.pending:
            return
        self.serial, self.rows = '', []
        self.games.set('')
        self.games.configure(values=())
        self.check.configure(state='disabled')
        self.request('scan', scan_games)

    def check_game(self):
        index = self.games.current()
        if self.pending or not self.serial or not 0 <= index < len(self.rows):
            return
        serial, row = self.serial, self.rows[index]
        self.request('check', lambda: inspect_selected(serial, row))

    def request(self, action, operation):
        if self.pending:
            return
        if not self.allow_scan():
            self.outcome.set('请等当前安装操作结束，再回首页使用独立检查。')
            return
        self.pending = True
        for button in (self.detect, self.check, self.games, *self.nav.values()):
            button.configure(state='disabled')
        self.outcome.set('正在通过数据线只读检查。请保持解锁，等待结果。')

        def work():
            async def bounded():
                return await asyncio.wait_for(operation(), timeout=25)
            try:
                result = action, asyncio.run(bounded())
            except core.SetupError as exc:
                result = 'error', str(exc)
            except Exception:
                result = 'error', '未能完成读取。确认设备已解锁、信任电脑、连接稳定。无法判断账号是否存在。'
            self.events.put(result)
        core.start_worker(work)
        self.window.after(100, self.poll)

    def poll(self):
        try:
            action, result = self.events.get_nowait()
        except queue.Empty:
            self.window.after(100, self.poll)
            return
        self.pending = False
        for button in (self.detect, *self.nav.values()):
            button.configure(state='normal')
        self.games.configure(state='readonly')
        self.check.configure(state='normal' if self.games.current() >= 0 else 'disabled')
        if action == 'scan':
            self.serial, self.rows = result
            self.games.configure(values=[choice_label(row) for row in self.rows])
            if len(self.rows) == 1:
                self.games.current(0)
                self.selection()
            else:
                self.outcome.set(f'找到 {len(self.rows)} 份游戏。请在上方列表选择正确的版本和完整应用标识。')
        else:
            self.outcome.set(result)

    def close(self):
        if self.pending:
            self.outcome.set('正在结束本次只读查询，请等结果出现后再关闭。')
            return
        self.window.destroy()
