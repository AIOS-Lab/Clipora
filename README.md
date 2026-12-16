<p align="center"><img src="assets/clipora.png" alt="拾光应用图标" width="88"></p>

# 拾光 Clipora · 剪贴板、截图与录屏工具（Windows / macOS）

**Clipboard manager, screenshots and screen recording for Windows and macOS**

**界面语言为简体中文 · The app interface is currently available in Simplified Chinese only.**

拾光在本机保存复制过的文字和图片。按下快捷键就能在光标旁找回历史，勾选多条一起粘贴。还可以截图标注、提取文字或录屏。AI 功能按需开启。

Clipora keeps your clipboard history on your PC. Search and paste multiple items at the cursor, annotate screenshots, extract text with OCR, or record your screen. AI features are optional and off by default.

Windows 10 / 11 x64 · macOS（Apple Silicon / Intel） · [官网 / Website](https://prismor.org) · [发行版本 / Releases](https://github.com/AIOS-Lab/Clipora/releases) · [使用指南](docs/usage.md) · [数据与隐私](docs/usage.md#数据与隐私) · [源码与构建](docs/CODE_WIKI.md#构建发行包)

![拾光工作台，左侧按内容、屏幕捕获和智能工具分组，中间浏览历史，右侧查看和备注原文](assets/screenshots/workspace-history.png)

## 第一次使用

当前源码版本为 **1.0.0-rc.5**。已发布的安装包和便携包见上方发行页。若暂时没有对应版本，可按[源码运行说明](docs/CODE_WIKI.md#源码运行)体验。使用成品无需安装 Python 或注册账号。

| 使用方式 | 选择文件 | 如何启动 |
| --- | --- | --- |
| 日常使用 | `Clipora-Setup.exe` | 按向导安装，从开始菜单打开拾光 |
| 想先试用或单独存放数据 | `Clipora-Portable.zip` | 完整解压到可写目录，保留 `portable_mode.flag`，运行 `Clipora.exe` |

1. 在欢迎页选择快捷键，点击 **开启本地记录**。也可先选「暂不记录」浏览工作台。
2. 打开记事本，依次复制两段不同的文字，再把光标放到空行。
3. 按默认快捷键 `Ctrl+Shift+V`，再按 `2`，刚才第一段文字就会粘贴到光标处。习惯用这个组合键粘贴纯文本时，可以改用 `Alt+V`。

关闭主窗口后拾光会留在系统托盘。双击托盘图标返回工作台，右键可暂停记录或退出。

## 在光标旁找到需要的那一条

<img src="assets/screenshots/workspace-popup.png" alt="快捷粘贴浮窗，显示文本、图片和链接" width="480">

- **找回旧内容**　按 `Tab` 搜索全文、备注和已识别的截图文字。常用地址和模板可以收藏或置顶。
- **合并多段文字**　用 `Ctrl` 加数字勾选多条，按 `Enter` 一次粘贴，每条独占一行。
- **截图取字**　按 `Ctrl+Alt+Q` 框选屏幕，标注、打码、钉图；Windows 调用本地文字识别，macOS 调用 Vision 框架提取内容。
- **录制操作**　按 `Ctrl+Alt+R` 选择窗口或区域；Windows 可分别开启系统声音和麦克风，macOS 暂为静音录制。

[深色工作台](assets/screenshots/workspace-night.png) · [设置中心](assets/screenshots/workspace-settings.png) · [完整快捷键表](docs/usage.md#快捷键)

## 记录由你控制

新用户默认从开启记录后开始保存，历史默认全部保留。你可以在设置里排除应用、限制保留时间或条数。剪贴板可能含有验证码、密码等敏感信息，使用共享设备时可随时暂停记录。

**智能服务默认关闭。** 本地搜索、粘贴、截图取字和录屏可以独立使用。启用智能服务后，改写、翻译、智能检索和整理会把相关内容发送至你配置的模型接口。旧版用户升级后也需主动开启。详见[智能服务说明](docs/usage.md#智能服务)。

## 参与开发

从[开发指南](docs/CODE_WIKI.md)了解源码运行、录屏组件构建、测试和打包流程。到 [Issues](https://github.com/AIOS-Lab/Clipora/issues) 反馈问题时，请注明拾光版本、操作系统版本（Windows / macOS）、安装方式、复现步骤和预期结果。请用示例文本复现，提交截图前遮挡私人内容，保留自己的数据库和配置文件在本机。
