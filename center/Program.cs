using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyVersion(HubCore.HubVersion + ".0")]
[assembly: System.Reflection.AssemblyFileVersion(HubCore.HubVersion + ".0")]

internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        if (args.Length == 1 && args[0] == "--self-test") return HubTests.Run();
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new HubForm());
        return 0;
    }
}

internal sealed class HubForm : Form
{
    private static readonly Color Background = Color.FromArgb(21, 25, 30);
    private static readonly Color Surface = Color.FromArgb(31, 38, 45);
    private static readonly Color Ink = Color.FromArgb(235, 240, 246);
    private static readonly Color Muted = Color.FromArgb(175, 190, 204);
    private static readonly Color Accent = Color.FromArgb(122, 226, 196);
    private static readonly string[] Downloads = {
        "https://pan.baidu.com/s/1sh4Tq9b271rtGCPte32znQ?pwd=avnn",
        "https://pan.baidu.com/s/1GfpY2SrYjU-dWG6bL1KGuw?pwd=t6aj",
        "https://pan.baidu.com/s/1cUywM-gSpfs7OSqDwzhXqA?pwd=fh8t"
    };
    private static readonly string[] DeviceTitles = { "PC · Windows", "安卓手机 / MuMu", "iPhone / iPad" };
    private static readonly string[] InstallDetails = {
        "Steam 已入库并安装后，运行一键安装器完成检查或修复。\r\n7z 解压密码 卟啉君。解压后可把 EXE 再导入本中心。\r\nSteam 未入库可看 Nightfall。它仍从作者的 GitHub 源下载，完整匹配未验证。",
        "同一份 v4.0 APK 适用于安卓手机和 MuMu。手机打开 APK 安装，MuMu 用侧边栏「安装 APK」。\r\n进 Setup → Tools → Advanced tools → Import downloaded game files。从设备名称打开内部存储里的 Download 目录选择资源 ZIP。",
        "首次安装选 " + HubCore.IOSVersion + " 完整包。已解压 0.4.0 至 0.4.3 完整包，可用小更新。\r\n导入 ZIP 后，点对应版本的「解压并打开」。每次都会新建文件夹。\r\n新版小更新点「选择游戏目录」，选旧版根目录或游戏文件夹（game-files）。保留旧目录。",
    };
    private static readonly string[] AccountDetails = {
        "Steam 路线从游戏正常登录。Nightfall 玩家可在启动器 Accounts 导出或导入账号 ZIP。",
        "在手机或 MuMu 打开 CROWS Setup。点「备份账号」并从文件选择器的设备名称进入内部存储，把 JSON 存在 Documents。恢复时点「导入账号备份」并选中同一份 JSON。",
        "先彻底退出游戏，用数据线连接并解锁原设备。在苹果向导首页点「备份 / 切换账号」，选原游戏，先导出当前账号。导入前核对应用标识。若切换中断，保持游戏关闭，连回原设备并点「核对上次切换」。",
    };
    private static readonly string[] NewDetails = {
        "从 Steam 按游戏正常流程登录。Nightfall 玩家在启动器 Accounts 选择 New Account，确认已保留旧账号 ZIP 后，再进入游戏完成创建。",
        "在 CROWS Setup 先保存旧号，再选「创建新账号」。进入游戏后确认显示的是新角色。返回旧号时，在 Setup 选择「导入账号备份」，导入之前保存的原账号 JSON。",
        "保留刚保存的旧号，进入游戏客户端使用其提供的新建流程。先确认当前客户端已提供明确的新建或切换入口。",
    };

    private readonly string data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Porphyrin", "CrowsInstallCenter");
    private readonly Dictionary<Package, string> imports = new Dictionary<Package, string>();
    private readonly Panel body = new Panel();
    private readonly Label status = new Label();
    private readonly Button updateButton;
    private readonly Func<string[]> chooseFiles;
    private readonly Func<string, string> chooseDestination;
    private readonly Action<string> showMessage;
    private int route;
    private int page;
    private bool busy;

