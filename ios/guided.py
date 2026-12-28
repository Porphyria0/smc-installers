"""Foreground Chinese step-by-step installer. No credential collection or hidden installs."""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import webbrowser
import core
import device
import onboarding
import platform_tools
from workflow import Session, game_choices, choose_installed_game
from friendly_errors import explain_error
from diagnostics import DiagnosticsWindow, identify_error, topic_for_stage

VPN_PROJECT='https://github.com/jkcoxson/LocalDevVPN'
VPN_MISSING=('没有检测到本地连接工具「猫咪」（LocalDevVPN）。它已从苹果商店下架。\n'
             '请返回首页，点「只配置续签」→「电脑续签」。曾下载过的玩家可先到苹果商店的已购项目里尝试恢复。')
CREATOR_PAGE='https://space.bilibili.com/226055035'
CREATOR_SUPPORT=(
    '卟啉君制作 · B 站个人空间\n' + CREATOR_PAGE + '\n\n'
    '如果教程帮到了你，欢迎点赞、投币、关注。主页如有「充电」入口，也可以自愿打赏支持。\n'
    '安装器和教程免费使用。现在打开个人空间吗？'
)

MANUAL_RENEWAL=(
    '以后在签名到期前手动续签，免费 Apple 账户的签名通常为 7 天。\n'
    '① 连上无线网络（Wi-Fi），打开本地连接工具 LocalDevVPN，点「连接（Connect）」。\n'
    '② 打开续签工具 SideStore →「我的应用（My Apps）」，点游戏右侧的天数或「全部刷新（Refresh All）」，等刷新明确成功。'
)

STORE_INSTALL_HELP=(
    '配对或连接异常：导入本机的 RemotePairing-Only.mobiledevicepairing，设为 Preferred，'
    '彻底关闭再打开 SideStore。保持 Wi-Fi，确认 LocalDevVPN 已连接。\n\n'
    '大 IPA 导入闪退或空间不足：先看设置 → 通用 → iPhone／iPad 储存空间。'
    'SideStore 导入时需要额外空间；剩余储存空间也不能说明运行内存够用。\n'
    '在 SideStore → Settings → TECHY THINGS → Storage Explorer 查看占用，保留现有游戏和配对文件。\n'
    'Clear Data Cache… 会清除临时文件以及已卸载应用的备份。\n\n'
    '仍然闪退时，备份后可尝试用随包的 iLoader 2.4.5、同一 Apple 账户覆盖安装随包的 SideStore，'
    '保持原有应用标识，再检查配对和刷新并重试同一个游戏 IPA。'
    '旧版 iLoader 2.4.1 曾在一台 iPhone 上解决过大包闪退，效果因设备而异。'
)


def window_style(root):
    style = ttk.Style(root)
    style.theme_use('clam')
    bg, ink, teal = '#eff4f7', '#18384d', '#08746c'
    root.configure(bg=bg)
    root.option_add('*Font', ('Microsoft YaHei UI', 10))
    style.configure('.', background=bg, foreground=ink, font=('Microsoft YaHei UI', 10))
    style.configure('TButton', padding=(9, 6), background='#ffffff', bordercolor='#cbd9e2',
                    lightcolor='#ffffff', darkcolor='#ffffff', focuscolor='#88bab9')
    style.map('TButton', background=[('disabled', '#ebeff1'), ('active', '#e0efef')],
              foreground=[('disabled', '#73858c')])
    style.configure('Primary.TButton', background=teal, foreground='white',
                    font=('Microsoft YaHei UI', 10, 'bold'), padding=(12, 9),
                    bordercolor=teal, lightcolor=teal, darkcolor=teal)
    style.map('Primary.TButton', background=[('disabled', '#668b8c'), ('active', '#065b57')],
              foreground=[('disabled', '#e8eeee'), ('active', 'white')])
    style.configure('TProgressbar', background=teal, troughcolor='#d8e5eb', borderwidth=0, thickness=5)
    style.configure('TCombobox', padding=5)
    w, h = min(1010, root.winfo_screenwidth()-40), min(690, root.winfo_screenheight()-112)
    root.geometry(f'{w}x{h}+{max(0,(root.winfo_screenwidth()-w)//2)}+{max(0,(root.winfo_screenheight()-h)//2-12)}')
    root.minsize(min(w, 900), min(h, 610))


