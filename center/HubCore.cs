using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;

internal sealed class Package
{
    internal readonly string Route, Name, Hash, ArchiveRoot;
    internal Package(string route, string name, string hash, string archiveRoot = null)
    {
        Route = route;
        Name = name;
        Hash = hash;
        ArchiveRoot = archiveRoot;
    }
}

internal static class HubCore
{
    internal const string HubVersion = "0.1.2";
    internal const string IOSVersion = "0.4.4";
    internal const string IOSDownload = "https://pd.qq.com/s/7sowhwjzks";
    internal const string IOSFullRoot = "Crow-iOS-All-in-One-" + IOSVersion;
    internal const string IOSUpdateRoot = "Crow-iOS-Update-" + IOSVersion;
    internal const string PreviousUpdateRoot = "Crow-iOS-Update-0.4.3";
    internal const string Launcher = "启动安装向导.exe";
    internal const string Creator = "https://space.bilibili.com/226055035";
    internal const string AccountGuide = "https://irfanfahmi.com/smc/accounts/";
    internal const string ResourceGuide = "https://github.com/l3al3y/smc-crows-downloads/releases/tag/smc-crows-v4.0-resources";
    internal const string NightfallGuide = "https://irfanfahmi.com/smc/pc/";

    internal static readonly Package[] Packages = {
        new Package("PC", "Steam 安装器 0.2.1 · EXE", "6622e083508b23ec00600a690f7abb64038e03861ee47f902f348183d0ebf430"),
        new Package("PC", "Steam 安装器 0.2.1 · 7z", "a05cc80217b035f000c2fc9f4c72b5b3f980ad33c47f98da2e8defedd70dc8ee"),
        new Package("PC", "Nightfall 1.8.1 · 在线安装器", "4fbc39b782622565a51efd481d4822f56ceb80cf63d54c02abeb4546ff7f9e85"),
        new Package("Android", "安卓 v4.0 · APK", "2dc1d4fdd690d4110442a5bf85db656f27829ee11b5b49d37112624d0b08e2bf"),
        new Package("Android", "安卓 v4.0 · 资源包 1/3", "7cbe336ed7bd264c2050cca482c38b6b0014293c5a151b5db8eebae531eea35d"),
        new Package("Android", "安卓 v4.0 · 资源包 2/3", "8dee7de17204e555ad00b12270e30d3985338c884e824ab540eb6543aa13ce12"),
        new Package("Android", "安卓 v4.0 · 资源包 3/3", "39404c20e81658cd9a206f71bd95f54c2dc2fd0acd1284979cd52c05989f7577"),
        new Package("iOS", "iOS " + IOSVersion + " · 完整包", "9e9c2658ea4494625cbc4a15fe3d2423041bfb1341ddec1e8b4cd3d70876b747", IOSFullRoot),
        new Package("iOS", "iOS " + IOSVersion + " · 小更新", "3fad280af8a5493d07ae2395c074ababcf9c4fa0364196f2fddbaa2b825a4201", IOSUpdateRoot),
        new Package("iOS", "iOS 0.4.3 · 完整包", "dc4398396f5fe4df08f1ce32b6588106b6dd23f97935a124599b99a47bf7834a", "Crow-iOS-All-in-One-0.4.3"),
        new Package("iOS", "iOS 0.4.3 · 小更新", "8b8fb02353259b431da46417652ac32cc25c9b34805f67cf1e9945126c35a6ee", PreviousUpdateRoot),
        new Package("iOS", "iOS 0.4.2 · 完整包", "92ed4cd459f0fc018bf688898b5d01749ce350c0b4ae1ebc7e431a6779bc6c86", "Crow-iOS-All-in-One-0.4.2"),
        new Package("iOS", "iOS 0.4.1 · 诊断版完整包", "467ff1b7349fe85793f289707b6662800dc9eff62dd60fca9dcad15da45a5a0b", "Crow-iOS-All-in-One-0.4.1"),
        new Package("iOS", "iOS 0.4.1 · 原版完整包", "d50cc577b5eb959fde49bf276445b43a60fb8d5fd8e0151f75757aed78cf37fe", "Crow-iOS-All-in-One-0.4.1"),
        new Package("iOS", "iOS 0.4.1 · 单文件更新", "1c75f26bf84fd11619a102b6625e9391a96cfbf5f51b978b465d0323442aef83"),
        new Package("iOS", "iOS 0.4.0 · 作者版完整包", "8fccf9d8047520f452ca3e789435d6d1b3e66c4bb9f79fd49639969a0904e192", "Crow-iOS-All-in-One-0.4.0"),
        new Package("iOS", "iOS 0.4.0 · 修订版完整包", "b1b615b9d197e9635ad6ad1bc67f34d2e98616aa1dea5de7d404390d62bc7d38", "Crow-iOS-All-in-One-0.4.0"),
        new Package("iOS", "iOS 0.4.0 · 原版完整包", "4ec329cc4a5981147233a738cf00613d91919051cd77fb70989d18487858e937", "Crow-iOS-All-in-One-0.4.0")
    };

