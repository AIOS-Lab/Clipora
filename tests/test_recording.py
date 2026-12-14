import os
import sys
from pathlib import Path

import pytest
from PyQt6.QtCore import QRect, Qt
from PyQt6.QtWidgets import QApplication


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_dialog_is_nonmodal_and_defaults_to_silence(app, tmp_path, monkeypatch):
    from recording import RecordingDialog
    from recording import dialog

    monkeypatch.setattr(dialog, "preferences_path", lambda: tmp_path / "recording.ini")
    window = RecordingDialog()
    assert window.windowModality() == Qt.WindowModality.NonModal
    assert window.recording_saved.signal.endswith("recording_saved(QString)")
    assert not window.system_audio.isChecked()
    assert not window.microphone.isChecked()
    assert not window.start_button.isEnabled()
    window.close()


def test_region_uses_local_physical_even_coordinates():
    from recording.targets import physical_region

    assert physical_region(QRect(11, 19, 102, 99), 1.5, 1920, 1080) == (18, 30, 168, 176)
    assert physical_region(QRect(0, 0, 1, 1), 1, 1920, 1080) is None
    assert physical_region(QRect(1200, 700, 200, 200), 1.5, 1920, 1080) == (1800, 1050, 1920, 1080)


def test_audio_plan_carries_only_explicit_devices():
    from recording.engine import AudioPlan

    assert AudioPlan().arguments == ["", ""]
    assert AudioPlan("output", "mic").arguments == ["output", "mic"]


def test_window_capture_fails_for_unowned_handle():
    from recording.capture import NativeCapture
    from recording.engine import CaptureTarget

    with pytest.raises(RuntimeError, match="窗口"):
        NativeCapture(CaptureTarget.for_window(123, 456, "合成窗口"))


def test_invalid_output_is_never_published(app, tmp_path):
    from recording.engine import MediaValidation

    candidate = tmp_path / "broken.partial.mp4"
    candidate.write_bytes(b"not an mp4")
    validator = MediaValidation()
    results = []
    validator.finished.connect(results.append)
    validator.start(candidate, False)
    spin(app, lambda: results)
    assert results[0]
    assert candidate.exists()


def spin(app, predicate, timeout=12):
    import time

    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    assert predicate(), "录制操作超时"


@pytest.mark.skipif(os.environ.get("RECORDING_LIVE_TEST") != "1", reason="需显式启用 Windows 合成窗口录制")
def test_records_moving_synthetic_window_and_excludes_pause(app, tmp_path):
    from PyQt6.QtWidgets import QWidget

    from recording.engine import AudioPlan, CaptureTarget, RecordingSession, available_engine

    window = QWidget()
    window.setWindowTitle("合成录屏验证")
    window.setStyleSheet("background: #024bca")
    window.resize(320, 240)
    window.move(130, 150)
    window.show()
    app.processEvents()
    session = RecordingSession(available_engine())
    states, saved, errors = [], [], []
    session.state_changed.connect(states.append)
    session.saved.connect(saved.append)
    session.failed.connect(errors.append)
    try:
        session.start(CaptureTarget.for_window(int(window.winId()), os.getpid(), window.windowTitle()), AudioPlan(), tmp_path)
        spin(app, lambda: "recording" in states or errors)
        assert not errors, errors
        hold(app, 0.8)
        session.pause()
        spin(app, lambda: "paused" in states or errors)
        assert not errors, errors
        window.move(460, 270)
        window.setStyleSheet("background: #ab3404")
        hold(app, 3.0)
        session.resume()
        spin(app, lambda: states.count("recording") == 2 or errors)
        assert not errors, errors
        hold(app, 0.8)
        session.stop()
        spin(app, lambda: saved or errors, timeout=30)
        assert not errors, errors
        assert len(saved) == 1
        assert Path(saved[0]).parent == tmp_path.resolve()
        assert Path(saved[0]).stat().st_size > 1000
        assert not list(tmp_path.glob("*.partial.mp4"))
        assert 1000 <= session.duration_ms < 4000
        colors = video_colors(app, saved[0])
        assert any(blue > 120 and red < 45 for red, _, blue in colors), colors
        assert any(red > 110 and blue < 45 for red, _, blue in colors), colors
    finally:
        session.stop()
        window.close()


