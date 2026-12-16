import os
import sqlite3
import subprocess
import sys

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QDialog
from PyQt6.QtWidgets import QApplication

from core.app_settings import AppSettings
from core.ai_bridge import AIBridge
from core.capture_policy import DEFAULT_EXCLUDED_PROCESSES
from core.clipboard_mgr import ClipboardManager
from core.clipboard_store import ClipboardStore
from core.single_instance import SingleInstanceGuard
from core.runtime_paths import get_data_root
from ui.welcome import choose_capture
from ui.workspace import Workspace as HistoryPanel
from ui.prompt_settings_dialog import PromptSettingsDialog
from ui.quick_paste_popup import QuickPastePopup
from ui.settings_dialog import LLMSettingsDialog
from ui.tray import TrayController


def open_llm_settings(first_launch=False, tray=None):
    dialog = LLMSettingsDialog(first_launch=first_launch)
    result = dialog.exec()
    if first_launch and tray is not None:
        settings = AppSettings.settings()
        api_key = settings.value("llm/api_key", "", type=str).strip()
        if result == int(QDialog.DialogCode.Accepted) and api_key:
            tray.show_message(
                "配置已保存",
                "API Key 已保存，程序会继续在系统托盘后台运行。双击托盘图标即可打开主面板。",
            )
        else:
            tray.show_message(
                "程序正在后台运行",
                "当前未完成 API Key 配置。程序仍会停留在系统托盘中，稍后可从托盘菜单再次打开 LLM 设置。",
            )


def open_prompt_settings(panel=None):
    dialog = PromptSettingsDialog()
    if dialog.exec() and panel is not None:
        panel.reload_prompt_options()


def open_log_dir():
    log_dir = AIBridge.ensure_log_dir()
    if sys.platform == "win32":
        os.startfile(log_dir)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.run(["open", str(log_dir)], check=False)
    else:
        subprocess.run(["xdg-open", str(log_dir)], check=False)


def migrate_llm_defaults(settings):
    """把过旧的 LLM 默认值迁移到更适合当前模型的配置。"""
    timeout = int(settings.value("llm/timeout", 0) or 0)
    max_tokens = int(settings.value("llm/max_tokens", 0) or 0)
    model = settings.value("llm/model", "", type=str).strip()
    has_enable_thinking = settings.contains("llm/enable_thinking")
    has_max_tokens_enabled = settings.contains("llm/max_tokens_enabled")

    changed = False
    if timeout < 60:
        settings.setValue("llm/timeout", 60)
        changed = True
    if max_tokens < 1200:
        settings.setValue("llm/max_tokens", 1200)
        changed = True
    if not model or model == "Qwen/Qwen2.5-7B-Instruct":
        settings.setValue("llm/model", "Pro/zai-org/GLM-5")
        changed = True
    if not has_enable_thinking:
        settings.setValue("llm/enable_thinking", False)
        changed = True
    if not has_max_tokens_enabled:
        settings.setValue("llm/max_tokens_enabled", False)
        changed = True

    if changed:
        settings.sync()


def prepare_capture(settings, background):
    if settings.contains('capture/sync_startup') or settings.contains('prompt/default_prompt'):
        return True
    if background:
        return False
    choice = choose_capture(get_data_root())
    if choice is None:
        return False
    paused, sync, hotkey = choice
    settings.setValue('hotkeys/paste', hotkey)
    settings.setValue('quick_paste/adaptive', True)
    settings.setValue('capture/paused', paused)
    settings.setValue('capture/sync_startup', sync)
    settings.sync()
    return True


def main():
    if sys.argv[1:2] == ['--self-check']:
        if len(sys.argv) != 3:
            return 2
        from core.portable_check import run_check
        return run_check(sys.argv[2])
    instance_guard = SingleInstanceGuard()
    if not instance_guard.acquire():
        print('拾光已在运行，可从系统托盘打开。')
        return 0

    app = QApplication(sys.argv)
    from core.release import VERSION
    from ui.brand import NAME, app_icon
    app.setApplicationDisplayName(NAME)
    app.setApplicationVersion(VERSION)
    if QApplication.instance() is app:
        app.setWindowIcon(app_icon())
    app.setQuitOnLastWindowClosed(False)
    settings = AppSettings.settings()
    if not prepare_capture(settings, '--background' in sys.argv):
        instance_guard.release()
        return 0
    AppSettings.ensure_defaults()

    migrate_llm_defaults(settings)

    # 1. Setup persistent clipboard manager
    clipboard_store = ClipboardStore()
    clip_mgr = ClipboardManager(app.clipboard(), clipboard_store)

    tray = TrayController(app)
    tray.bind_capture(clip_mgr, settings, DEFAULT_EXCLUDED_PROCESSES)
    tray.bind_screenshot(clip_mgr)
    tray.bind_recording(clipboard_store.db_path.parent)
    tray.bind_media_keys(settings)

    # 2. Setup Panel
    panel = HistoryPanel(clip_mgr)
    quick_paste_popup = QuickPastePopup(clip_mgr)

    tray.show()
    root = clipboard_store.db_path.parent
    if root.parent.name.lower() == 'pythonw' and root.name == 'WinClipboardAIEnhancer':
        try:
            clipboard_store.restore_legacy_text(root.parent.parent / 'python' / root.name / 'clipboard.db')
        except (OSError, ValueError, sqlite3.Error):
            tray.show_message('旧库暂时无法读取', '当前历史仍可使用，下次启动会重新核对旧库。')

    # Connect signals
    tray.show_panel_signal.connect(panel.show_panel)
    tray.assistant_action.triggered.connect(panel.open_assistant)
    panel.bind_tools(tray, quick_paste_popup)
    retention_timer = clip_mgr.start_retention(settings)
    app.aboutToQuit.connect(retention_timer.stop)
    tray.simplify_menu(panel.open_settings, quick_paste_popup.show_near_caret)
    tray.clear_history_signal.connect(panel.prompt_clear_history)
    tray.data_management_signal.connect(panel.show_data_management)
    tray.prompt_settings_signal.connect(lambda: open_prompt_settings(panel))
    tray.llm_settings_signal.connect(open_llm_settings)
    tray.open_logs_signal.connect(open_log_dir)

    auto_popup_enabled = settings.value("auto_popup_enabled", False, type=bool)
    tray.set_auto_popup_enabled(auto_popup_enabled)
    panel.set_auto_popup_enabled(auto_popup_enabled)

    def on_auto_popup_changed(enabled):
        enabled = bool(enabled)
        settings.setValue("auto_popup_enabled", enabled)
        settings.sync()
        tray.set_auto_popup_enabled(enabled)
        panel.set_auto_popup_enabled(enabled, announce=True)

    tray.toggle_auto_popup_signal.connect(on_auto_popup_changed)
    panel.auto_popup_changed.connect(on_auto_popup_changed)

    app.aboutToQuit.connect(clip_mgr.close)
    app.aboutToQuit.connect(instance_guard.release)
    if settings.value('capture/sync_startup', True, type=bool) and not settings.value('capture/paused', False, type=bool):
        QTimer.singleShot(0, clip_mgr.capture_current_clipboard)
    if '--background' not in sys.argv:
        QTimer.singleShot(0, panel.show_panel)

    print('拾光 Clipora 已启动。')
    panel.quick_paste_popup = quick_paste_popup
    try:
        return app.exec()
    finally:
        instance_guard.release()


if __name__ == "__main__":
    sys.exit(main())