    internal static readonly string[] Routes = { "PC", "Android", "iOS" };
    internal static readonly string[] VersionKeys = { "Hub", "PC", "Android", "iOS" };
    private static readonly string[] BaseVersions = { HubVersion, "0.2.1", "4.0.4080323", IOSVersion };

    internal static Dictionary<string, Version> Baseline()
    {
        return VersionKeys.Zip(BaseVersions, (key, version) => new { key, version })
            .ToDictionary(pair => pair.key, pair => Version.Parse(pair.version));
    }

    internal static byte[] ReadBounded(string path, int size)
    {
        using (var stream = File.OpenRead(path))
        {
            if (stream.Length == 0 || stream.Length > size)
                throw new InvalidDataException("文件为空或超过支持的大小。");
            var bytes = new byte[(int)stream.Length];
            int offset = 0;
            while (offset < bytes.Length)
            {
                int read = stream.Read(bytes, offset, bytes.Length - offset);
                if (read == 0) throw new EndOfStreamException();
                offset += read;
            }
            if (stream.ReadByte() != -1) throw new IOException("文件在读取期间变化，请重试。");
            return bytes;
        }
    }

    internal static Package Identify(string path, Action<int> progress)
    {
        using (var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read, 1024 * 1024))
            return Identify(stream, progress);
    }

    private static Package Identify(Stream stream, Action<int> progress)
    {
        using (var sha = SHA256.Create())
        {
            long total = stream.Length;
            if (total == 0 || total > 10L * 1024 * 1024 * 1024)
                throw new InvalidDataException("请选择支持的安装包或资源分卷。");
            var buffer = new byte[1024 * 1024];
            int count;
            int reported = -1;
            while ((count = stream.Read(buffer, 0, buffer.Length)) != 0)
            {
                sha.TransformBlock(buffer, 0, count, null, 0);
                int percent = (int)(100L * stream.Position / total);
                if (percent != reported)
                {
                    progress(percent);
                    reported = percent;
                }
            }
            sha.TransformFinalBlock(new byte[0], 0, 0);
            string hash = BitConverter.ToString(sha.Hash).Replace("-", "");
            return Packages.SingleOrDefault(item => String.Equals(item.Hash, hash, StringComparison.OrdinalIgnoreCase));
        }
    }

    internal static string ExtractIOS(Package expected, string source, string parent, Action<int> hashing, Action<int> extracting)
    {
        if (expected == null || expected.Route != "iOS" || expected.ArchiveRoot == null)
            throw new InvalidDataException("请导入完整包或小更新 ZIP。旧版单文件更新不能解压。");
        using (var stream = new FileStream(source, FileMode.Open, FileAccess.Read, FileShare.Read, 1024 * 1024))
        {
            // Bind this operation to the import the user selected, even if the file
            // was replaced with another, otherwise valid, package. Keep the handle open.
            if (Identify(stream, hashing) != expected)
                throw new InvalidDataException("iOS ZIP 已变更，请重新导入。");
            stream.Position = 0;
            using (var zip = new ZipArchive(stream, ZipArchiveMode.Read))
            {
                long total = zip.Entries.Sum(entry => entry.Length);
                if (zip.Entries.Count > 5000 || total <= 0 || total > 16L * 1024 * 1024 * 1024)
                    throw new InvalidDataException("iOS ZIP 解压大小异常。");
                if (new DriveInfo(Path.GetPathRoot(parent)).AvailableFreeSpace < total + 256L * 1024 * 1024)
                    throw new IOException("所选磁盘空间不足。请换一个本地盘。");
                string root = Path.Combine(Path.GetFullPath(parent), "CROWS-" + Guid.NewGuid().ToString("N").Substring(0, 12)) + Path.DirectorySeparatorChar;
                string prefix = expected.ArchiveRoot + "/";
                string entryPoint = Path.Combine(root, expected.ArchiveRoot, Launcher);
                var paths = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                foreach (var entry in zip.Entries)
                {
                    if (!entry.FullName.StartsWith(prefix, StringComparison.Ordinal) ||
                        !paths.Add(ArchiveDestination(root, entry.FullName)))
                        throw new InvalidDataException("压缩包目录与所选版本不符。");
                }
                if (!paths.Contains(entryPoint) || !paths.Contains(Path.Combine(root, expected.ArchiveRoot, "Crow-iOS-Installer.exe")))
                    throw new InvalidDataException("iOS 安装包缺少启动向导。");
                if (Directory.Exists(root)) throw new IOException("解压目录已存在，请重新选择。");
                Directory.CreateDirectory(root);
                long completed = 0;
                int last = -1;
                var buffer = new byte[1024 * 1024];
                foreach (ZipArchiveEntry entry in zip.Entries)
                {
                    string output = ArchiveDestination(root, entry.FullName);
                    if (entry.Name.Length == 0) Directory.CreateDirectory(output);
                    else
                    {
                        Directory.CreateDirectory(Path.GetDirectoryName(output));
                        using (var content = entry.Open())
                        using (var file = new FileStream(output, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                        {
                            int count;
                            while ((count = content.Read(buffer, 0, buffer.Length)) != 0)
                            {
                                file.Write(buffer, 0, count);
                                completed += count;
                                int percent = (int)(100L * completed / total);
                                if (last != percent) { extracting(percent); last = percent; }
                            }
                            if (file.Length != entry.Length) throw new InvalidDataException("文件未完整解压。");
                        }
                    }
                }
                if (completed != total || !File.Exists(entryPoint)) throw new InvalidDataException("iOS 安装包解压不完整。");
                return entryPoint;
            }
        }
    }

    internal static string ArchiveDestination(string root, string entry)
    {
        if (Path.IsPathRooted(entry) || entry.IndexOf(':') >= 0 ||
            entry.Split('/', '\\').Any(part => part == ".." || part == "."))
            throw new InvalidDataException("压缩包包含无效路径。");
        string path = Path.GetFullPath(Path.Combine(root, entry));
        if (!path.StartsWith(root, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("压缩包包含无效路径。");
        return path;
    }

    internal static void WriteNew(string path, byte[] content)
    {
        using (var stream = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
        {
            stream.Write(content, 0, content.Length);
            stream.Flush(true);
        }
    }

    internal static string SaveBackup(string root, string route, string source)
    {
        CheckRoute(route);
        var data = ReadBounded(source, 16 * 1024 * 1024);
        string extension = Path.GetExtension(source).ToLowerInvariant();
        CheckExtension(extension);
        var prefix = Encoding.ASCII.GetBytes(extension + "\n");
        var payload = new byte[prefix.Length + data.Length];
        Buffer.BlockCopy(prefix, 0, payload, 0, prefix.Length);
        Buffer.BlockCopy(data, 0, payload, prefix.Length, data.Length);
        string folder = Path.Combine(root, route);
        Directory.CreateDirectory(folder);
        string destination = Path.Combine(folder, DateTime.Now.ToString("yyyyMMdd-HHmmss") + "-" + Guid.NewGuid().ToString("N").Substring(0, 8) + ".crowsbackup");
        try
        {
            WriteNew(destination, ProtectedData.Protect(payload, Entropy(route), DataProtectionScope.CurrentUser));
        }
        finally
        {
            Array.Clear(data, 0, data.Length);
            Array.Clear(payload, 0, payload.Length);
        }
        return destination;
    }

    internal static string BackupExtension(string route, string backup)
    {
        byte[] content = DecodeBackup(route, backup);
        try { return GetExtension(content); }
        finally { Array.Clear(content, 0, content.Length); }
    }

    internal static void RestoreBackup(string route, string backup, string destination)
    {
        byte[] content = DecodeBackup(route, backup);
        try
        {
            string extension = GetExtension(content);
            if (!String.Equals(Path.GetExtension(destination), extension, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("请保留原备份文件扩展名。");
            using (var stream = new FileStream(destination, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                int start = extension.Length + 1;
                stream.Write(content, start, content.Length - start);
                stream.Flush(true);
            }
        }
        finally { Array.Clear(content, 0, content.Length); }
    }

    private static byte[] DecodeBackup(string route, string backup)
    {
        CheckRoute(route);
        return ProtectedData.Unprotect(ReadBounded(backup, 17 * 1024 * 1024), Entropy(route), DataProtectionScope.CurrentUser);
    }

    private static byte[] Entropy(string route)
    {
        return Encoding.ASCII.GetBytes("SMC-Crows-Install-Center/AccountBackup/1/" + route);
    }

    private static string GetExtension(byte[] content)
    {
        int end = Array.IndexOf(content, (byte)'\n');
        if (end < 1 || end > 5 || end == content.Length - 1)
            throw new InvalidDataException("备份格式不正确。");
        string extension = Encoding.ASCII.GetString(content, 0, end);
        CheckExtension(extension);
        return extension;
    }

    private static void CheckRoute(string route)
    {
        if (!Routes.Contains(route)) throw new InvalidDataException("请选择备份所属的平台。");
    }

    private static void CheckExtension(string extension)
    {
        if (extension != ".json" && extension != ".zip")
            throw new InvalidDataException("请选择游戏或原向导导出的 JSON / ZIP 账号备份。");
    }

    internal static Dictionary<string, Version> ReadVersions(string path)
    {
        var result = Baseline();
        if (!File.Exists(path)) return result;
        string json = new UTF8Encoding(false, true).GetString(ReadBounded(path, 4096)).TrimStart('\uFEFF');
        var serializer = new JavaScriptSerializer { MaxJsonLength = 4096, RecursionLimit = 4 };
        var inputs = serializer.Deserialize<Dictionary<string, string>>(json);
        if (inputs == null || inputs.Count == 0 || inputs.Keys.Any(key => !VersionKeys.Contains(key)))
            throw new InvalidDataException("版本清单只能包含 Hub、PC、Android、iOS 的版本号。");
        foreach (var input in inputs)
        {
            Version version;
            if (input.Value == null || input.Value.Length > 32 || !Version.TryParse(input.Value, out version))
                throw new InvalidDataException("版本清单中有无效的版本号。");
            if (version > result[input.Key]) result[input.Key] = version;
        }
        return result;
    }

    internal static string UpdateText(Dictionary<string, Version> latest)
    {
        var baseline = Baseline();
        var names = new[] { "安装中心", "PC · Steam 安装器", "安卓 APK", "iOS 安装器" };
        return String.Join(Environment.NewLine + Environment.NewLine, VersionKeys.Select((key, index) =>
            names[index] + "   " + baseline[key] + (latest[key] > baseline[key] ? "  →  " + latest[key] + "（有新版）" : "（内置版本）")));
    }

    internal static void OpenUri(string url)
    {
        var uri = new Uri(url);
        if (uri.Scheme != Uri.UriSchemeHttps) throw new InvalidDataException("下载地址必须使用 HTTPS。");
        System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo { FileName = uri.AbsoluteUri, UseShellExecute = true });
    }
}
