# 拾光 Clipora 开发指南

[使用指南](usage.md) · [源码运行](#源码运行) · [构建发行包](#构建发行包) · [验证](#验证)

## 源码运行

建议使用 Windows 10 / 11 x64、64 位 Python 3.14 和 PowerShell。以下命令从仓库根目录执行。运行依赖见 [requirements.txt](../requirements.txt)。

```powershell
py -3.14 -m venv .venv
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $python -m pip install -r requirements.txt
& $python -m pip install pytest pyinstaller==6.19.0
& $python src/main.py
```

### macOS 运行

macOS（Apple Silicon / Intel）使用同一套 Python 源码，依赖通过 `requirements.txt` 中的平台标记安装：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip install pytest
.venv/bin/python src/main.py
```

打包启动器版 `.app`：

```bash
sh scripts/build_mac_app.sh
# 产物在 dist/Clipora.app，启动器按相对位置定位项目内 .venv 与 src/main.py
```

macOS 全局快捷键与跨应用粘贴依赖辅助功能权限，需在「系统设置 → 隐私与安全性 → 辅助功能」中允许本应用；未授权时热键不注册、粘贴事件被静默丢弃。macOS 录屏暂为静音采集，系统声音与麦克风尚未移植。

第一次启动请在欢迎页选择记录方式。测试时可选「暂不记录」。`--background` 适用于已经完成首启的用户。当前用户会话只能打开一个实例，调试前从托盘退出正在运行的版本。

录音需要 .NET Framework 4.8 和 Windows 媒体组件。首次构建录音宿主需要联网访问 NuGet 与 NAudio 的公开仓库，脚本对下载文件逐个核对 SHA256，使用系统自带的 64 位 .NET Framework C# 编译器。成品用户无需执行此步骤。

```powershell
& $python src/recording/build_audio_host.py
```

## 模块与入口

```mermaid
flowchart TD
    A["main.py 启动"] --> B["单实例与首次记录选择"]
    B --> C["ClipboardManager 剪贴板监听"]
    C --> D["ClipboardStore 历史与图片"]
    B --> E["TrayController 托盘与全局快捷键"]
    E --> F["QuickPastePopup 快捷粘贴"]
    E --> G["Workspace 工作台"]
    E --> H["截图与录屏"]
    F --> C
    G --> C
    H --> I["文字识别与媒体目录"]
    G --> J["智能服务开关"]
    J --> K["配置的模型接口"]
```

| 模块 | 职责与关键接口 |
| --- | --- |
| [main.py](../src/main.py) | `main()` 分流独立自检、普通启动与后台启动。`prepare_capture()` 在创建监听器前处理首启，随后初始化默认设置、托盘和工作台。 |
| [single_instance.py](../src/core/single_instance.py) | `SingleInstanceGuard` 通过 Windows 命名互斥量保护同一用户会话，沿用旧应用标识。 |
| [runtime_paths.py](../src/core/runtime_paths.py) | `get_data_root()` 选择数据根目录。程序旁有 `portable_mode.flag` 或设置 `WIN_CLIPBOARD_AI_PORTABLE=1` 时使用程序目录下的 `data`。源码模式兼容 `python` 和 `pythonw` 历史目录。 |
| [app_settings.py](../src/core/app_settings.py) | `AppSettings.settings()` 返回当前用户配置或便携版的 `settings.ini`。保留原组织名和应用名。`ensure_defaults()` 初始化提示词与模型设置。 |
| [workspace.py](../src/ui/workspace.py) | `Workspace` 继承 [HistoryPanel](../src/ui/panel.py)，复用详情、搜索、图片预览、备注和数据管理。`navigate()` 切换页面，`bind_tools()` 连接托盘与浮窗。 |
| [preferences.py](../src/ui/preferences.py) | 共用托盘的暂停和自动弹出动作，管理启动同步、排除进程、保留策略、快捷键、主题、浮窗高度和智能开关。 |
| [brand.py](../src/ui/brand.py) | `mark()` 绘制图标，`app_icon()` 提供多尺寸图像。[workspace_style.py](../src/ui/workspace_style.py) 定义深浅色样式。 |
| [tray.py](../src/ui/tray.py) | `TrayController` 绑定剪贴板、截图、录屏及快捷键。`simplify_menu()` 将常用动作放入托盘菜单。 |
| [media_keys.py](../src/ui/media_keys.py) | `MediaKeys` 统一管理 `paste`、`capture`、`record`。借助 [WindowsHotkeyFilter](../src/core/global_hotkey.py) 监听 Windows 消息。先注册新组合，再注销原组合。注册失败保留旧绑定，清空则停用。 |

## 从复制到粘贴

1. [ClipboardManager](../src/core/clipboard_mgr.py) 接收 Qt 的 `dataChanged` 信号，Windows 序列号轮询用于补偿缺失信号。启动时仅在 `capture/sync_startup` 为真且未暂停时调度 `capture_current_clipboard()`。新用户默认跳过，旧配置缺少该键时沿用原行为。
2. [CapturePolicy](../src/core/capture_policy.py) 根据来源进程、剪贴板格式及排除标志决定是否入库和是否允许自动分析。`_capture_clipboard_snapshot()` 将文本和图片送入 [ClipboardStore](../src/core/clipboard_store.py)。
3. `save_text_item()` 和 `save_image_item()` 按内容哈希识别重复项。`on_history_event()` 通知界面更新，工作台首批显示 30 条，隐藏时标记待刷新。
4. [QuickPastePopup](../src/ui/quick_paste_popup.py) 的 `show_near_caret()` 记录原焦点，优先定位输入光标，无法定位时使用鼠标位置。`_read_history_page()` 从 `list_recent_summaries()` 取最近 50 至 100 条，搜索或常用筛选走 `list_items()`。每页多取一条判断下一页。
5. `_stable_list_height()` 按可用屏幕高度和 `quick_paste/adaptive` 计算行数。`showEvent()` 在实际视口宽度确定后更新行布局。`PasteRow` 控制收藏与置顶按钮的可见性。`_handle_key_event()` 区分数字粘贴和搜索输入。
6. `_checked_items()` 按列表位置排序。`_resolve_item()` 在粘贴前重新取完整记录，跳过已删除项目。`_paste_items()` 合并纯文本，混合内容通过 `_begin_paste()` 进入逐条输出队列。`_send_pending_paste()` 处理目标窗口粘贴。主面板另用 `keyboard` 发送粘贴组合键。

## 数据与维护

`clipboard.db` 使用 SQLite。`items` 保存类型、时间、哈希、来源和标记，`categories` 保存分类，`item_text` 保存文本与 HTML，`item_notes` 保存备注。`item_assets` 索引 `assets` 原图和 `thumbs` 缩略图。`image_ocr` 保存识别文本、行坐标和译文。`analysis_results` 保存模型分析，`fts_items` 保存检索文本。`item_category_events` 保留手动改分类的纠偏记录。

- `update_item_category()` 记录用户纠偏。`save_analysis_result()` 保存结构化分析与检索信息。`_repair_legacy_ocr_index()` 修复旧版改写后的图片文字索引。
- [retention.py](../src/core/retention.py) 定义保留策略。`start_retention()` 首次延迟 15 秒，常规间隔 15 分钟，满批后 500 毫秒继续。`prune_history()` 每批最多删除 100 条普通图文，跳过收藏和置顶。数据库事务完成后按路径和哈希检查关联图片，整理队列按删除的条目失效。
- `create_backup()` 将数据库快照、原图和缩略图打入 ZIP。录制偏好 `recording.ini`、媒体目录 `media.db`、视频文件以及应用设置独立保存。
- [portable_history.py](../src/core/portable_history.py) 校验便携历史迁移，[legacy_text.py](../src/core/legacy_text.py) 按来源与哈希恢复旧源码库的文本。公开构建使用空目录，历史迁移单独进行。

## 截图与录屏

[capture](../src/capture/) 处理选区、标注、钉图。[local_ocr.py](../src/core/local_ocr.py) 按平台分流：Windows 调用本地文字识别，macOS 调用 Vision 框架（`VNRecognizeTextRequest`），[screenshot_results.py](../src/ui/screenshot_results.py) 按行坐标展示原文与译图。

[recording](../src/recording/) 负责屏幕采集、Qt 视频编码与成片检查。采集后端按平台选择：Windows 为 GDI32/DWM 实现的 `WinNativeCapture`，macOS 为 `MacNativeCapture`（区域走 `QScreen.grabWindow`，窗口走 `CGWindowListCreateImage`），二者接口均为 `frame() / close()`。`RecorderHost.cs` 使用 NAudio 处理 Windows 系统声音和麦克风；macOS 暂未移植音频采集，录制为静音视频。`recording.ini` 保存音频和输出目录偏好，默认输出到系统视频目录的 `ClipboardRecordings`。[media_catalog.py](../src/core/media_catalog.py) 维护录屏路径及收藏。

全局快捷键同样按平台分流：Windows 为 `WindowsHotkeyFilter`（`RegisterHotKey` 消息过滤），macOS 为 [mac_hotkey.py](../src/core/mac_hotkey.py) 的 `MacHotkeyMonitor`（NSEvent 全局/本地监控）。粘贴事件由 [paste_bridge.py](../src/core/paste_bridge.py) 统一桥接，macOS 后置 `Cmd+V`。

## 智能服务与本地边界

[model_privacy.py](../src/core/model_privacy.py) 读取 `privacy/model_requests`，缺省为关闭。下列三个请求入口都检查总开关。自动分析由 `memory_analysis/auto_analyze_text` 另行控制。

- [discovery/service.py](../src/discovery/service.py) 的 `_request()` 处理模型列表、连接测试、检索与翻译。`rank()` 最多发送 10 条候选片段。`DiscoveryService.search()` 可独立查询本地记录。界面见 [dialog.py](../src/discovery/dialog.py) 和 [translation_page.py](../src/ui/translation_page.py)。
- [ai_bridge.py](../src/core/ai_bridge.py) 的 `rewrite_text()` 使用显式配置的通用模型密钥。`_build_messages()` 合并内部规则、默认提示词、选中槽位、长度约束及原文。日志只保留请求编号、长度、耗时和状态等诊断信息。
- [memory_analysis.py](../src/core/memory_analysis.py) 的 `analyze_text_item()` 校验本地限制和模型配置，`_post_chat_completion()` 发送请求，`_parse_message_payload()` 兼容工具调用和 JSON 返回。[organization.py](../src/core/organization.py) 管理任务队列，界面支持暂停、重试和撤销。

## 构建发行包

先完成上方源码环境和录音宿主准备。构建安装器还需要 Inno Setup 6。脚本会检查当前用户和系统默认安装目录以及命令搜索路径，也可通过 `-Compiler` 指定 `ISCC.exe`。更改图标后先运行 `& $python scripts/render_brand.py`，更改界面后可运行 `& $python scripts/render_workspace.py` 以临时数据库和合成内容更新截图。

```powershell
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/build_installer.ps1 -Python $python
```

[build_installer.ps1](../scripts/build_installer.ps1) 调用 [build_portable.ps1](../scripts/build_portable.ps1) 生成一份包含录音宿主、图标及版本资源的可执行文件。[clipora.iss](../scripts/clipora.iss) 将相同程序安装到当前用户目录，沿用 `WinClipboardAIEnhancer.exe` 文件名以兼容旧数据路径。[package_release.py](../scripts/package_release.py) 检查空数据目录，仅压缩 `Clipora.exe` 和 `portable_mode.flag`，并生成校验值。

默认输出为 `dist/Clipora-1.0.0-rc.5/` 下的 `Clipora-Setup.exe`、`Clipora-Portable.zip` 和 `SHA256SUMS.txt`。重复构建时用 `-OutputRoot` 指向另一个空目录。[版本与地址](../src/core/release.py) 中的 `VERSION` 供应用、安装器和 [版本资源生成脚本](../scripts/release_version.py) 共用。发版时更新此值和文档中的展示版本，标签采用 `v主版本.次版本.补丁版本`，候选版追加 `-rc.序号` 并标记预发布。[更新入口](../src/ui/release.py) 在点击后异步读取 GitHub 最新正式版，超时为 10 秒，下载始终跳转到固定仓库的发行页。

仅构建便携目录可执行以下命令，默认输出 `dist/portable_release/`。需要使用其他空目录时可指定 `-ReleaseDirName`。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/build_portable.ps1 -Python $python
```

## 历史检索性能

`list_items()` 先检查显示顺序靠前的记录是否已有足够索引命中。命中不足时分别扫描索引、预览、正文、备注和分类，合并去重并排序分页后再读取详情。这样在旧版索引缺失时也能搜到正文或备注。数据库文件映射上限设为 128 MiB。

运行 `& $python scripts/benchmark_history.py` 会在临时目录创建十万条合成文本。每组先预热 3 次，再采样 30 次，分别输出中位数与第 95 百分位。浮窗测量包含隐藏窗口的打开、事件处理和收起，检索测量为数据库查询前 30 条，不含输入防抖或画面呈现。

## 验证

```powershell
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $python -m compileall -q src tests scripts
& $python -m pytest -q
& $python -m pytest -q tests/test_quick_paste_popup.py tests/test_retention.py tests/test_discovery_transport.py
```

录屏专项需要可交互的 Windows 会话。单独启动 PowerShell 后执行以下命令，测试使用测试窗口和合成音频。

```powershell
$env:QT_QPA_PLATFORM = 'windows'
$env:RECORDING_LIVE_TEST = '1'
.\.venv\Scripts\python.exe -m pytest -q tests/test_recording.py
```

候选包解压后可从便携目录运行隔离自检。报告路径必须尚不存在。自检覆盖工作台、快捷粘贴、设置、整理、截图、文字识别、检索、录屏、音频宿主与视频回读。真实音频设备、安装向导和跨应用粘贴另行验证。

```powershell
$report = Join-Path $env:TEMP ("clipora-" + [guid]::NewGuid().ToString('N') + '.json')
$process = Start-Process -FilePath .\Clipora.exe -ArgumentList ('--self-check "' + $report + '"') -Wait -PassThru
$process.ExitCode
Get-Content -LiteralPath $report -Encoding UTF8
```