    internal HubForm(Func<string[]> files = null, Func<string, string> destination = null, Action<string> message = null)
    {
        chooseFiles = files ?? PickFiles;
        chooseDestination = destination ?? PickDestination;
        showMessage = message ?? (text => MessageBox.Show(this, text, "乌鸦服安装中心", MessageBoxButtons.OK, MessageBoxIcon.Information));
        Text = "卟啉君 · 乌鸦服安装中心";
        StartPosition = FormStartPosition.CenterScreen;
        ClientSize = new Size(900, 600);
        MinimumSize = new Size(790, 590);
        Font = new Font("Microsoft YaHei UI", 10F);
        BackColor = Background;
        ForeColor = Ink;
        AutoScaleMode = AutoScaleMode.Dpi;

        var frame = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 2, Margin = Padding.Empty };
        frame.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 202));
        frame.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        frame.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        frame.RowStyles.Add(new RowStyle(SizeType.Absolute, 42));
        Controls.Add(frame);

        var nav = new FlowLayoutPanel { Dock = DockStyle.Fill, FlowDirection = FlowDirection.TopDown,
            WrapContents = false, Padding = new Padding(14, 24, 10, 12), BackColor = Surface, Margin = Padding.Empty };
        frame.Controls.Add(nav, 0, 0);
        nav.Controls.Add(new Label { Text = "乌鸦服安装中心", ForeColor = Ink, Font = new Font(Font.FontFamily, 14F, FontStyle.Bold), Width = 171, Height = 40, TextAlign = ContentAlignment.MiddleLeft });
        nav.Controls.Add(new Label { Text = "卟啉君制作  /  " + HubCore.HubVersion, ForeColor = Muted, Width = 171, Height = 36 });
        for (int i = 0; i < DeviceTitles.Length; i++)
        {
            int selected = i;
            nav.Controls.Add(MakeButton(DeviceTitles[i], () => { route = selected; ShowPage(0); }, 168));
        }
        nav.Controls.Add(MakeButton("账号管理", () => ShowPage(1), 168));
        updateButton = MakeButton("版本与更新", () => ShowPage(2), 168);
        nav.Controls.Add(updateButton);
        nav.Controls.Add(MakeButton("卟啉君的 B 站主页", () => HubCore.OpenUri(HubCore.Creator), 168));

        body.Dock = DockStyle.Fill;
        body.Margin = Padding.Empty;
        frame.Controls.Add(body, 1, 0);
        status.Dock = DockStyle.Fill;
        status.TextAlign = ContentAlignment.MiddleLeft;
        status.Padding = new Padding(18, 0, 8, 0);
        status.ForeColor = Muted;
        status.AutoEllipsis = true;
        status.Text = "选择设备开始安装";
        frame.Controls.Add(status, 0, 1);
        frame.SetColumnSpan(status, 2);
        RefreshBadge();
        ShowPage(0);
        FormClosing += delegate(object sender, FormClosingEventArgs e) {
            if (busy && e.CloseReason == CloseReason.UserClosing)
            {
                e.Cancel = true;
                Error("文件仍在处理，请等完成后再关闭安装中心。");
            }
        };
    }

    private Button MakeButton(string text, Action action, int width = 168, bool primary = false)
    {
        var button = new Button { Text = text, Width = width, Height = 38, FlatStyle = FlatStyle.Flat,
            BackColor = primary ? Accent : Surface, ForeColor = primary ? Background : Ink, Margin = new Padding(0, 0, 8, 8), UseVisualStyleBackColor = false };
        button.FlatAppearance.BorderSize = 0;
        button.Click += delegate { if (!busy) Do(action); };
        return button;
    }

    private void Do(Action action)
    {
        try { action(); }
        catch (Exception error) { Error(error.Message); }
    }

    private void Error(string message)
    {
        showMessage(message);
    }

    private string VersionsPath { get { return Path.Combine(data, "versions.json"); } }
    private string BackupRoot { get { return Path.Combine(data, "Accounts"); } }

    private void RefreshBadge()
    {
        updateButton.Text = "版本与更新";
        try
        {
            var current = HubCore.Baseline();
            if (HubCore.ReadVersions(VersionsPath).Any(row => row.Value > current[row.Key]))
                updateButton.Text = "版本与更新 · 有新版";
        }
        catch (Exception error) { status.Text = "版本清单读取失败。"; Debug.WriteLine(error.GetType().Name); }
    }

    private void ShowPage(int view)
    {
        page = view;
        foreach (Control old in body.Controls.Cast<Control>().ToArray()) old.Dispose();
        var layout = new TableLayoutPanel { Dock = DockStyle.Fill, AutoScroll = true, ColumnCount = 1,
            Padding = new Padding(26, 22, 22, 10), Margin = Padding.Empty };
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        body.Controls.Add(layout);
        switch (view)
        {
            case 1: ShowAccounts(layout); break;
            case 2: ShowUpdates(layout); break;
            default: ShowInstall(layout); break;
        }
        layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        layout.Controls.Add(new Panel { Height = 1, Margin = Padding.Empty });
    }

    private void AddText(TableLayoutPanel panel, string text, int height, bool heading = false)
    {
        panel.RowStyles.Add(new RowStyle(SizeType.Absolute, height));
        panel.Controls.Add(new Label { Dock = DockStyle.Fill, Text = text, ForeColor = heading ? Ink : Muted,
            Font = heading ? new Font(Font.FontFamily, 22F, FontStyle.Bold) : Font, UseMnemonic = false, Margin = Padding.Empty });
    }

    private void AddActions(TableLayoutPanel panel, params Button[] buttons)
    {
        panel.RowStyles.Add(new RowStyle(SizeType.Absolute, 48));
        var row = new FlowLayoutPanel { Dock = DockStyle.Fill, Margin = Padding.Empty, WrapContents = false };
        row.Controls.AddRange(buttons);
        panel.Controls.Add(row);
    }

    private void ShowInstall(TableLayoutPanel panel)
    {
        AddText(panel, DeviceTitles[route], 58, true);
        if (route == 2)
        {
            ShowIOS(panel);
            return;
        }
        AddText(panel, InstallDetails[route], 132);
        AddActions(panel, MakeButton("打开百度网盘", () => HubCore.OpenUri(Downloads[route]), 191, true),
            MakeButton("导入本地包", ImportFiles, 171));
        if (route == 0)
            AddActions(panel, MakeButton("运行 Steam 安装器", () => LaunchInstaller(0), 192),
                MakeButton("Nightfall 发布页", () => HubCore.OpenUri(HubCore.NightfallGuide), 165));
        if (route == 0 && imports.ContainsKey(HubCore.Packages[2]))
            AddActions(panel, MakeButton("运行已校验的 Nightfall", () => LaunchInstaller(2), 240));
        if (route == 1)
            AddActions(panel, MakeButton("打开已验证 APK 的位置", ShowAndroidApk, 220),
                MakeButton("作者的资源包页", () => HubCore.OpenUri(HubCore.ResourceGuide), 165));

        var files = imports.Where(row => row.Key.Route == HubCore.Routes[route]).Select(row => "已校验  " + row.Key.Name).ToArray();
        AddText(panel, files.Length == 0 ? "导入后在这里显示版本和校验结果。" : String.Join("\r\n", files), 110);
        AddActions(panel, MakeButton("这条路线的账号管理", () => ShowPage(1), 220));
    }

    private void ShowIOS(TableLayoutPanel panel)
    {
        AddText(panel, InstallDetails[2], 117);
        AddActions(panel, MakeButton("打开下载汇总", () => HubCore.OpenUri(HubCore.IOSDownload), 190),
            MakeButton("导入本地包", ImportFiles, 166, true));
        var selected = HubCore.Packages.Where(p => p.Route == "iOS" && imports.ContainsKey(p)).ToList();
        AddText(panel, selected.Count == 0 ? "可同时导入多个版本。校验通过后，这里会显示对应的操作。" :
            "以下文件已通过 SHA-256 校验。选择要打开的版本。", 40);
        foreach (Package package in selected)
        {
            if (package.ArchiveRoot != null)
                AddActions(panel, MakeButton("解压并打开  " + package.Name, () => ExtractIOS(package), 345, true));
            else
            {
                AddText(panel, "0.4.1 单文件更新需要 0.4.0 的配套文件。将 EXE 副本放在旧版的运行库（_internal）和游戏文件夹旁，使用新文件名，保留原程序。", 65);
                AddActions(panel, MakeButton("查看 0.4.1 单文件更新的位置", () => Reveal(Imported(package)), 285));
            }
        }
        AddActions(panel, MakeButton("USB 续签步骤", ShowUSBRenewal, 151),
            MakeButton("账号管理", () => ShowPage(1), 140));
        AddActions(panel, MakeButton("旧版网盘", () => HubCore.OpenUri(Downloads[2]), 151),
            MakeButton("0.4.1 诊断版 EXE", () => HubCore.OpenUri("https://pan.baidu.com/s/1rlLcySsf-9OX5jdR3968Rw?pwd=e3f4"), 180));
    }

    private string[] PickFiles()
    {
        using (var dialog = new OpenFileDialog { Multiselect = true, Filter = "安装包和分卷 (*.apk;*.exe;*.zip;*.7z;*.1)|*.apk;*.exe;*.zip;*.7z;*.1|所有文件 (*.*)|*.*" })
            return dialog.ShowDialog(this) == DialogResult.OK ? dialog.FileNames : null;
    }

    private async void ImportFiles()
    {
        var files = chooseFiles();
        if (files == null || files.Length == 0) return;
        busy = true;
        var rejected = new List<string>();
        try
        {
            int index = 0;
            foreach (string file in files)
            {
                string prefix = "正在校验文件 " + (++index) + "/" + files.Length + "  ";
                IProgress<int> progress = new Progress<int>(percent => status.Text = prefix + percent + "%");
                try
                {
                    Package package = await Task.Run(() => HubCore.Identify(file, progress.Report));
                    if (package == null) rejected.Add(Path.GetFileName(file));
                    else imports[package] = file;
                }
                catch (InvalidDataException) { rejected.Add(Path.GetFileName(file)); }
                catch (IOException) { rejected.Add(Path.GetFileName(file)); }
                catch (UnauthorizedAccessException) { rejected.Add(Path.GetFileName(file)); }
            }
            status.Text = rejected.Count == 0 ? "导入完成 · SHA-256 校验一致" : "部分文件无法识别或读取，已保留通过校验的文件。";
            ShowPage(page);
            if (rejected.Count > 0) Error("无法导入以下文件。请核对下载版本后重试。\r\n\r\n" + String.Join("\r\n", rejected.Take(10)));
        }
        catch (Exception error) { Error(error.Message); }
        finally { busy = false; }
    }

    private string Imported(int index)
    {
        return Imported(HubCore.Packages[index]);
    }

    private string Imported(Package package)
    {
        string path;
        if (!imports.TryGetValue(package, out path) || !File.Exists(path))
            throw new InvalidOperationException("请先导入这一版的本地文件。");
        return path;
    }

    private void LaunchInstaller(int index)
    {
        string path = Imported(index);
        if (HubCore.Identify(path, _ => { }) != HubCore.Packages[index] || !String.Equals(Path.GetExtension(path), ".exe", StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("安装器无法通过启动检查。请重新导入已解压的 EXE。");
        Process.Start(new ProcessStartInfo { FileName = path, WorkingDirectory = Path.GetDirectoryName(path), UseShellExecute = false });
    }

    private void ShowAndroidApk() { Reveal(Imported(3)); }

    private void ShowUSBRenewal()
    {
        Error("签名到期前用数据线连接原设备。打开苹果向导，点「只配置续签」，再点「电脑续签」。选原游戏，先备份账号。\r\n\r\n在 iLoader 用原苹果账户导入同一份游戏安装包（IPA），保留原应用标识。若要求卸载旧游戏，请取消。安装成功后回向导核对，再在设备上打开游戏检查角色和资源。\r\n\r\n全能签安装的游戏请回全能签续签。");
    }
    private string PickDestination(string package)
    {
        using (var folder = new FolderBrowserDialog { Description = package + "。选择本机存放位置，将新建独立文件夹。无需选旧版目录。" })
            return folder.ShowDialog(this) == DialogResult.OK ? folder.SelectedPath : null;
    }

    private async void ExtractIOS(Package package)
    {
        try
        {
            string source = Imported(package);
            string destination = chooseDestination(package.Name);
            if (String.IsNullOrEmpty(destination)) return;
            busy = true;
            IProgress<int> hashing = new Progress<int>(percent => status.Text = "校验 iOS ZIP  " + percent + "%");
            IProgress<int> unpacking = new Progress<int>(percent => status.Text = "正在解压 iOS 组件  " + percent + "%");
            string launcher = await Task.Run(() => HubCore.ExtractIOS(package, source, destination, hashing.Report, unpacking.Report));
            status.Text = "正在启动 " + package.Name + "…";
            using (var process = Process.Start(new ProcessStartInfo { FileName = launcher, WorkingDirectory = Path.GetDirectoryName(launcher), UseShellExecute = false }))
            {
                if (process == null || await Task.Run(() => { process.WaitForExit(); return process.ExitCode; }) != 0)
                    throw new InvalidOperationException("启动检查未通过。请按向导提示检查解压目录和所需组件。");
            }
            if (package.ArchiveRoot == HubCore.IOSUpdateRoot)
                status.Text = "已启动 " + package.Name + "。在向导中点「选择游戏目录」。";
            else if (package.ArchiveRoot == HubCore.PreviousUpdateRoot)
                status.Text = "已启动 " + package.Name + "。在向导中点「选择完整版目录」。";
            else
                status.Text = "已启动 " + package.Name + " 的安装向导。";
        }
        catch (Exception error) { status.Text = "未能打开 " + package.Name; Error(error.Message); }
        finally { busy = false; }
    }

    private static void Reveal(string path)
    {
        Process.Start(new ProcessStartInfo { FileName = "explorer.exe", Arguments = "/select,\"" + path + "\"", UseShellExecute = false });
    }

    private void ShowAccounts(TableLayoutPanel panel)
    {
        AddText(panel, "账号管理", 58, true);
        AddActions(panel, MakeButton("PC", () => { route = 0; ShowPage(1); }, 95, route == 0),
            MakeButton("安卓 / MuMu", () => { route = 1; ShowPage(1); }, 120, route == 1),
            MakeButton("iPhone / iPad", () => { route = 2; ShowPage(1); }, 135, route == 2));
        AddText(panel, AccountDetails[route] + "\r\n\r\n导出的 JSON 或 ZIP 可以加密保存到本机。恢复时先导出原文件，再回对应客户端导入。", 132);
        AddActions(panel, MakeButton("保存已导出的账号", SaveAccount, 197, true),
            MakeButton("恢复备份文件", RestoreAccount, 171));
        AddActions(panel, MakeButton("创建新账号指引", () => Error(NewDetails[route]), 197),
            MakeButton("继续当前账号", () => ShowPage(0), 171));
        AddActions(panel, MakeButton("CROWS 账号教程", () => HubCore.OpenUri(HubCore.AccountGuide), 197));
        AddText(panel, "加密备份只能由当前 Windows 用户解开。迁移电脑时，请先导出原备份文件。", 48);
    }

    private void SaveAccount()
    {
        using (var dialog = new OpenFileDialog { Filter = "账号备份 (*.json;*.zip)|*.json;*.zip" })
        {
            if (dialog.ShowDialog(this) != DialogResult.OK) return;
            HubCore.SaveBackup(BackupRoot, HubCore.Routes[route], dialog.FileName);
            status.Text = "账号备份已加密保存到本机。";
        }
    }

    private void RestoreAccount()
    {
        string platform = HubCore.Routes[route];
        string folder = Path.Combine(BackupRoot, platform);
        if (!Directory.Exists(folder)) throw new InvalidOperationException("此平台还没有保存账号备份。");
        using (var open = new OpenFileDialog { InitialDirectory = folder, Filter = "安装中心账号备份 (*.crowsbackup)|*.crowsbackup" })
        {
            if (open.ShowDialog(this) != DialogResult.OK) return;
            string extension = HubCore.BackupExtension(platform, open.FileName);
            using (var save = new SaveFileDialog { FileName = "CROWS-account" + extension,
                Filter = "原账号备份 (*" + extension + ")|*" + extension, DefaultExt = extension.Substring(1), AddExtension = true })
            {
                if (save.ShowDialog(this) != DialogResult.OK) return;
                if (File.Exists(save.FileName)) throw new IOException("请选择新文件名，避免覆盖原备份。");
                HubCore.RestoreBackup(platform, open.FileName, save.FileName);
                status.Text = "已恢复原备份文件。回游戏客户端导入以恢复账号。";
                Error(AccountDetails[route]);
            }
        }
    }

    private void ShowUpdates(TableLayoutPanel panel)
    {
        AddText(panel, "版本与更新", 58, true);
        AddText(panel, "启动时读取已导入的发行清单，与本版内置版本比较。新版从原下载入口取得。", 59);
        AddText(panel, HubCore.UpdateText(HubCore.ReadVersions(VersionsPath)), 202);
        AddActions(panel, MakeButton("导入发行清单", ImportVersions, 181, true),
            MakeButton("重新检查", () => { RefreshBadge(); ShowPage(2); }, 151));
    }

    private void ImportVersions()
    {
        using (var dialog = new OpenFileDialog { Filter = "发行清单 (*.json)|*.json" })
        {
            if (dialog.ShowDialog(this) != DialogResult.OK) return;
            var incoming = HubCore.ReadVersions(dialog.FileName);
            var current = HubCore.ReadVersions(VersionsPath);
            foreach (string key in HubCore.VersionKeys)
                if (incoming[key] > current[key]) current[key] = incoming[key];
            Directory.CreateDirectory(data);
            string pending = Path.Combine(data, Guid.NewGuid().ToString("N") + ".version-tmp");
            var serializer = new System.Web.Script.Serialization.JavaScriptSerializer();
            HubCore.WriteNew(pending, System.Text.Encoding.UTF8.GetBytes(serializer.Serialize(current.ToDictionary(row => row.Key, row => row.Value.ToString()))));
            if (File.Exists(VersionsPath)) File.Replace(pending, VersionsPath, null);
            else File.Move(pending, VersionsPath);
            RefreshBadge();
            ShowPage(2);
        }
    }
}
