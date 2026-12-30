using System;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;

internal static class HubTests
{
    internal static int Run()
    {
        try
        {
            string root = Path.Combine(Path.GetTempPath(), "SMC-Hub-Test-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(root);
            var bytes = Encoding.UTF8.GetBytes("{\"exampleTestData\":true}");
            string account = Path.Combine(root, "account.json");
            string restored = Path.Combine(root, "restored.json");
            HubCore.WriteNew(account, bytes);
            string saved = HubCore.SaveBackup(root, "Android", account);
            Require(HubCore.BackupExtension("Android", saved) == ".json");
            Require(!File.ReadAllBytes(saved).SequenceEqual(bytes));
            HubCore.RestoreBackup("Android", saved, restored);
            Require(File.ReadAllBytes(restored).SequenceEqual(bytes));
            Throws<IOException>(() => HubCore.RestoreBackup("Android", saved, restored));
            Throws<CryptographicException>(() => HubCore.RestoreBackup("iOS", saved, Path.Combine(root, "wrong.json")));
            Require(HubCore.Identify(account, _ => { }) == null);
            string prefix = root + Path.DirectorySeparatorChar;
            Require(HubCore.ArchiveDestination(prefix, "valid/data.txt").StartsWith(prefix));
            Throws<InvalidDataException>(() => HubCore.ArchiveDestination(prefix, "../outside.txt"));
            Throws<InvalidDataException>(() => HubCore.ArchiveDestination(prefix, "valid/../wrong.txt"));
            Throws<InvalidDataException>(() => HubCore.ArchiveDestination(prefix, "starts/file:stream"));
            var ios = HubCore.Packages.Where(p => p.Route == "iOS").ToArray();
            Require(ios.Count(p => p.ArchiveRoot != null) == 10);
            Require(HubCore.IOSDownload == "https://pd.qq.com/s/7sowhwjzks");
            var current = ios.Single(p => p.ArchiveRoot == "Crow-iOS-All-in-One-0.4.4");
            var currentSmall = ios.Single(p => p.ArchiveRoot == "Crow-iOS-Update-0.4.4");
            Require(current.Name == "iOS 0.4.4 · 完整包" && currentSmall.Name == "iOS 0.4.4 · 小更新");
            Require(current.Hash != currentSmall.Hash && currentSmall.ArchiveRoot == HubCore.IOSUpdateRoot);
            Throws<InvalidDataException>(() => HubCore.ExtractIOS(current, account, root, _ => { }, _ => { }));
            Throws<InvalidDataException>(() => HubCore.ExtractIOS(currentSmall, account, root, _ => { }, _ => { }));
            var small = ios.Single(p => p.ArchiveRoot == "Crow-iOS-Update-0.4.3");
            Require(ios.Single(p => p.ArchiveRoot == "Crow-iOS-All-in-One-0.4.3").Hash != small.Hash);
            Require(ios.Count(p => p.ArchiveRoot == "Crow-iOS-All-in-One-0.4.1") == 2);
            var single = ios.Single(p => p.ArchiveRoot == null);
            Throws<InvalidDataException>(() => HubCore.ExtractIOS(single, account, root, _ => { }, _ => { }));
            Throws<InvalidDataException>(() => HubCore.ExtractIOS(small, account, root, _ => { }, _ => { }));
            Throws<InvalidDataException>(() => HubCore.ExtractIOS(null, account, root, _ => { }, _ => { }));
            Require(!Directory.EnumerateDirectories(root, "CROWS-*").Any());

            string update = Path.Combine(root, "versions.json");
            HubCore.WriteNew(update, Encoding.UTF8.GetBytes("{\"Hub\":\"0.1.3\",\"PC\":\"0.1.0\",\"iOS\":\"0.4.1\"}"));
            var latest = HubCore.ReadVersions(update);
            Require(latest["Hub"] == new Version(0, 1, 3));
            Require(HubCore.Baseline()["Hub"] == new Version(0, 1, 2));
            Require(latest["iOS"] == new Version(0, 4, 4));
            Require(!HubCore.UpdateText(HubCore.Baseline()).Contains("有新版"));
            Require(latest["PC"] == new Version(0, 2, 1));
            Require(HubCore.UpdateText(latest).Contains("有新版"));
            string invalid = Path.Combine(root, "invalid.json");
            HubCore.WriteNew(invalid, Encoding.UTF8.GetBytes("{\"url\":\"https://example.com\"}"));
            Throws<InvalidDataException>(() => HubCore.ReadVersions(invalid));
            Require(HubCore.Packages.Select(package => package.Hash).Distinct().Count() == HubCore.Packages.Length);
            Require(HubCore.Packages.All(p => p.Hash.Length == 64 && p.Hash.All(Uri.IsHexDigit)));
            foreach (var path in new[] { account, restored, saved, update, invalid }) File.Delete(path);
            Directory.Delete(Path.GetDirectoryName(saved));
            Directory.Delete(root);
            Console.WriteLine("HUB_SELF_TEST_OK");
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine("HUB_SELF_TEST_FAILED " + error.GetType().Name);
            return 1;
        }
    }

    private static void Require(bool condition)
    {
        if (!condition) throw new InvalidOperationException();
    }

    private static void Throws<T>(Action action) where T : Exception
    {
        try { action(); }
        catch (T) { return; }
        throw new InvalidOperationException();
    }
}
