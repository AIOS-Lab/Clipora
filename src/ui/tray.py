from PyQt6.QtWidgets import QInputDialog, QMenu, QSystemTrayIcon
from PyQt6.QtGui import QAction
from PyQt6.QtCore import pyqtSignal, QObject

class TrayController(QObject):
    show_panel_signal = pyqtSignal()
    toggle_auto_popup_signal = pyqtSignal(bool)
    clear_history_signal = pyqtSignal()
    data_management_signal = pyqtSignal()
    prompt_settings_signal = pyqtSignal()
    llm_settings_signal = pyqtSignal()
    open_logs_signal = pyqtSignal()
    
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.tray = QSystemTrayIcon()
        self.auto_popup_action = None
        
        from ui.brand import app_icon
        self.tray.setIcon(app_icon())
        
        # Setup context menu
        self.menu = QMenu()
        
        show_action = QAction("显示历史面板", self.menu)
        show_action.triggered.connect(self.show_panel_signal.emit)

        self.auto_popup_action = QAction("复制后自动弹出", self.menu)
        self.auto_popup_action.setCheckable(True)
        self.auto_popup_action.toggled.connect(self.toggle_auto_popup_signal.emit)

        prompt_settings_action = QAction("Prompt 设置...", self.menu)
        prompt_settings_action.triggered.connect(self.prompt_settings_signal.emit)

        llm_settings_action = QAction("LLM 设置...", self.menu)
        llm_settings_action.triggered.connect(self.llm_settings_signal.emit)

        data_menu = QMenu("数据管理", self.menu)
        data_panel_action = QAction("打开数据管理...", data_menu)
        data_panel_action.triggered.connect(self.data_management_signal.emit)

        open_logs_action = QAction("打开日志目录", data_menu)
        open_logs_action.triggered.connect(self.open_logs_signal.emit)

        clear_action = QAction("清空历史...", data_menu)
        clear_action.triggered.connect(self.clear_history_signal.emit)
        data_menu.addAction(data_panel_action)
        data_menu.addAction(open_logs_action)
        data_menu.addSeparator()
        data_menu.addAction(clear_action)
        
        exit_action = QAction("退出", self.menu)
        exit_action.triggered.connect(self.app.quit)
        
        self.menu.addAction(show_action)
        self.assistant_action = self.menu.addAction('智能检索与模型设置…')
        self.organization_action = self.menu.addAction('智能整理队列…')
        self.menu.addSeparator()
        self.menu.addAction(self.auto_popup_action)
        self.menu.addAction(prompt_settings_action)
        self.menu.addAction(llm_settings_action)
        self.menu.addMenu(data_menu)
        self.menu.addSeparator()
        self.menu.addAction(exit_action)
        
        self.tray.setContextMenu(self.menu)
        self.tray.setToolTip('拾光 Clipora')
        
        # Also show on double click
        self.tray.activated.connect(self._on_tray_activated)

    def simplify_menu(self, settings, paste):
        actions = self.menu.actions()
        main = actions[0]
        main.setText('打开主界面')
        exit_action = next(action for action in actions if action.text() == '退出')
        for action in actions:
            self.menu.removeAction(action)
        self.menu.addAction(main)
        paste_action = self.media_keys.actions['paste']
        paste_action.triggered.connect(paste)
        self.menu.addAction(paste_action)
        self.menu.addSeparator()
        self.menu.addAction(self.screenshot_action)
        self.menu.addAction(self.record_action)
        self.menu.addMenu(self.recent_recordings)
        self.menu.addSeparator()
        self.menu.addAction(self.pause_capture_action)
        self.menu.addAction('设置…').triggered.connect(settings)
        self.menu.addAction(exit_action)

    def bind_organization(self, manager):
        from ui.organization import OrganizationDialog

        self.organization_dialog = None

        def release():
            dialog = self.organization_dialog
            self.organization_dialog = None
            if dialog is not None:
                dialog.deleteLater()

        def show_queue():
            if self.organization_dialog is None:
                self.organization_dialog = OrganizationDialog(manager)
                self.organization_dialog.finished.connect(release)
            self.organization_dialog.showNormal()
            self.organization_dialog.raise_()
            self.organization_dialog.activateWindow()

        self.organization_action.triggered.connect(show_queue)

    def bind_media_keys(self, settings, native=None):
        from ui.media_keys import MediaKeys
        self.media_keys = MediaKeys(self, settings, native)

    def bind_screenshot(self, manager):
        from capture import ScreenshotController

        self.result_windows = set()
        self.screenshot = ScreenshotController()
        self.screenshot_action = QAction('截图与文字识别…', self.menu)
        self.menu.insertAction(self.auto_popup_action, self.screenshot_action)
        self.screenshot_action.triggered.connect(self.screenshot.start)
        self.screenshot.capture_failed.connect(lambda error: self.show_message('截图失败', error))

        def accept_image(image, translation=None):
            try:
                item = manager.store.save_image_item(image, source_kind='screenshot')
                if translation is None:
                    manager.copy_item_to_clipboard(item)
                manager._notify('add', item)
                if translation is not None:
                    from ui.screenshot_results import ScreenshotResults
                    window = ScreenshotResults(manager, item)
                    self.result_windows.add(window)
                    window.finished.connect(lambda _: self.result_windows.discard(window))
                    window.show()
                    window.start(translation)
            except Exception as exc:
                self.show_message('截图处理失败', str(exc))

        self.screenshot.image_ready.connect(accept_image)
        self.screenshot.recognize_requested.connect(accept_image)
        # 覆盖层结束（取消或完成）后，恢复被隐藏的主面板。
        self.screenshot.session_closed.connect(self.show_panel_signal.emit)

    def bind_recording(self, folder):
        from core.media_catalog import MediaCatalog

        self.catalog = MediaCatalog(folder)
        self.record_dialog = None
        self.record_action = QAction("录制屏幕…", self.menu)
        self.record_action.triggered.connect(self.open_recorder)
        self.recent_recordings = QMenu("最近录屏", self.menu)
        self.menu.insertAction(self.auto_popup_action, self.record_action)
        self.menu.insertMenu(self.auto_popup_action, self.recent_recordings)
        self._refresh_recordings()

    def open_recorder(self):
        try:
            if self.record_dialog is None:
                from recording import RecordingDialog

                dialog = RecordingDialog()
                dialog.recording_saved.connect(self._recording_saved)
                dialog.destroyed.connect(self._release_recorder)
                self.record_dialog = dialog
            self.record_dialog.showNormal()
            self.record_dialog.raise_()
            self.record_dialog.activateWindow()
        except Exception as exc:
            self.show_message("录屏暂时不可用", str(exc))

    def _release_recorder(self):
        self.record_dialog = None

    def _recording_saved(self, path):
        try:
            self.catalog.add_video(path)
        except Exception as exc:
            self.show_message("录屏未登记", str(exc))
            return
        self._refresh_recordings()

    def _refresh_recordings(self):
        self.recent_recordings.clear()
        try:
            paths = self.catalog.videos(limit=10)
        except Exception as exc:
            self.show_message("无法读取录屏目录", str(exc))
            return
        for path in paths:
            action = self.recent_recordings.addAction(path.name)
            action.setToolTip(str(path))
            action.triggered.connect(lambda checked=False, p=path: self._play_video(p))
        self.recent_recordings.setEnabled(bool(paths))

    def _play_video(self, path):
        from PyQt6.QtCore import QUrl
        from PyQt6.QtGui import QDesktopServices

        if not path.is_file() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self.show_message("无法打开录屏", str(path))

    def bind_capture(self, manager, settings, defaults):
        self.pause_capture_action = QAction("暂停记录剪贴板", self.menu)
        self.pause_capture_action.setCheckable(True)
        self.exclude_action = QAction("排除应用…", self.menu)
        self.menu.insertAction(self.auto_popup_action, self.pause_capture_action)
        self.menu.insertAction(self.auto_popup_action, self.exclude_action)

        def apply_pause(paused):
            manager.set_capture_paused(paused)
            self.tray.setToolTip('拾光 Clipora' + (" 已暂停记录" if paused else ""))

        def toggle_pause(paused):
            apply_pause(paused)
            settings.setValue("capture/paused", paused)
            settings.sync()

        def exclusions():
            text = settings.value("capture/excluded_processes", "\n".join(defaults), type=str)
            return list(dict.fromkeys(line.strip().lower() for line in text.splitlines() if line.strip()))

        self.excluded_processes = exclusions

        def edit_exclusions():
            text, accepted = QInputDialog.getMultiLineText(
                None, "排除应用", "每行填写一个进程名（例如 voiceinput.exe）。留空可取消应用排除。",
                "\n".join(exclusions()),
            )
            if accepted:
                settings.setValue("capture/excluded_processes", text.strip())
                settings.sync()
                manager.set_excluded_processes(exclusions())

        paused = settings.value("capture/paused", False, type=bool)
        self.pause_capture_action.setChecked(paused)
        apply_pause(paused)
        manager.set_excluded_processes(exclusions())
        self.pause_capture_action.toggled.connect(toggle_pause)
        self.exclude_action.triggered.connect(edit_exclusions)

    def _on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.show_panel_signal.emit()

    def show(self):
        self.tray.show()

    def set_auto_popup_enabled(self, enabled):
        if self.auto_popup_action is None:
            return
        self.auto_popup_action.blockSignals(True)
        self.auto_popup_action.setChecked(enabled)
        self.auto_popup_action.blockSignals(False)

    def show_message(self, title, message, msecs=6000):
        self.tray.showMessage(title, message, QSystemTrayIcon.MessageIcon.Information, msecs)
