import sys
from pathlib import Path
from time import monotonic

from PyQt6.QtCore import QProcess, QSettings, QStandardPaths, QTimer, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

from .engine import AudioPlan, CaptureTarget, RecordingSession, available_engine
from .targets import RegionPicker, exclude_control_window, list_windows, window_available


def preferences_path():
    from core.runtime_paths import get_settings_path

    return get_settings_path().with_name("recording.ini")


STATE_TEXT = {
    "starting": "正在启动录制引擎…", "recording": "正在录制", "pausing": "正在暂停…",
    "paused": "已暂停", "resuming": "正在继续…", "finishing": "正在封装视频…",
    "validating": "正在校验成片…",
}


class RecordingDialog(QDialog):
    recording_saved = pyqtSignal(str)

    IS_MAC = sys.platform == "darwin"

    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle("屏幕录制")
        self.setMinimumWidth(440)
        self.setModal(False)
        self.engine = available_engine()
        self.session = RecordingSession(self.engine, self)
        self.session.state_changed.connect(self._state_changed)
        self.session.saved.connect(self._saved)
        self.session.failed.connect(self._failed)
        self.session.volume_changed.connect(self._volume)
        self.preferences = QSettings(str(preferences_path()), QSettings.Format.IniFormat)
        self.region = None
        self.picker = None
        self.active_target = None
        self._unavailable = False
        self.last_file = None
        self.elapsed = 0.0
        self.resumed_at = None
        self.devices = QProcess(self)
        self.devices.finished.connect(self._devices_finished)
        self.devices.errorOccurred.connect(self._devices_error)
        self.device_timeout = QTimer(self, singleShot=True, interval=5000)
        self.device_timeout.timeout.connect(self.devices.kill)
        self.timer = QTimer(self, interval=200)
        self.timer.timeout.connect(self._tick)
        self._build_form()
        self._refresh_targets()
        self._update_controls()

    def _build_form(self):
        self.mode = QComboBox()
        self.mode.addItems(["固定区域", "跟随窗口"])
        self.mode.currentIndexChanged.connect(self._refresh_targets)
        self.target = QComboBox()
        self.target.currentIndexChanged.connect(self._target_changed)
        self.choose_region = QPushButton("框选")
        self.choose_region.clicked.connect(self._pick_region)
        self.refresh = QPushButton("刷新")
        self.refresh.clicked.connect(self._refresh)
        self.selection = QLabel("尚未框选区域")
        self.selection.setWordWrap(True)

        self.system_audio = QCheckBox("系统声音")
        self.microphone = QCheckBox("麦克风")
        self.output_device = QComboBox()
        self.input_device = QComboBox()
        self.output_device.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.input_device.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        for kind, check, combo in (("output", self.system_audio, self.output_device),
                                   ("input", self.microphone, self.input_device)):
            check.setChecked(self.preferences.value(f"audio/{kind}_enabled", False, type=bool))
            check.toggled.connect(self._update_controls)
            combo.currentIndexChanged.connect(self._update_controls)
        if self.IS_MAC:
            # macOS 暂未移植系统声音/麦克风采集，默认静音录制。
            self.system_audio.setEnabled(False)
            self.microphone.setEnabled(False)
            self.output_device.setEnabled(False)
            self.input_device.setEnabled(False)

        movies = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MoviesLocation)
        default_directory = Path(movies or str(Path.home())) / "ClipboardRecordings"
        self.directory = QLineEdit(self.preferences.value("directory", str(default_directory), type=str))
        self.directory.textChanged.connect(self._update_controls)
        self.browse = QPushButton("选择目录")
        self.browse.clicked.connect(self._browse)
        self.start_button = QPushButton("开始录制")
        self.start_button.clicked.connect(self._start)
        self.pause_button = QPushButton("暂停")
        self.pause_button.clicked.connect(self._pause_or_resume)
        self.stop_button = QPushButton("停止")
        self.stop_button.clicked.connect(self.session.stop)
        self.open_directory = QPushButton("打开目录")
        self.open_directory.clicked.connect(self._open_directory)
        self.play = QPushButton("播放成片")
        self.play.clicked.connect(lambda: self._open_path(self.last_file))
        self.copy = QPushButton("复制成片路径")
        self.copy.clicked.connect(self._copy_path)
        self.clock = QLabel("00:00:00")
        self.meter = QProgressBar()
        self.meter.setRange(0, 100)
        self.meter.setFormat("录制音量 %p%")
        self.meter.setValue(0)
        self.status = QLabel("请选择录制目标" if self.engine else "便携音频组件不可用，仍可静音录制")
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self.settings = QWidget()
        form = QFormLayout(self.settings)
        form.setContentsMargins(0, 0, 0, 0)
        form.addRow("录制方式", self.mode)
        form.addRow("录制目标", self._row(self.target, self.choose_region, self.refresh))
        form.addRow("范围", self.selection)
        form.addRow(self.system_audio, self.output_device)
        form.addRow(self.microphone, self.input_device)
        form.addRow("保存位置", self._row(self.directory, self.browse))
        layout = QVBoxLayout(self)
        layout.addWidget(self.settings)
        layout.addLayout(self._row(self.clock, self.meter))
        layout.addLayout(self._row(self.start_button, self.pause_button, self.stop_button))
        layout.addWidget(self.status)
        layout.addLayout(self._row(self.open_directory, self.play, self.copy))

    @staticmethod
    def _row(*widgets):
        row = QHBoxLayout()
        for widget in widgets:
            row.addWidget(widget, 1 if isinstance(widget, (QComboBox, QLineEdit, QProgressBar)) else 0)
        return row

    def showEvent(self, event):
        super().showEvent(event)
        exclude_control_window(int(self.winId()))
        if self.session.state == "idle" and self.output_device.count() == self.input_device.count() == 0:
            self._refresh_devices()

    def _refresh(self):
        self._refresh_targets()
        self._refresh_devices()

    def _refresh_targets(self):
        current = self.target.currentData()
        self.target.blockSignals(True)
        self.target.clear()
        if self.mode.currentIndex() == 0:
            for index, screen in enumerate(QApplication.screens(), 1):
                self.target.addItem(f"显示器 {index} · {screen.name()}", screen.name())
        else:
            for handle, pid, title in list_windows(int(self.winId())):
                self.target.addItem(title, CaptureTarget.for_window(handle, pid, title))
        index = self.target.findData(current) if current is not None else -1
        if index >= 0 or self.mode.currentIndex() == 1:
            self.target.setCurrentIndex(index)
            self.target.setPlaceholderText("请选择要录制的窗口")
        self.target.blockSignals(False)
        self._target_changed()

    def _target_changed(self):
        region_mode = self.mode.currentIndex() == 0
        self.choose_region.setVisible(region_mode)
        if region_mode and self.region and self.region.identity == self.target.currentData():
            self.selection.setText(self.region.label)
        else:
            self.selection.setText("尚未框选区域" if region_mode else self.target.currentText() or "没有可录窗口")
        self._update_controls()

    def _pick_region(self):
        screen = self._screen(self.target.currentData())
        if screen is None:
            self._refresh_targets()
            return
        self.picker = RegionPicker(screen)
        self.picker.selected.connect(lambda bounds: self._set_region(screen.name(), bounds))
        self.picker.dismissed.connect(self._picker_closed)
        self.hide()
        self.picker.show()
        self.picker.raise_()
        self.picker.activateWindow()

    def _set_region(self, screen_name, bounds):
        self.region = CaptureTarget.for_region(screen_name, bounds)
        self._target_changed()

    def _picker_closed(self):
        self.picker.deleteLater()
        self.picker = None
        self.show()
        self.raise_()
        self.activateWindow()

    @staticmethod
    def _screen(name):
        return next((screen for screen in QApplication.screens() if screen.name() == name), None)

    def _refresh_devices(self):
        if self.IS_MAC or not self.engine or self.devices.state() != QProcess.ProcessState.NotRunning:
            return
        self.devices.start(str(self.engine), ["devices"])
        self.device_timeout.start()

    def _devices_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.device_timeout.stop()
            self.status.setText(f"录制引擎启动失败：{self.devices.errorString()}")

    def _devices_finished(self, code, exit_status):
        self.device_timeout.stop()
        text = bytes(self.devices.readAllStandardOutput()).decode("utf-8", errors="replace")
        if code != 0 or exit_status != QProcess.ExitStatus.NormalExit:
            if self.session.state == "idle":
                self.status.setText("无法枚举录制音源，可关闭音源后尝试静音录制")
            return
        entries = [line.split("\t", 2) for line in text.splitlines() if line.count("\t") >= 2]
        for kind, combo in (("output", self.output_device), ("input", self.input_device)):
            selected = combo.currentData() or self.preferences.value(f"audio/{kind}_device", "", type=str)
            combo.blockSignals(True)
            combo.clear()
            for device_kind, identifier, label in entries:
                if device_kind == kind:
                    combo.addItem(label, identifier)
            if selected:
                combo.setCurrentIndex(combo.findData(selected))
                combo.setPlaceholderText("上次设备不可用，请选择")
            if not combo.count():
                combo.setPlaceholderText("没有可用设备")
            combo.blockSignals(False)
        self._update_controls()

    def _browse(self):
        chosen = QFileDialog.getExistingDirectory(self, "选择录制保存目录", self.directory.text())
        if chosen:
            self.directory.setText(chosen)

    def _chosen_target(self):
        selected = self.target.currentData()
        if self.mode.currentIndex() == 1:
            return selected
        if self.region and self.region.identity == selected:
            return self.region
        return None

    def _start(self):
        target = self._chosen_target()
        if not target or not self._target_available(target):
            self.status.setText("录制目标不可用，请重新选择")
            return
        self.active_target = target
        self._unavailable = False
        output_device = "" if self.IS_MAC else (self.output_device.currentData() if self.system_audio.isChecked() else "")
        input_device = "" if self.IS_MAC else (self.input_device.currentData() if self.microphone.isChecked() else "")
        audio = AudioPlan(output_device, input_device)
        for kind, enabled, device in (("output", self.system_audio.isChecked(), self.output_device.currentData()),
                                      ("input", self.microphone.isChecked(), self.input_device.currentData())):
            self.preferences.setValue(f"audio/{kind}_enabled", enabled)
            self.preferences.setValue(f"audio/{kind}_device", device or "")
        directory = self.directory.text().strip()
        self.preferences.setValue("directory", directory)
        self.preferences.sync()
        self.elapsed = 0.0
        self.resumed_at = None
        self._tick()
        self.session.start(target, audio, directory)

    def _target_available(self, target):
        if target.mode == "window":
            return window_available(int(target.identity), target.coordinates[0])
        screen = self._screen(target.identity)
        if screen is None:
            return False
        geometry, ratio = screen.geometry(), screen.devicePixelRatio()
        return (target.coordinates[2] <= round(geometry.width() * ratio)
                and target.coordinates[3] <= round(geometry.height() * ratio))

    def _pause_or_resume(self):
        if self.session.state == "recording":
            self.session.pause()
        elif self.session.state == "paused" and self._target_available(self.active_target):
            self.session.resume()

    def _tick(self):
        seconds = int(self.elapsed + (monotonic() - self.resumed_at if self.resumed_at is not None else 0))
        minutes, seconds = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        self.clock.setText(f"{hours:02d}:{minutes:02d}:{seconds:02d}")
        if self.active_target and self.session.state in {"recording", "paused"}:
            available = self._target_available(self.active_target)
            if not available and self.session.state == "recording":
                self.session.pause()
            if self._unavailable != (not available):
                self._unavailable = not available
                if not available:
                    self.status.setText("录制目标已隐藏、最小化或断开。恢复目标后可继续，也可停止。")
                else:
                    self.status.setText(STATE_TEXT[self.session.state])
                self._update_controls()

    def _state_changed(self, state):
        if state == "recording":
            self.resumed_at = monotonic()
        elif self.resumed_at is not None:
            self.elapsed += monotonic() - self.resumed_at
            self.resumed_at = None
        if state in {"paused", "finishing", "validating", "idle"}:
            self.meter.setValue(0)
        if state == "idle":
            self.timer.stop()
        elif not self.timer.isActive():
            self.timer.start()
        if state in STATE_TEXT and not (self._unavailable and state == "paused"):
            self.status.setText(STATE_TEXT[state])
        self._tick()
        self._update_controls()

    def _update_controls(self):
        if not hasattr(self, "settings"):
            return
        state = self.session.state
        idle = state == "idle"
        self.settings.setEnabled(idle)
        self.choose_region.setEnabled(self.target.currentIndex() >= 0)
        self.output_device.setEnabled(self.system_audio.isChecked())
        self.input_device.setEnabled(self.microphone.isChecked())
        usable_audio = ((not self.system_audio.isChecked() or self.output_device.currentIndex() >= 0)
                        and (not self.microphone.isChecked() or self.input_device.currentIndex() >= 0))
        self.start_button.setEnabled(bool(idle and self._chosen_target() and usable_audio
                                          and self.directory.text().strip()))
        self.pause_button.setEnabled(state == "recording" or (state == "paused" and not self._unavailable))
        self.pause_button.setText("继续" if state == "paused" else "暂停")
        self.stop_button.setEnabled(state in {"starting", "recording", "pausing", "paused", "resuming"})
        self.play.setEnabled(self.last_file is not None)
        self.copy.setEnabled(self.last_file is not None)

    def _volume(self, level):
        if self.session.state != "recording":
            return
        if 0 <= level < float("inf"):
            self.meter.setValue(round(min(1.0, level) * 100))

    def _saved(self, file):
        self.last_file = Path(file)
        self.status.setText(f"已保存：{self.last_file.name}")
        self._update_controls()
        self.recording_saved.emit(file)

    def _failed(self, error):
        self.status.setText(error)
        self._update_controls()

    def _open_directory(self):
        value = self.directory.text().strip()
        directory = self.last_file.parent if self.last_file else (Path(value) if value else None)
        self._open_path(directory)

    def _open_path(self, path):
        if path is None or not path.exists() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve()))):
            self.status.setText("无法打开本地路径")

    def _copy_path(self):
        if self.last_file:
            QApplication.clipboard().setText(str(self.last_file))
            self.status.setText("已复制成片路径")

    def reject(self):
        if self.session.state == "idle":
            super().reject()
        else:
            self.status.setText("录制仍在进行，请先停止并等待成片校验")

    def closeEvent(self, event):
        if self.session.state != "idle":
            self.status.setText("录制仍在进行，请先停止并等待成片校验")
            event.ignore()
            return
        super().closeEvent(event)