def hold(app, seconds):
    import time

    until = time.monotonic() + seconds
    spin(app, lambda: time.monotonic() >= until, seconds + 1)


def video_colors(app, path):
    from PyQt6.QtCore import QUrl
    from PyQt6.QtMultimedia import QMediaPlayer, QVideoSink

    player = QMediaPlayer()
    sink = QVideoSink()
    colors = []

    def frame_changed(frame):
        image = frame.toImage()
        if not image.isNull():
            color = image.pixelColor(image.width() // 2, image.height() // 2)
            colors.append((color.red(), color.green(), color.blue()))

    sink.videoFrameChanged.connect(frame_changed)
    player.setVideoSink(sink)
    player.setSource(QUrl.fromLocalFile(str(path)))
    player.play()
    spin(app, lambda: player.mediaStatus() in {player.MediaStatus.EndOfMedia, player.MediaStatus.InvalidMedia})
    player.stop()
    return colors


@pytest.mark.skipif(os.environ.get("RECORDING_LIVE_TEST") != "1", reason="需显式启用 Windows 合成窗口录制")
def test_fixed_region_records_only_synthetic_pixels(app, tmp_path):
    from PyQt6.QtWidgets import QWidget
    from recording.engine import AudioPlan, CaptureTarget, RecordingSession

    screen = app.primaryScreen()
    origin = screen.geometry().topLeft()
    window = QWidget(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
    window.setStyleSheet("background: #0ec34c")
    window.move(origin.x() + 100, origin.y() + 100)
    window.resize(240, 200)
    window.show()
    window.raise_()
    app.processEvents()
    hold(app, 0.25)
    ratio = screen.devicePixelRatio()
    bounds = tuple(round(value * ratio) & ~1 for value in (140, 140, 300, 260))
    session = RecordingSession(None)
    saved, errors = [], []
    session.saved.connect(saved.append)
    session.failed.connect(errors.append)
    try:
        session.start(CaptureTarget.for_region(screen.name(), bounds), AudioPlan(), tmp_path)
        spin(app, lambda: session.state == "recording" or errors)
        assert not errors, errors
        hold(app, 0.75)
        session.stop()
        spin(app, lambda: saved or errors, timeout=30)
        assert not errors, errors
        colors = video_colors(app, saved[0])
        assert colors and all(green > 140 and red < 50 for red, green, _ in colors), colors
    finally:
        session.stop()
        window.close()


@pytest.mark.skipif(os.environ.get("RECORDING_LIVE_TEST") != "1", reason="需 Windows 媒体编码器")
@pytest.mark.parametrize('mode', ['window', 'region'])
@pytest.mark.parametrize('system,microphone', [(False, False), (True, False), (False, True), (True, True)])
def test_synthetic_pcm_creates_aac_track(app, tmp_path, monkeypatch, mode, system, microphone):
    import math
    from array import array

    from PyQt6.QtCore import QObject, QTimer, pyqtSignal
    from PyQt6.QtWidgets import QWidget
    from recording import engine

    class SyntheticAudio(QObject):
        packet = pyqtSignal(bytes)
        failed = pyqtSignal(str)

        def __init__(self, executable, plan, parent):
            super().__init__(parent)
            self.phase = 0
            self.tones = [freq for device, freq in zip(plan.arguments, (440, 880)) if device]
            self.timer = QTimer(self, interval=20)
            self.timer.timeout.connect(self.emit_packet)

        def start(self):
            self.timer.start()

        def emit_packet(self):
            samples = array("f")
            for index in range(self.phase, self.phase + 960):
                sample = 0.25 * sum(math.sin(math.tau * freq * index / 48000) for freq in self.tones)
                samples.extend((sample, sample))
            self.phase += 960
            self.packet.emit(samples.tobytes())

        def stop(self):
            self.timer.stop()

    monkeypatch.setattr(engine, "AudioCapture", SyntheticAudio)
    screen = app.primaryScreen()
    origin = screen.geometry().topLeft()
    window = QWidget(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
    window.move(origin.x() + 100, origin.y() + 100)
    window.resize(240, 180)
    window.setStyleSheet("background: #3e7ea8")
    window.show()
    app.processEvents()
    session = engine.RecordingSession(Path("synthetic"))
    saved, errors, levels = [], [], []
    session.saved.connect(saved.append)
    session.failed.connect(errors.append)
    session.volume_changed.connect(levels.append)
    try:
        hold(app, 0.25)
        if mode == 'region':
            bounds = tuple(round(v * screen.devicePixelRatio()) & ~1 for v in (140, 140, 300, 260))
            target = engine.CaptureTarget.for_region(screen.name(), bounds)
        else:
            target = engine.CaptureTarget.for_window(int(window.winId()), os.getpid(), '合成音频测试')
        plan = engine.AudioPlan('synthetic-system' if system else '', 'synthetic-microphone' if microphone else '')
        session.start(target, plan, tmp_path)
        spin(app, lambda: session.state == "recording" or errors)
        assert not errors, errors
        hold(app, 0.85)
        session.stop()
        spin(app, lambda: saved or errors, timeout=30)
        assert not errors, errors
        assert len(saved) == 1
        colors = video_colors(app, saved[0])
        assert colors and all(abs(r - 62) < 25 and abs(g - 126) < 25 and abs(b - 168) < 25 for r, g, b in colors)
        if not system and not microphone:
            assert not levels and b'soun' not in Path(saved[0]).read_bytes()
            return
        assert levels and max(levels) > (0.3 if system and microphone else 0.2)
        assert Path(saved[0]).stat().st_size > 5_000
        low, high, unused = decoded_tone_strengths(app, saved[0], (440, 880, 1320))
        assert (low > 0.05 if system else low < 0.03)
        assert (high > 0.05 if microphone else high < 0.03)
        assert unused < 0.03
    finally:
        session.stop()
        window.close()


@pytest.mark.skipif(os.environ.get("RECORDING_LIVE_TEST") != "1", reason="需显式启用 Windows 合成窗口录制")
def test_dialog_emits_verified_path_after_window_restore(app, tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QWidget
    from recording import RecordingDialog, dialog

    monkeypatch.setattr(dialog, "preferences_path", lambda: tmp_path / "recording.ini")
    target = QWidget()
    target.setWindowTitle("合成窗口·录制入口验证")
    target.setStyleSheet("background: #628b22")
    target.resize(280, 200)
    target.show()
    window = RecordingDialog()
    window.show()
    window.mode.setCurrentIndex(1)
    window.target.setCurrentIndex(window.target.findText(target.windowTitle()))
    window.directory.setText(str(tmp_path))
    paths = []
    window.recording_saved.connect(paths.append)
    try:
        assert window.start_button.isEnabled()
        window.start_button.click()
        spin(app, lambda: window.session.state == "recording")
        hold(app, 0.4)
        target.showMinimized()
        spin(app, lambda: window.session.state == "paused" and not window.pause_button.isEnabled())
        target.showNormal()
        spin(app, window.pause_button.isEnabled)
        window.pause_button.click()
        hold(app, 0.5)
        window.stop_button.click()
        spin(app, lambda: paths, timeout=30)
        assert len(paths) == 1 and Path(paths[0]).is_file()
    finally:
        window.session.stop()
        window.close()
        target.close()


def decoded_tone_strengths(app, path, frequencies):
    import cmath
    import math
    from array import array

    from PyQt6.QtCore import QUrl
    from PyQt6.QtMultimedia import QAudioBufferOutput, QAudioFormat, QMediaPlayer

    fmt = QAudioFormat()
    fmt.setSampleRate(48000)
    fmt.setChannelCount(2)
    fmt.setSampleFormat(QAudioFormat.SampleFormat.Float)
    player = QMediaPlayer()
    output = QAudioBufferOutput(fmt)
    samples = array("f")

    def collect(buffer):
        if buffer.isValid():
            packet = array("f", buffer.constData().asstring(buffer.byteCount()))
            samples.extend(packet[::2])

    output.audioBufferReceived.connect(collect)
    player.setAudioBufferOutput(output)
    player.setSource(QUrl.fromLocalFile(str(path)))
    player.play()
    spin(app, lambda: player.mediaStatus() == player.MediaStatus.EndOfMedia)
    assert len(samples) >= 12_000
    segment = samples[4800:12000]
    return [2 * abs(sum(value * cmath.exp(1j * math.tau * frequency * index / 48000)
                        for index, value in enumerate(segment))) / len(segment)
            for frequency in frequencies]
