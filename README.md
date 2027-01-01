# 机动都市阿尔法 · 乌鸦服安装工具

卟啉君维护的 Windows 玩家工具。两套程序可以分别修改和测试。只改界面、提示或按钮时，提交改动的源码即可，无需重新打包游戏资源。

| 项目 | 当前基线 | 从哪里开始 |
| --- | --- | --- |
| [iPhone 与 iPad 安装向导](ios/) | 0.4.4，配套 iLoader 2.4.9 | [界面与按钮](ios/guided.py)、[新手说明](ios/onboarding.py)、[错误诊断](ios/diagnostics.py)、[设备操作](ios/device.py) |
| [安装中心](center/) | 0.1.2 | [窗口和下载入口](center/Program.cs)、[安装包识别、解压和账号备份](center/HubCore.cs)、[版本清单示例](center/versions.example.json) |

玩家请从[下载汇总](https://pd.qq.com/s/7sowhwjzks)获取发布包。首次安装选 0.4.4 完整包。已有 0.4.0 至 0.4.3 完整解压目录的玩家可用 0.4.4 小更新。解压到新文件夹，在向导首页点「选择游戏目录」，选择旧版根目录或其中的 `game-files`。请保留旧目录中的 `platform-installers`。

仓库提供开发源码、测试和随包文字说明。游戏安装包、资源、驱动和第三方程序需另行准备。玩家可先看[安装中心使用说明](center/使用说明.txt)、[苹果向导使用说明](ios/从这里开始.txt)或[小更新说明](ios/小更新使用说明.txt)。

## 在本机运行

以下命令在 64 位 Windows 的 PowerShell 里执行。每组都从仓库根目录开始。

### iOS 安装向导

使用带 Tk 的 Python 3.12。首次安装依赖需要联网。日常改界面和跑测试无需连接手机或登录 Apple 账户。

```powershell
cd ios
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B guide_tests.py
.\.venv\Scripts\python.exe -B guided.py
```

0.4.4 的源码测试共 174 项。源码测试还检查打包配置和界面，冻结程序自检只运行适用于成品的用例。遇到 `ModuleNotFoundError` 时，先确认安装依赖和运行测试用的是同一个虚拟环境。需要定位失败用例时，在 `ios` 目录执行以下命令。

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests guide_tests review_regressions update_tests repair_tests
```

向导默认会后台查询版本和检测 USB 设备。设置环境变量 `CROW_IOS_AUTO_CHECKS=0` 后启动，可关闭这两项自动检查。手动检查和首次启动说明仍可用。更新页只显示官方版本和下载入口。升级时请单独解压完整的新版，避免丢失启动校验所需的文件。

**换号前先导出账号并彻底退出游戏。** 设备不支持安全写入时，向导会在移动原账号前停止。若中断后显示待核对，请保持游戏关闭，连接原设备，在「备份 / 切换账号」中选择原游戏，点「核对上次切换」。保留手机文件和本机备份。离线测试没有验证真实设备上文件服务的硬链接支持、签名或角色登录。

要构建本地向导程序，在同一目录执行 `.\.venv\Scripts\python.exe -B build_package.py freeze`。产物位于 `local-build/crow-0.4.4-player-build/dist/Crow-iOS-Installer/`，运行时保留同目录的 `_internal`。构建器会拒绝覆盖已有产物，可在新工作目录重新构建。

完整包和小更新还依赖本地原包、第三方工具及对应版本的审核记录。维护者可在 `ios/local-build/inputs.json` 指定本地输入的绝对路径。`library` 指向归档根目录，三个文件键见[构建脚本](ios/build_package.py)里的 `LOADER_REPLACEMENTS`。配置只指定位置，大小和摘要由脚本固定。请勿提交本机配置、未签核产物或账号资料。

发行时，[启动程序](ios/CrowStart.cs)会嵌入本次构建的文件校验清单。只替换旧包中的可执行文件会导致校验失败。

### 安装中心

使用 Windows 的 .NET Framework 4.x 64 位 C# 编译器。编译完成后运行自检，退出码为 0 表示通过。

```powershell
cd center
& "$env:WINDIR/Microsoft.NET/Framework64/v4.0.30319/csc.exe" /nologo /codepage:65001 /platform:x64 /optimize+ /warnaserror+ /r:System.Windows.Forms.dll /r:System.Drawing.dll /r:System.Security.dll /r:System.Web.Extensions.dll /r:System.IO.Compression.dll /target:winexe /out:Hub-local.exe Program.cs HubCore.cs HubTests.cs
Start-Process -FilePath .\Hub-local.exe -ArgumentList '--self-test' -Wait -PassThru | Select-Object ExitCode
```

双击生成的 `Hub-local.exe` 可看界面。自检使用临时模拟数据。真实备份由当前 Windows 用户加密保管，请保留原始备份。

## 一起维护

按[协作说明](CONTRIBUTING.md)提交合并请求。更新 iLoader 时，请一并检查[工具来源](ios/iLoader-PROVENANCE.json)和[文件校验清单](ios/manifest.json)。发布新的苹果安装包后，还需要更新安装中心识别的文件摘要。

iOS 向导沿用 [GPL-3.0-or-later](ios/LICENSE)，第三方组件见[随包声明](ios/THIRD_PARTY_NOTICES.txt)。安装中心的授权单独处理。