class Guide:
    def __init__(self, root):
        self.root=root
        root.title('乌鸦服 · iPhone / iPad 安装向导 '+core.VERSION+' · 卟啉君制作')
        window_style(root)
        self.events=queue.Queue();self.busy=False;self.active=None;self.stage='intro';self.renew_only=False
        self.pc_renew=False
        self.session=Session(str(core.package_root()/'game-files'))
        self.snapshot=None;self.before=set();self.last_error=None;self.last_log=0
        self.diagnostics_view=None
        self.compact=core.compact_package()
        self.book=None
        self.loader_temp_parent=None
        self.loader_temp_process=None
        self.private=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'CrowIOSInstaller'
        self.status=tk.StringVar(value='只想找账号？点「只查账号文件」即可，无需开始安装。')
        self.head=tk.StringVar();self.body=tk.StringVar()
        header=tk.Frame(root,bg='#123448',padx=22,pady=14);header.pack(fill='x')
        tk.Label(header,text='乌鸦服   /   iPhone 与 iPad',bg='#123448',fg='white',
                 font=('Microsoft YaHei UI',17,'bold')).pack(side='left')
        edition='小更新' if self.compact else '完整版'
        tk.Label(header,text=f'{edition}  {core.VERSION}    ·    iLoader {core.LOADER_VERSION}',
                 bg='#123448',fg='#bfe6e4',font=('Microsoft YaHei UI',10)).pack(side='left',padx=14)
        ttk.Button(header,text='卟啉君 · B 站与充电',command=self.creator_support).pack(side='right')
        ttk.Button(header,text='全能签与账号指南',command=lambda:self.show_book('sign')).pack(side='right',padx=10)
        outer=ttk.Frame(root,padding=(22,14,22,14));outer.pack(fill='both',expand=True)
        ttk.Label(outer,textvariable=self.head,font=('Microsoft YaHei UI',16,'bold')).pack(anchor='w',pady=(0,6))
        body=ttk.Label(outer,textvariable=self.body,wraplength=950,justify='left',font=('Microsoft YaHei UI',11))
        body.pack(anchor='w',fill='x')
        body.bind('<Configure>',lambda e:body.configure(wraplength=max(240,e.width-12)))
        self.extra=ttk.Frame(outer);self.extra.pack(fill='both',expand=True,pady=10)
        self.footer=ttk.Frame(outer);self.footer.pack(side='bottom',fill='x',before=self.extra)
        self.actions=ttk.Frame(self.footer);self.actions.pack(fill='x',pady=4)
        self.main=ttk.Button(self.actions,text='开始',command=self.start,style='Primary.TButton');self.main.pack(side='left')
        self.secondary=ttk.Frame(self.actions);self.secondary.pack(side='left',padx=8)
        status=ttk.Label(self.footer,textvariable=self.status,wraplength=910)
        status.pack(anchor='w',fill='x',pady=(6,2))
        status.bind('<Configure>',lambda e:status.configure(wraplength=max(220,e.width-10)))
        self.progress=ttk.Progressbar(self.footer,maximum=1);self.progress.pack(fill='x',pady=5)
        self.log=tk.Text(self.footer,height=3,wrap='char',state='disabled',font=('Microsoft YaHei UI',9),
                         bg='white',fg='#415e70',relief='flat',padx=10,pady=5)
        self.log.pack(fill='x')
        bottom=ttk.Frame(self.footer);bottom.pack(fill='x',pady=(8,0))
        ttk.Button(bottom,text='安装诊断',command=self.open_diagnostics).pack(side='left',padx=(0,8))
        ttk.Button(bottom,text='随包说明',command=self.help).pack(side='left')
        ttk.Button(bottom,text='账号位置与备份',command=lambda:self.show_book('account')).pack(side='left',padx=(8,0))
        ttk.Button(bottom,text='电脑账号备份',command=self.backups).pack(side='left',padx=8)
        ttk.Button(bottom,text='复制求助信息',command=self.support_report).pack(side='left')
        self.stop=ttk.Button(bottom,text='停止当前步骤',command=self.cancel);self.stop.pack(side='right')
        self.home=ttk.Button(bottom,text='返回首页',command=self.home_screen)
        root.protocol('WM_DELETE_WINDOW',self.close);root.after(100,self.drain)
        root.report_callback_exception=lambda kind,error,tb:self.error(kind.__name__,str(error) if isinstance(error,core.SetupError) else None,self.stage)
        self.intro()

    def screen(self, stage, title, text, button, command):
        self.stage=stage;self.head.set(title);self.body.set(text)
        for child in self.extra.winfo_children():child.destroy()
        for child in self.secondary.winfo_children():child.destroy()
        self.main.configure(text=button,command=command,state='normal')
        if stage=='intro':
            self.home.pack_forget()
        elif not self.home.winfo_manager():
            self.home.pack(side='right',padx=8)
        self.last_error=None

    def home_screen(self):
        if self.busy:
            self.status.set('本步仍在运行。可点「停止当前步骤」，等它结束后再返回首页。')
            return
        self.session=Session(self.session.directory)
        self.before=set()
        self.snapshot=None
        self.renew_only=False
        self.pc_renew=False
        self.intro()

    def small(self,text,command):
        n=len(self.secondary.winfo_children())
        per_row=2 if self.stage=='sign' else 3
        ttk.Button(self.secondary,text=text,command=command).grid(row=n//per_row,column=n%per_row,padx=3,pady=3,sticky='ew')

    def show_book(self,key):
        if self.book and self.book.window.winfo_exists():
            self.book.show(key)
            self.book.window.lift()
            return
        self.book=onboarding.GuideBook(self.root,key,self.backups,
            lambda:not self.busy and self.stage!='connect')

    def emit(self,text,fraction=None):self.events.put(('progress',(text,fraction)))

    def context(self):
        context=core.Context(self.session.directory,self.emit)
        key=hashlib.sha256((self.session.serial+'|'+str(Path(self.session.directory).resolve())).encode()).hexdigest()[:24]
        context.journal=self.private/'sessions'/(key+'.json')
        context.backup_directory=self.private/'private-backups'
        return context

    def run(self,title,fn,done):
        if self.busy:return
        self.busy=True;self.main.state(['disabled'])
        cancel_request=threading.Event();self.operation_cancel=cancel_request
        for child in self.secondary.winfo_children():child.state(['disabled'])
        self.status.set(title+'，请稍等…')
        def work():
            try:
                context=self.context();context.cancel=cancel_request;self.active=context
                with core.exclusive_directory(context.directory):
                    context.check()
                    result=fn(context)
                    context.check()
                self.events.put(('done',(result,done,context)))
            except Exception as exc:
                if self.stage=='resources':self.session.game_closed_confirmed=False
                text=str(exc) if isinstance(exc,core.SetupError) else None
                self.events.put(('error',(type(exc).__name__,text,self.stage)))
        threading.Thread(target=work,daemon=True).start()

    def drain(self):
        while True:
            try:kind,value=self.events.get_nowait()
            except queue.Empty:break
            if kind=='progress':
                text,fraction=value;self.status.set(text)
                if fraction is not None:self.progress['value']=max(0,min(1,fraction))
                if time.monotonic()-self.last_log>3 or fraction==1:self.append(text)
            else:
                self.active=None
                self.busy=False;self.main.state(['!disabled'])
                for child in self.secondary.winfo_children():child.state(['!disabled'])
                if kind=='done':
                    result,callback,context=value
                    if context.cancel.is_set():
                        self.error('Cancelled','已停止；不再启动下一步。当前备份和已写入的检查记录保留。',self.stage)
                        continue
                    try:callback(result)
                    except Exception as exc:self.error(type(exc).__name__,str(exc) if isinstance(exc,core.SetupError) else None,self.stage)
                else:self.error(*value)
        self.root.after(100,self.drain)

    def append(self,text):
        self.last_log=time.monotonic();self.log.configure(state='normal')
        self.log.insert('end',time.strftime('%H:%M:%S ')+text+'\n');self.log.see('end');self.log.configure(state='disabled')

    def error(self,kind,text,stage):
        category={'intro':'files','components':'drivers','connect':'device','choose':'device','sign':'sign_game',
                  'init':'device','resources':'resources','store_install':'sidestore','store_pair':'sidestore'}.get(stage,'renewal')
        row=explain_error(kind,category)
        detail=text or (row['detail']+'\n'+row['action'])
        self.last_error={'kind':kind,'stage':stage,'topic':identify_error(text or '') or topic_for_stage(stage,kind)}
        self.status.set('本步还没完成：'+detail)
        self.append('本步未完成 ['+kind+'] '+detail)
        messagebox.showerror(row['title'],detail+'\n\n可在向导底部打开「安装诊断」。解决后可重试当前步骤。',parent=self.root)

    def open_diagnostics(self):
        key=self.last_error['topic'] if self.last_error else topic_for_stage(self.stage)
        if self.diagnostics_view and self.diagnostics_view.window.winfo_exists():
            self.diagnostics_view.choose(key)
            self.diagnostics_view.window.lift()
            self.diagnostics_view.window.focus_set()
        else:
            self.diagnostics_view=DiagnosticsWindow(self.root,key)

    def intro(self):
        self.screen('intro','安装游戏，还是找回账号？',
                    ('小更新自带新版工具。安装时请选择旧完整版或其中的 game-files 文件夹。\n' if self.compact else
                     '完整版已带游戏、24 项资源和电脑工具。首次安装可选下方的 iLoader 路线。\n')+
                    '已用全能签装好游戏，直接选「只导入资源」。已有角色请先备份，别卸载旧游戏。',
                    '用 iLoader 安装',self.start)
        self.progress['value']=0
        self.status.set('可直接查看教程或只读检查账号。向导不会要求你输入证书、Apple 密码或验证码。')
        self.small('已用全能签安装，只导入资源',lambda:self.start(external=True))
        self.small('只配置续签',self.renew_options)
        self.small('选择完整版目录' if self.compact else '选择游戏目录',self.choose_directory)
        tips = (
            ('sign','全能签怎么装','手机导入安装包并签名。\n再回电脑导入游戏资源。','看安装步骤'),
            ('access','找不到游戏文件夹','先在本机搜游戏英文名。\n再检查是否开启文件访问。','看开启方法'),
            ('account','账号文件在哪里','在游戏文件夹第一层找\nsmc_login.json，先拷贝。','看位置与备份'),
        )
        row=ttk.Frame(self.extra);row.pack(fill='both',expand=True)
        row.rowconfigure(0,weight=1)
        for i,(key,title,description,link) in enumerate(tips):
            row.columnconfigure(i,weight=1,uniform='card')
            card=tk.Frame(row,bg='white',highlightthickness=1,highlightbackground='#d5e3e9',cursor='hand2')
            card.grid(row=0,column=i,sticky='nsew',padx=(0 if i==0 else 6,0 if i==2 else 6))
            accent=('#08746c','#277597','#a56b23')[i]
            tk.Frame(card,height=4,bg=accent).pack(fill='x')
            tk.Button(card,text=link+'  →',command=lambda k=key:self.show_book(k),bd=0,cursor='hand2',
                      bg='white',fg=accent,activebackground='#e5f3f3',activeforeground='#065851',
                      anchor='w',font=('Microsoft YaHei UI',11,'bold')).pack(side='bottom',anchor='w',padx=12,pady=(0,8))
            tk.Label(card,text=title,bg='white',fg='#153e53',font=('Microsoft YaHei UI',13,'bold')).pack(anchor='w',padx=14,pady=(10,0))
            label=tk.Label(card,text=description,bg='white',fg='#435e6d',justify='left',anchor='nw',wraplength=235)
            label.pack(fill='x',padx=14,pady=6)
            label.bind('<Configure>',lambda e,w=label:w.configure(wraplength=max(150,e.width-6)))
            for area in (card,*card.winfo_children()):
                if not isinstance(area,tk.Button):
                    area.bind('<Button-1>',lambda e,k=key:self.show_book(k))
        scan=ttk.Frame(self.extra);scan.pack(side='bottom',fill='x',before=row,pady=(9,0))
        ttk.Button(scan,text='只查账号文件',command=lambda:self.show_book('check')).pack(side='left')
        ttk.Label(scan,text='连接一台设备，核对版本、共享状态和登录文件是否存在。无需安装游戏包。').pack(side='left',padx=10)

    def choose_directory(self):
        if self.busy:return False
        base=Path(self.session.directory)
        value=filedialog.askdirectory(initialdir=str(base if base.is_dir() else base.parent),
            title='选择已解压的完整版目录，或其中的 game-files 文件夹',mustexist=True,parent=self.root)
        if not value:return False
        self.session.change_directory(str(core.locate_game_files(value)))
        self.status.set('游戏文件目录已选好。请选择安装方式，向导会先校验文件。')
        return True

    def renew_options(self):
        self.screen('renew_options','怎么给原游戏续签？',
                    '用 iLoader 装的游戏，优先选「电脑续签」。先备份角色，保留原游戏。\n'
                    '① 电脑续签：用原苹果账户和原应用标识覆盖安装。只核对游戏和账号，不重复导入资源。\n'
                    '② 手机续签：需要已经装好本地连接工具「猫咪」（LocalDevVPN）。\n'
                    '猫咪已从苹果商店下架。以前下载过的可以去已购项目尝试恢复。没装好就用电脑续签。\n'
                    '③ 用全能签装的游戏，请在全能签中核对证书有效期，用原签名身份和原标识续签。',
                    '电脑续签',lambda:self.start(pc_renew=True))
        self.small('手机续签（已安装猫咪）',lambda:self.start(True))
        self.small('全能签说明',lambda:self.show_book('sign'))
        self.small('查看猫咪开发者说明',lambda:webbrowser.open(VPN_PROJECT))
        self.status.set('找不到原账号、签名身份或完整标识时请先停下。不要卸载。')

    def start(self,renew_only=False,external=False,pc_renew=False):
        if sum(map(bool,(renew_only,external,pc_renew)))>1:
            raise core.SetupError('请返回首页，只选择一种安装或续签方式。')
        if getattr(self,'compact',False) and not (Path(self.session.directory)/core.GAME_IPA).is_file():
            if not self.choose_directory():return
        self.renew_only=renew_only
        self.pc_renew=pc_renew
        if external != self.session.external_signing:
            self.session.select(self.session.serial) if self.session.serial else None
            self.session.external_signing=external
        def action(c):
            core.prepare_local_files(c)
            if not external:
                for key in ['iloader_runtime','iloader','sidestore']:core.verified_tool(c,key)
            return platform_tools.inspect()
        self.run('检查游戏与电脑组件',action,self.components)

    def components(self,result):
        self.session.files_ready=True
        if not result['platform_supported']:raise core.SetupError('此包适用于 Windows 10/11 的 x64 电脑。')
        missing=[]
        if not result['apple_driver_present']:missing.append(('apple','安装 Apple 设备驱动'))
        if not self.session.external_signing and not result['webview_present']:missing.append(('webview','安装 iLoader 所需的运行组件'))
        if missing:
            key,label=missing[0]
            self.screen('components','还差一个电脑组件，可从完整版安装',
                        '点击下面的大按钮，会打开官方完整安装器。\n在弹出的安装窗口按提示安装；Windows 授权和协议请亲自确认。\n'
                        '看到“完成”后回到这里，点击“安装完成，重新检查”。如果要求重启，先重启电脑。',label,
                        lambda:self.run('校验并打开官方安装器',lambda c:platform_tools.launch_component(c,key),lambda _:self.status.set('请在弹出的官方安装器中完成安装，再回到这里重新检查。')))
            self.small('安装完成，重新检查',lambda:self.components(platform_tools.inspect()))
            self.small('运行库修复工具',lambda:self.run('打开 VC 运行组件安装器',lambda c:platform_tools.launch_component(c,'vcruntime'),lambda _:None))
        else:self.connect_screen(True)

    def connect_screen(self,auto=False):
        self.screen('connect','2 / 6  用数据线连接并解锁 iPhone 或 iPad',
                    '把设备接到电脑，解锁并停在主屏幕。出现“信任此电脑”时，在设备上点信任并输入锁屏密码。\n'
                    '点击下面的按钮，程序会自动找设备并读取需要的应用信息。\n如果有多台设备，会让你先选自己的那一台。',
                    '我已连接并解锁，检测设备',self.scan)
        self.small('启动连接服务（需管理员确认）',lambda:self.run('请求启动 Apple 连接服务',lambda c:platform_tools.request_start_apple_service(),
                   lambda _:self.status.set('请亲自完成 Windows 管理员确认；之后点击检测设备。请求已发出，不代表服务已启动。')))
        if auto:self.root.after(250,lambda:self.scan(True) if self.stage=='connect' and not self.busy else None)

    def scan(self,quiet=False):
        def done(rows):
            if not rows:
                if quiet:self.status.set('文件和组件已就绪。现在连接、解锁设备并信任此电脑，再点击检测设备。');return
                raise core.SetupError('还没检测到 iPhone 或 iPad。请检查数据线是否支持传输、设备是否解锁和信任，必要时打开随包 iTunes 完成连接提示。')
            if len(rows)==1:self.read_device(rows[0]);return
            self.screen('connect','选你自己的设备','有多台设备。选择下面的一项，再继续。','使用所选设备',lambda:self.read_device(rows[self.device_box.current()]) if self.device_box.current()>=0 else None)
            self.device_box=ttk.Combobox(self.extra,state='readonly',values=['设备 '+str(i+1)+'（编号末尾 '+s[-4:]+'）' for i,s in enumerate(rows)])
            self.device_box.pack(fill='x')
        self.run('寻找 USB 设备',lambda c:asyncio.run(device.devices()),done)

    def read_device(self,serial):
        self.session.select(serial)
        self.run('读取设备与游戏信息',lambda c:asyncio.run(device.inspect_device(serial)),self.choose)

    def choose(self,result):
        self.snapshot=result;games=game_choices(result,self.session.external_signing);self.before={r['CFBundleIdentifier'] for r in games}
        self.screen('choose','已找到：'+str(result['name'])+'（iOS/iPadOS '+str(result['os'])+'）',
                    '请确认这是你自己的设备。\n'+(('还没检测到全能签安装的游戏。请核对应用标识，或点「全能签与账号指南」查看安装步骤。'
                    if self.session.external_signing else
                    '还没检测到可续签的游戏，请核对原应用标识。' if self.renew_only or self.pc_renew else
                    '首次安装时可能没有旧游戏可以选择。已有角色却找不到时，请先返回首页检查账号。') if not games else
                    ('请选择全能签已安装的目标游戏。只核验并导入资源，不会重新签名；若有多个，请明确选择。' if self.session.external_signing else
                     '检测到已有侧载游戏，会先备份账号再覆盖；不会先卸载。若有多个，请选要保留的那个。')),
                    '使用这台设备，继续',self.confirm_device)
        self.choice_games=games
        if games:
            values=[onboarding.choice_label(r) for r in games]
            self.game_box=ttk.Combobox(self.extra,state='readonly',values=values);self.game_box.pack(fill='x',pady=10)
            self.game_hint=tk.StringVar(value='有多份游戏时，请核对版本与完整标识，不要只看名称。')
            ttk.Label(self.extra,textvariable=self.game_hint,wraplength=810).pack(anchor='w')
            def selection(_=None):
                index=self.game_box.current()
                if index<0:return
                selected=games[index]
                match='匹配随包版本' if onboarding.compatible(selected,core.load_manifest()) else '版本或构建号不匹配'
                self.game_hint.set(f'{match}   ·   {onboarding.sharing_hint(selected)}\n应用标识  '+selected['CFBundleIdentifier'])
            self.game_box.bind('<<ComboboxSelected>>',selection)
            if len(games)==1:
                self.game_box.current(0)
                selection()
        self.small('重新检测设备',self.connect_screen)
        self.small('开启文件访问',lambda:self.show_book('access'))

    def confirm_device(self):
        game=''
        if self.choice_games:
            index=self.game_box.current()
            if index<0:raise core.SetupError('请先选择要保留账号的那一个游戏。')
            game=self.choice_games[index]['CFBundleIdentifier']
            if self.session.external_signing and not messagebox.askyesno('确认资源导入目标',
                    '只向所选应用导入资源，请核对完整标识：\n\n'+game+'\n\n确认这是全能签已安装的目标游戏吗？',parent=self.root):return
        if getattr(self,'pc_renew',False) and not game:
            raise core.SetupError('电脑续签必须先选中原游戏。请核对设备和完整应用标识，保留原游戏。')
        if getattr(self,'renew_only',False) and self.snapshot.get('local_vpn_installed') is not True:
            raise core.SetupError(VPN_MISSING)
        self.session.select(self.session.serial,game)
        if self.session.external_signing:
            if not game:raise core.SetupError('尚未找到全能签安装的游戏。请保留 com.netease.g93na 原标识或其侧载后缀；改成其他标识时请按手动资源说明导入。')
            self.verify_game()
            return
        if self.renew_only:
            self.session.need_game()
            def verified(_):
                self.session.installation_verified=True
                self.renew_start()
            self.run('核对已有游戏与资源',lambda c:(asyncio.run(device.verify_install(c,self.session.serial,game)),asyncio.run(device.verify_assets_present(c,self.session.serial,game))),verified)
        else:self.open_sign_game()

    def clipboard(self,path):
        self.root.clipboard_clear();self.root.clipboard_append(str(path));self.root.update_idletasks()

    def open_loader(self,ipa=None):
        if self.loader_temp_parent is None:
            platform_tools.launch_loader(self.context())
        else:
            if self.loader_temp_process is not None and self.loader_temp_process.poll() is None:
                self.status.set('iLoader 已打开，请切回现有窗口。')
                return
            self.loader_temp_process=platform_tools.launch_loader(
                self.context(),self.loader_temp_parent,ipa_bytes=ipa.stat().st_size if ipa else None)

    def choose_loader_temp(self,ipa):
        if not messagebox.askokcancel('iLoader 提示磁盘空间不足（错误 112）',
            '解包要用 Windows 临时盘的空间。即使 IPA 放在别的盘，原来的临时盘也可能已满。\n'
            '请先退出 iLoader，包括通知区域里的窗口。接下来选一个有足够空间的本机盘目录，'
            '这款游戏建议预留约 12 GB。\n'
            '新开的 iLoader 会使用这个临时位置，可能需要重新登录；此设置只用于当前向导。'):
            return
        parent=filedialog.askdirectory(title='选择 iLoader 临时文件目录',mustexist=True)
        if not parent:return
        if self.loader_temp_process is not None and self.loader_temp_process.poll() is None:
            raise core.SetupError('iLoader 仍在运行，请先完全退出，再重新选择临时目录。')
        self.loader_temp_process=platform_tools.launch_loader(self.context(),parent,ipa_bytes=ipa.stat().st_size)
        self.loader_temp_parent=parent
        self.clipboard(ipa)
        self.status.set('已用所选临时盘打开 iLoader，并重新复制了 IPA 路径。请导入同一个 IPA 重试。')

    def open_sign_game(self):
        renewing=getattr(self,'pc_renew',False)
        if renewing:self.session.need_game()
        def action(c):
            ipa=c.verify(c.manifest['compatible'])
            if self.session.game:
                saved=asyncio.run(device.backup_before_install(c,self.session.serial,self.session.game))
                if renewing and (not isinstance(saved,dict) or saved.get('present') is not True):
                    raise core.SetupError('未找到原账号文件，已停止电脑续签。请先检查账号和备份，保留原游戏。')
            core.verified_tool(c,'iloader_runtime')
            return ipa
        def ready(ipa):
            existing=bool(self.session.game)
            self.screen('sign','电脑续签  /  用 iLoader 2.4.5 覆盖安装' if renewing else '3 / 6  在 iLoader 2.4.5 中安装游戏',
                        ('① 在 iLoader 登录原苹果账户，完成验证。选择同一台设备。\n' if existing else
                         '① 在 iLoader 亲自登录自己的苹果账户，完成验证。选择同一台设备。\n')+
                        '② 点「导入安装包（Import IPA）」，在文件名框按 Ctrl+V 粘贴路径，再点打开。\n'
                        +('③ 保持原来的完整应用标识（包括后缀），不要先卸载。原标识为\n'+self.session.game+'\n' if existing else
                          '③ 保持默认应用标识，不要开启多开。\n')+
                        '等 iLoader 明确显示安装成功，再回到本窗口点下方按钮，检查设备上的游戏。',
                        'iLoader 已显示安装成功，检查并继续',self.verify_game)
            self.small('重新复制游戏路径',lambda:self.clipboard(ipa))
            self.small('重新打开 iLoader',lambda:self.open_loader(ipa))
            self.small('空间不足 / 错误 112',lambda:self.choose_loader_temp(ipa))
            self.small('已用全能签安装，改走资源导入',self.external_resources)
            self.clipboard(ipa);self.open_loader(ipa)
        self.run('核对游戏并备份已有账号',action,ready)

    def external_resources(self):
        if self.busy:return
        self.pc_renew=self.renew_only=False
        self.session.select(self.session.serial)
        self.session.external_signing=True
        self.run('读取全能签安装的游戏',lambda c:asyncio.run(device.inspect_device(self.session.serial)),self.choose)

    def verify_game(self):
        def action(c):
            snapshot=asyncio.run(device.inspect_device(self.session.serial))
            bundle=choose_installed_game(snapshot,self.before,self.session.game,c.manifest,self.session.external_signing)
            if getattr(self,'pc_renew',False):
                asyncio.run(device.verify_install(c,self.session.serial,bundle,require_backup=True))
            else:
                asyncio.run(device.verify_install(c,self.session.serial,bundle))
            if self.session.external_signing:asyncio.run(device.backup_before_install(c,self.session.serial,bundle))
            return bundle
        def done(bundle):
            self.session.select(self.session.serial,bundle);self.session.installation_verified=True
            if getattr(self,'pc_renew',False):
                self.screen('pc_verified','已核对原应用和账号文件',
                            '请在 iLoader 里确认这次覆盖安装显示成功。向导不能检查新的签名到期日。\n'
                            '打开游戏，检查角色昵称、编号和模型。游戏正常就不用再导资源。\n'
                            '角色不同请停下，保留原件和电脑备份。免费签名通常为 7 天，请在到期前续签。',
                            '回到首页',self.home_screen)
                self.small('仅资源缺失时，查看导入步骤',self.init_screen)
                self.status.set('未重新导入资源。请在设备上确认角色和签名有效期。')
                return
            self.init_screen()
        self.run('自动验证刚安装的游戏',action,done)

    def init_screen(self):
        self.screen('init','4 / 6  现在在设备上打开游戏一次，再划掉它',
                    '如提示开发者模式：设置 → 隐私与安全性 → 开发者模式，按提示重启并开启。\n'
                    '如提示未受信任：设置 → 通用 → VPN 与设备管理 → 你的开发者账户 → 信任。\n'
                    '能打开游戏后，看到初始画面即可，先不要创建角色。\n'
                    '游戏内扩展包下载失败时，继续用本包离线资源导入，不必等待旧下载服务。\n'
                    '进入多任务卡片界面，把游戏卡片向上划走。只回主屏幕不算彻底关闭。',
                    '我已打开一次并划掉游戏，自动导入资源',self.resources)

    def resources(self):
        self.session.game_closed_confirmed=True;self.session.need_resource_write()
        self.screen('resources','5 / 6  正在准备导入资源',
                    '请让设备保持解锁，数据线别拔，游戏先别打开。\n'
                    '程序会备份账号、导入 24 项资源，再逐项读回检查；旧资源会保留。\n'
                    '需要一点时间，等最后的完成提示，不要只看某次进度到了 100%。',
                    '我已再次退出游戏，重试导入资源',self.resources)
        self.small('恢复中断前的资源目录',self.recover_resources)
        def done(_):
            self.session.resources_completed=True
            self.screen('game_ready','6 / 6  资源已导入，现在到设备上进游戏',
                        '现在可以打开游戏。在线选择 Crow / Crows，等待资源检查后进入大厅。\n'
                        '打开机甲或驾驶员页面，确认可以显示 3D 模型。\n'+
                        ('全能签证书的有效期和续签请在原签名工具中确认。' if self.session.external_signing else
                         '免费签名通常为 7 天。请在到期前用电脑续签，或查看手机续签条件。'),
                        '已进大厅且 3D 正常，完成',
                        self.external_finish if self.session.external_signing else self.manual_finish)
        self.run('自动导入并读回校验资源',lambda c:asyncio.run(device.install_resources(c,self.session.serial,self.session.game)),done)

    def external_finish(self):
        if not self.session.resources_completed:raise core.SetupError('请先完成资源读回校验。')
        self.screen('external_finish','全能签安装路径：资源导入已完成',
                    '已完成 24 项资源读回校验。签名有效期、证书撤销及续签由原签名工具处理。\n'
                    '请保留当前游戏、原应用标识和账号备份；此路径不配置 SideStore 七天续签。',
                    '回到首页',self.home_screen)

    def recover_resources(self):
        if self.busy:return
        self.session.need_game()
        if not self.session.installation_verified:raise core.SetupError('请先验证原设备和原游戏，再恢复中断的资源。')
        if not messagebox.askyesno('先彻底关闭游戏','请先在设备的多任务界面划掉游戏。\n此操作只会在当前 extend 缺失且本机记录匹配时恢复旧资源，保留新暂存目录。\n\n确认游戏已关闭，要检查并恢复吗？'):return
        self.run('检查并恢复中断前的资源目录',lambda c:asyncio.run(device.recover_activation(c,self.session.serial,self.session.game)),lambda _:self.init_screen())

    def manual_finish(self):
        self.screen('manual_finish','本次游戏安装已完成',
                    '免费签名通常为 7 天。到期前点首页「只配置续签」→「电脑续签」。\n'
                    '仍用同一苹果账户和原应用标识覆盖安装，不要先卸载游戏。\n'
                    '只有已装本地连接工具「猫咪」（LocalDevVPN）的玩家才能继续本向导的手机续签。',
                    '回到首页',self.home_screen)
        self.small('配置手机续签（已安装猫咪）',self.renew_start)

    def renew_start(self):
        self.session.need_game()
        if not self.session.installation_verified:
            raise core.SetupError('请先验证设备上的游戏，再准备续签。')
        def action(c):
            asyncio.run(device.backup_before_install(c,self.session.serial,self.session.game))
            return asyncio.run(device.inspect_device(self.session.serial))
        self.run('备份当前游戏账号并检查续签工具',action,self.store_status)

    def store_status(self,snapshot,expected_store=''):
        if snapshot.get('local_vpn_installed') is not True:raise core.SetupError(VPN_MISSING)
        stores=[r for r in snapshot['apps'] if r['CFBundleIdentifier'].startswith(core.STORE_PREFIX+'.')]
        if len(stores)>1:raise core.SetupError('发现多个 SideStore，请先确认要使用的那个，不自动覆盖或猜选。')
        if expected_store and (not stores or stores[0]['CFBundleIdentifier'] != expected_store):
            raise core.SetupError('没有找到原应用标识的 SideStore。请确认使用了原 Apple 账户和应用标识；先保留游戏和配对文件。')
        self.session.reset_renewal()
        if stores:
            self.session.store=stores[0]['CFBundleIdentifier'];self.pair_screen();return
        self.session.store=''
        self.store_install_screen()

    def store_install_screen(self,repair=False):
        path=core.verified_tool(self.context(),'sidestore')
        expected_store=self.session.store if repair else ''
        self.screen('store_install','续签 1 / 6  '+('覆盖修复 SideStore' if repair else '安装随包的 SideStore'),
                    ('用随包的 iLoader 2.4.5 和同一 Apple 账户，保持原有应用标识覆盖 SideStore。\n'
                     '保留当前游戏及配对文件。等 iLoader 明确显示安装成功，再检查配对并重新测试刷新。\n' if repair else
                     '安装文件已经带在包里，不用从 GitHub 下载。\n'
                     '点下面按钮打开 iLoader，再用同一个 Apple 账户导入本地 IPA。\n')+
                    '路径会自动复制：点 Import IPA，在文件名框 Ctrl+V，按提示安装。',
                    '打开 iLoader，复制 SideStore 安装路径',lambda:self.launch_store(path))
        self.small('已经安装成功，自动检查',lambda:self.check_store(expected_store))
        self.small('空间不足 / 错误 112',lambda:self.choose_loader_temp(path))

    def launch_store(self,path):
        self.clipboard(path);self.open_loader(path)
        self.status.set('请在 iLoader 导入已复制的 SideStore IPA；安装成功后点右侧“已经安装成功，自动检查”。')

    def check_store(self,expected_store=''):
        self.run('检查 SideStore',lambda c:asyncio.run(device.inspect_device(self.session.serial)),
                 lambda snapshot:self.store_status(snapshot,expected_store))

    def pair_screen(self):
        self.screen('store_pair','续签 2 / 6  自动准备远程配对文件',
                    '先点击大按钮，程序会从已连接设备的 SideStore 容器读取现有文件，检查格式并核对回读结果。\n'
                    '如果还没有：先在 iLoader 选中与向导相同的 iPhone 或 iPad。再点“管理配对文件 / Manage Pairing File”，\n'
                    '找到 SideStore，点它旁边的“放置 / Place”，然后回来再点大按钮。\n'
                    '配对是否对应该设备，要等后面 SideStore 实际刷新成功才能确认。只使用自己的配对文件，原密钥留在设备上。',
                    '检查并自动准备配对文件',self.pair)
        self.small('打开 iLoader 放置配对文件',self.open_loader)

    def pair(self):
        self.run('准备并读回核对远程配对文件',lambda c:asyncio.run(device.prepare_pairing(c,self.session.serial,self.session.store)),lambda _:self.vpn_screen())

    def vpn_screen(self):
        self.screen('vpn','续签 3 / 6  连接已装好的「猫咪」（LocalDevVPN）',
                    '连接无线网络（Wi-Fi），打开已安装的本地连接工具「猫咪」。\n'
                    '点「连接（Connect）」。按系统提示亲自允许添加虚拟专用网络（VPN）。\n'
                    '向导只能检测是否安装。请自己核对连接状态。\n'
                    '猫咪已从苹果商店下架。无法使用时，点「返回首页」→「只配置续签」→「电脑续签」。',
                    '我已点连接，检查并继续',self.check_vpn)
        self.small('查看猫咪开发者说明',lambda:webbrowser.open(VPN_PROJECT))

    def check_vpn(self):
        def done(snapshot):
            if snapshot.get('local_vpn_installed') is not True:raise core.SetupError(VPN_MISSING)
            self.store_login()
        self.run('检查设备是否安装了 LocalDevVPN',lambda c:asyncio.run(device.inspect_device(self.session.serial)),done)

    def store_login(self):
        self.screen('store_login','续签 4 / 6  在设备上让 SideStore 自己刷新成功一次',
                    '① 打开 SideStore，按提示信任开发者。\n'
                    '② Settings → Pairing File Management，长按 Remote Pairing File → Import / Replace，\n'
                    '选“我的 iPhone／我的 iPad → SideStore → RemotePairing-Only.mobiledevicepairing”，设为 Preferred，彻底关闭后重开。\n'
                    '③ 保持 Wi-Fi 和 LocalDevVPN，用签名游戏的同一个 Apple 账户登录 SideStore。\n'
                    '④ My Apps → 点 SideStore 右侧的天数。等它完成刷新并重新打开，确认没有错误。',
                    'SideStore 已刷新成功，自动复制游戏 IPA',self.copy_store_ipa)
        self.small('登录或配对出错怎么办',lambda:messagebox.showinfo('先保留错误，不要卸载游戏',
            '登录 -80045：本次旧流程曾通过关闭 On-Device Anisette、选择 SideStore (New)、关闭 Auto Rotation，\n'
            'Reset adi.pb 时取消 Keep Headers，彻底关闭后重开解决。新版本可能不同，请保留错误再确认。\n\n'
            'Pairing Required：确认导入了本机纯 RP 文件、选为 Preferred，并保持 LocalDevVPN 连接。\n'
            '看到原来的 7 DAYS 不等于已经刷新成功。'))
        self.small('闪退 / 空间不足',self.store_install_help)
        self.small('覆盖修复 SideStore',lambda:self.store_install_screen(repair=True))

    def store_install_help(self):
        messagebox.showinfo('SideStore 安装或刷新排查',STORE_INSTALL_HELP)

    def copy_store_ipa(self):
        self.session.reset_renewal()
        self.session.store_self_refresh_confirmed=True;self.session.need_store_write()
        def done(_):
            self.session.store_ipa_completed=True
            self.screen('store_import','续签 5 / 6  在 SideStore 接管游戏',
                        '游戏 IPA 已通过 USB 复制并读回校验，不用重新下载。\n'
                        '在 SideStore → My Apps → 左上角“＋” → 浏览 → 我的 iPhone／我的 iPad → SideStore，\n'
                        '选择 SMC-Crow-Offline-SideStore.ipa，保持原应用标识和同一 Apple 账户，覆盖安装。\n'
                        '不要先卸载游戏。等 SideStore 的 My Apps 出现游戏，并确认没有安装错误。',
                        'SideStore 已装入游戏，自动核对账号和资源',self.verify_migration)
            self.small('闪退 / 空间不足',self.store_install_help)
            self.small('覆盖修复 SideStore',lambda:self.store_install_screen(repair=True))
        self.run('复制游戏到 SideStore 并完整读回校验',lambda c:asyncio.run(device.stage_sidestore_ipa(c,self.session.serial,self.session.store)),done)

    def verify_migration(self):
        self.session.need_takeover_verification()
        def action(c):
            asyncio.run(device.verify_install(c,self.session.serial,self.session.game))
            return asyncio.run(device.verify_assets_present(c,self.session.serial,self.session.game))
        def done(_):
            self.session.takeover_verified=True
            self.unplug_screen()
        self.run('核对原应用标识、账号摘要及 24 项资源大小',action,done)

    def unplug_screen(self):
        self.screen('unplug','续签 6 / 6  拔线后真正测试一次',
                    '现在拔掉连接电脑的数据线，保持 Wi-Fi 和 LocalDevVPN。\n'
                    '在 SideStore → My Apps 点游戏右侧的天数，等刷新结束，确认没有错误，再打开游戏看看。\n'
                    '请在游戏刷新成功并能打开后，再点下面的按钮。\n'
                    '程序会检查 USB 是否仍连着；刷新及启动结果需要你亲自确认。',
                    '我已拔线且游戏刷新成功，继续',self.check_unplugged)
        self.small('闪退 / 配对异常',self.store_install_help)

    def check_unplugged(self):
        self.session.need_unplugged_check()
        def done(serials):
            if self.session.serial in serials:raise core.SetupError('仍检测到这台设备的 USB 连接。请先拔线，再在 SideStore 测试游戏刷新。')
            self.session.unplug_refresh_confirmed=True
            self.finish()
        self.run('确认数据线已拔掉',lambda c:asyncio.run(device.devices()),done)

    def finish(self):
        self.session.need_unplugged_check()
        if not self.session.unplug_refresh_confirmed:
            raise core.SetupError('请先确认拔线后游戏成功刷新并可以打开。')
        self.screen('finish','当前设置已完成',
                    '游戏和 SideStore 已按本流程检查，拔线刷新及启动结果已由你确认。\n\n'
                    +MANUAL_RENEWAL+'\n\n'
                    '账号备份只在本机；给别人分享原始 ZIP，不要分享私人备份或配对文件。',
                    '打开随包教程',self.help)
        self.status.set('可以关闭本窗口。没有创建 Windows/Codex 后台任务。')
        self.creator_support()

    def creator_support(self):
        if messagebox.askyesno('卟啉君制作 · 支持作者',CREATOR_SUPPORT,
                               default=messagebox.NO,parent=self.root):
            webbrowser.open(CREATOR_PAGE)

    def help(self):
        path=core.package_root()/'docs/从这里开始.txt'
        if path.is_file():os.startfile(path)
        else:messagebox.showinfo('按当前步骤操作','先完成屏幕上的当前一步；遇到错误保留完整提示。')

    def backups(self):
        path=self.private/'private-backups'
        if path.exists():os.startfile(path)
        else:messagebox.showinfo('还没有账号备份','首次安装前可能还没有游戏账号。生成的备份只会留在本机，不放进分享包。')

    def support_report(self):
        value={'版本':core.VERSION,'当前步骤':self.stage,'错误代号':self.last_error['kind'] if self.last_error else '无',
               '文件已校验':self.session.files_ready,'已选择设备':bool(self.session.serial),
               '游戏安装已验证':self.session.installation_verified,'资源已导入':self.session.resources_completed,
               '已确认SideStore自身刷新':self.session.store_self_refresh_confirmed,'游戏已复制到SideStore':self.session.store_ipa_completed,
               'SideStore接管已核对':self.session.takeover_verified,'已确认拔线后刷新':self.session.unplug_refresh_confirmed}
        self.clipboard(json.dumps(value,ensure_ascii=False,indent=2))
        self.status.set('求助信息已复制，你可以自行粘贴给协助者；未包含账户、设备编号、密钥或备份内容。')

    def cancel(self):
        if self.busy:
            pending=getattr(self,'operation_cancel',None)
            if pending is not None:pending.set()
            if self.active:self.active.cancel.set()
            self.status.set('正在停止，保留旧游戏、资源和备份；当前短事务结束后返回。')

    def close(self):
        if self.busy:self.cancel();messagebox.showinfo('正在停止','请等当前步骤停止后再关闭。官方组件安装器若还在运行，请在它自己的窗口处理。')
        else:self.root.destroy()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--self-test',action='store_true')
    parser.add_argument('--audit-files',type=Path)
    parser.add_argument('--inspect-components',action='store_true')
    parser.add_argument('--inspect-tools',type=Path)
    parser.add_argument('--check-ui',action='store_true')
    parser.add_argument('--result-file',type=Path)
    args=parser.parse_args()
    if args.self_test or args.audit_files or args.inspect_components or args.inspect_tools or args.check_ui:
        if args.self_test:
            import guide_tests
            result=guide_tests.run()
        elif args.check_ui:
            from update_tests import check_layout
            result=check_layout()
        elif args.inspect_tools:
            from unittest.mock import patch
            with patch('socket.socket',side_effect=AssertionError('network forbidden')),patch('subprocess.Popen',side_effect=AssertionError('process forbidden')):
                folder=core.locate_game_files(args.inspect_tools)
                context=core.Context(folder)
                tools={key:core.verified_tool(context,key).name for key in ('iloader_runtime','iloader','sidestore')}
                components=[platform_tools.verify_component(context,key).name for key in ('apple','webview','vcruntime')]
                help_text=(core.package_root()/'docs'/'全能签与账号指南.txt').read_text(encoding='utf-8-sig')
                if help_text!=onboarding.manual_text():raise RuntimeError('GUIDE_MISMATCH')
                result={'loader_version':core.LOADER_VERSION,'compact':core.compact_package(),'tools':tools,
                        'components':components,'offline_help_matches_ui':True,'device_operations':0}
        elif args.audit_files:
            from unittest.mock import patch
            context=core.Context(core.locate_game_files(args.audit_files))
            context.journal=Path(os.environ.get('TEMP',str(Path.home())))/('crow-audit-'+str(time.time_ns())+'.json')
            with patch('socket.socket',side_effect=AssertionError('network forbidden')),patch('subprocess.Popen',side_effect=AssertionError('process forbidden')):
                core.prepare_local_files(context)
            result={'local_files':'passed','network_and_process_guard':True,'device_operations':0}
        else:result=platform_tools.inspect()
        result['version']=core.VERSION
        if args.result_file:
            with args.result_file.open('x',encoding='utf-8') as out:json.dump(result,out,ensure_ascii=False,indent=2)
        return
    root=tk.Tk();Guide(root);root.mainloop()


if __name__=='__main__':main()
