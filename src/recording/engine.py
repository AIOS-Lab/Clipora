import os
import sys
from array import array
from concurrent.futures import Future
from queue import SimpleQueue
from threading import Thread
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from time import monotonic
from uuid import uuid4

from PyQt6 import QtMultimedia
from PyQt6.QtCore import QObject, QProcess, QTimer, Qt, QUrl, pyqtSignal
from PyQt6.QtMultimedia import (
    QAudioBuffer, QAudioFormat, QMediaCaptureSession, QMediaFormat,
    QMediaPlayer, QMediaRecorder, QVideoFrame, QVideoSink,
)

QAudioBufferInput = getattr(QtMultimedia, "QAudioBufferInput", None)
QVideoFrameInput = getattr(QtMultimedia, "QVideoFrameInput", None)

from .capture import NativeCapture
from .targets import window_available


@dataclass(frozen=True)
class CaptureTarget:
    mode: str
    identity: str
    coordinates: tuple[int, ...]
    label: str

    @classmethod
    def for_window(cls, handle, pid, title):
        return cls("window", str(handle), (pid,), title)

    @classmethod
    def for_region(cls, monitor, bounds):
        return cls("region", monitor, tuple(bounds), f"{monitor} · {bounds[2] - bounds[0]} × {bounds[3] - bounds[1]}")


@dataclass(frozen=True)
class AudioPlan:
    output: str = ""
    microphone: str = ""

    @property
    def enabled(self):
        return bool(self.output or self.microphone)

    @property
    def arguments(self):
        return [self.output, self.microphone]


def available_engine():
    project = Path(__file__).resolve().parents[2]
    bundled = Path(getattr(sys, "_MEIPASS", project))
    candidates = (
        Path(sys.executable).resolve().parent / "recording-engine",
        bundled / "recording-engine",
        project / ".portable_build" / "recording",
    )
    required = ("RecorderHost.exe", "NAudio.Core.dll", "NAudio.Wasapi.dll")
    for folder in candidates:
        if all((folder / name).is_file() for name in required):
            return folder / required[0]
    return None


class MediaValidation(QObject):
    finished = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.player = QMediaPlayer(self)
        self.sink = QVideoSink(self)
        self.player.setVideoSink(self.sink)
        self.player.errorOccurred.connect(lambda _code, message: self._finish(message or "视频解码失败"))
        self.sink.videoFrameChanged.connect(self._frame)
        self.deadline = QTimer(self, singleShot=True, interval=15000)
        self.deadline.timeout.connect(lambda: self._finish("在限时内未能解码视频首尾"))
        self.duration = 0
        self.tail_position = None
        self.active = False

    def start(self, file, expect_audio):
        self.duration = 0
        self.tail_position = None
        self.expect_audio = expect_audio
        self.active = True
        self.deadline.start()
        self.player.setSource(QUrl.fromLocalFile(str(file)))
        if self.active:
            self.player.play()

    def _frame(self, frame):
        if not self.active or not frame.isValid() or self.player.duration() <= 0:
            return
        if self.tail_position is None:
            if self.player.hasAudio() != self.expect_audio:
                self._finish("成片音轨与录制设置不一致")
                return
            if not self.player.isSeekable():
                self._finish("成片无法定位到末尾")
                return
            self.duration = self.player.duration()
            self.tail_position = max(0, self.duration - min(300, self.duration // 3))
            self.player.setPosition(self.tail_position)
            return
        timestamp = frame.startTime() // 1000
        if timestamp < 0:
            timestamp = self.player.position()
        if timestamp >= max(0, self.tail_position - 100):
            self._finish("")

    def _finish(self, error):
        if not self.active:
            return
        self.active = False
        self.deadline.stop()
        self.player.stop()
        self.player.setSource(QUrl())
        self.finished.emit(error)


class AudioCapture(QObject):
    packet = pyqtSignal(bytes)
    failed = pyqtSignal(str)
    PACKET_BYTES = 960 * 2 * 4

    def __init__(self, executable, plan, parent):
        super().__init__(parent)
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._error)
        self.executable, self.plan = executable, plan
        self.buffer = bytearray()
        self.expected = False

    def start(self):
        self.expected = True
        self.buffer.clear()
        if self.process.state() == QProcess.ProcessState.NotRunning:
            self.process.start(str(self.executable), ["audio", *self.plan.arguments])

    def stop(self):
        self.expected = False
        self.buffer.clear()
        if self.process.state() == QProcess.ProcessState.NotRunning:
            self.deleteLater()
        else:
            self.process.finished.connect(self.deleteLater)
            self.process.kill()

    def _read(self):
        chunk = bytes(self.process.readAllStandardOutput())
        if not self.expected:
            return
        self.buffer.extend(chunk)
        while len(self.buffer) >= self.PACKET_BYTES and self.expected:
            packet = bytes(self.buffer[:self.PACKET_BYTES])
            del self.buffer[:self.PACKET_BYTES]
            self.packet.emit(packet)

    def _error(self, error):
        if self.expected and error == QProcess.ProcessError.FailedToStart:
            self.failed.emit(self.process.errorString())

    def _finished(self, code, status):
        diagnostic = bytes(self.process.readAllStandardError()).decode("utf-8", errors="replace").strip()
        if self.expected:
            self.failed.emit(diagnostic or f"音频采集进程已退出（{code}）")


class FrameWorker:
    def __init__(self, target):
        self.target = target
        self.queue = SimpleQueue()
        self.pending = None
        Thread(target=self._run, name="recording-frame", daemon=True).start()

    def submit(self):
        self.pending = Future()
        self.queue.put(self.pending)

    def close(self):
        self.queue.put(None)

    def _run(self):
        capture = None
        try:
            while (request := self.queue.get()) is not None:
                try:
                    if capture is None:
                        capture = NativeCapture(self.target)
                    request.set_result(capture.frame())
                except Exception as error:
                    request.set_exception(error)
        finally:
            if capture is not None:
                capture.close()


class RecordingSession(QObject):
    state_changed = pyqtSignal(str)
    saved = pyqtSignal(str)
    failed = pyqtSignal(str)
    volume_changed = pyqtSignal(float)
    _owner = None

    def __init__(self, executable, parent=None):
        super().__init__(parent)
        self.executable = executable
        self.timer = QTimer(self, interval=40)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self.state = "idle"
        self.duration_ms = 0
        self.worker = self.audio_capture = self.recorder = None

    def start(self, target, audio, directory):
        if self.state != "idle":
            return
        if RecordingSession._owner is not None:
            self.failed.emit("已有录制会话正在运行")
            return
        if QVideoFrameInput is None or (audio.enabled and QAudioBufferInput is None):
            self.failed.emit("录制需要 PyQt6 6.8 或更新版本")
            return
        if audio.enabled and self.executable is None:
            self.failed.emit("未找到便携音频组件")
            return
        try:
            directory = Path(directory).resolve()
            directory.mkdir(exist_ok=True, parents=True)
            stem = f"录屏_{datetime.now():%Y%m%d_%H%M%S}_{uuid4().hex[:10]}"
            self.final = directory / f"{stem}.mp4"
            self.partial = directory / f"{stem}.partial.mp4"
            self.partial.touch(exist_ok=False)
        except OSError as error:
            self.failed.emit(f"无法写入录制目录：{error}")
            return
        RecordingSession._owner = self
        self.audio = audio
        self.target = target
        self.duration_ms = 0
        self.failure = ""
        self.worker = FrameWorker(target)
        self.worker.submit()
        self.pending_since = monotonic()
        self.first_frame_deadline = monotonic() + 8
        self.last_timestamp = -1
        self.skip_pending = False
        self.paused_at = None
        self.audio_time = 0
        self.audio_deadline = 0
        self.timer.start()
        self._set_state("starting")

    def _start_recorder(self, image):
        self.canvas = image.size()
        self.canvas.setWidth(self.canvas.width() & ~1)
        self.canvas.setHeight(self.canvas.height() & ~1)
        if self.canvas.width() > 1920 or self.canvas.height() > 1080:
            self.canvas.scale(1920, 1080, Qt.AspectRatioMode.KeepAspectRatio)
            self.canvas.setWidth(self.canvas.width() & ~1)
            self.canvas.setHeight(self.canvas.height() & ~1)
        self.capture_session = QMediaCaptureSession(self)
        self.video_input = QVideoFrameInput(self.capture_session)
        self.capture_session.setVideoFrameInput(self.video_input)
        self.recorder = QMediaRecorder(self.capture_session)
        self.recorder.errorChanged.connect(self._recorder_error)
        self.capture_session.setRecorder(self.recorder)
        container = QMediaFormat(QMediaFormat.FileFormat.MPEG4)
        container.setVideoCodec(QMediaFormat.VideoCodec.H264)
        if self.audio.enabled:
            container.setAudioCodec(QMediaFormat.AudioCodec.AAC)
            self.audio_format = QAudioFormat()
            self.audio_format.setSampleRate(48000)
            self.audio_format.setChannelCount(2)
            self.audio_format.setSampleFormat(QAudioFormat.SampleFormat.Float)
            self.audio_input = QAudioBufferInput(self.capture_session)
            self.capture_session.setAudioBufferInput(self.audio_input)
            self.recorder.setAudioSampleRate(48000)
            self.recorder.setAudioChannelCount(2)
            self._start_audio()
        self.recorder.setMediaFormat(container)
        self.recorder.setVideoFrameRate(25)
        self.recorder.setVideoResolution(self.canvas)
        self.recorder.setOutputLocation(QUrl.fromLocalFile(str(self.partial)))
        self.started_at = monotonic()
        self.recorder.record()

    def _start_audio(self):
        self.audio_capture = AudioCapture(self.executable, self.audio, self)
        self.audio_capture.packet.connect(self._audio_packet)
        self.audio_capture.failed.connect(self._abort)
        self.audio_capture.start()
        self.audio_deadline = monotonic() + 5

    def _stop_audio(self):
        if self.audio_capture is not None:
            capture, self.audio_capture = self.audio_capture, None
            capture.stop()

    def _audio_packet(self, payload):
        if self.state not in {"starting", "recording"} or self.recorder is None:
            return
        self.audio_deadline = monotonic() + 3
        buffer = QAudioBuffer(payload, self.audio_format, self.audio_time)
        if self.audio_input.sendAudioBuffer(buffer):
            self.audio_time += buffer.duration()
            samples = array("f", payload)
            self.volume_changed.emit(max(abs(value) for value in samples))

    def pause(self):
        if self.state == "recording":
            self.paused_at = monotonic()
            self.recorder.pause()
            self._stop_audio()
            self._set_state("paused")

    def resume(self):
        if self.state == "paused" and not self._window_missing():
            self.started_at += monotonic() - self.paused_at
            self.skip_pending = True
            self.pending_since = monotonic()
            self.recorder.record()
            if self.audio.enabled:
                self._start_audio()
            self._set_state("recording")

    def stop(self):
        if self.state not in {"starting", "recording", "paused"}:
            return
        self._set_state("finishing")
        self._stop_audio()
        self.worker.close()
        self.worker = None
        if self.recorder is not None:
            self.recorder.stop()
        self.finish_by = monotonic() + 20

    def _tick(self):
        if self.state == "finishing":
            if self.recorder is None or self.recorder.recorderState() == QMediaRecorder.RecorderState.StoppedState:
                self._finish_recording()
            elif monotonic() > self.finish_by:
                self._fail("录制引擎封装超时")
            return
        if self.state not in {"starting", "recording"}:
            return
        if self.audio_capture is not None and monotonic() > self.audio_deadline:
            self._abort("录制音源未返回音频数据")
            return
        if self.state == "starting" and monotonic() > self.first_frame_deadline:
            self._abort("录制引擎未收到首帧")
            return
        if not self.worker.pending.done():
            if monotonic() - self.pending_since > 5:
                self._abort("等待录制目标回应超时")
            return
        if self.skip_pending:
            self.skip_pending = False
            self.worker.submit()
            self.pending_since = monotonic()
            return
        try:
            image = self.worker.pending.result()
        except Exception as error:
            if self._window_missing() and self.state == "recording":
                self.pause()
                return
            self._abort(str(error))
            return
        if self.recorder is None:
            self._start_recorder(image)
            if self.state != "starting":
                return
        if self._window_missing():
            if self.state == "recording":
                self.pause()
            else:
                self._abort("所选窗口不可用")
            return
        if image.size() != self.canvas:
            image = image.scaled(self.canvas)
        timestamp = max(self.last_timestamp + 1, int((monotonic() - self.started_at) * 1_000_000))
        frame = QVideoFrame(image)
        frame.setStartTime(timestamp)
        frame.setEndTime(timestamp + 40_000)
        if self.video_input.sendVideoFrame(frame):
            self.last_timestamp = timestamp
            self._set_state("recording")
        self.worker.submit()
        self.pending_since = monotonic()

    def _window_missing(self):
        return self.target.mode == "window" and not window_available(int(self.target.identity), self.target.coordinates[0])

    def _set_state(self, state):
        if state != self.state:
            self.state = state
            self.state_changed.emit(state)

    def _recorder_error(self):
        error = self.recorder.errorString()
        if error:
            self._abort(error)

    def _abort(self, error):
        if self.state in {"idle", "validating"}:
            return
        self.failure = error
        self.stop()

    def _finish_recording(self):
        self.timer.stop()
        if self.recorder is not None:
            self.capture_session.deleteLater()
            self.recorder = None
        if self.failure or self.last_timestamp < 0:
            self._fail(self.failure or "录制未收到有效视频帧")
            return
        self._set_state("validating")
        self.validator = MediaValidation(self)
        self.validator.finished.connect(self._publish)
        self.validator.start(self.partial, self.audio.enabled)

    def _publish(self, error):
        self.duration_ms = self.validator.duration
        self.validator.deleteLater()
        if error:
            self._fail(f"成片校验失败：{error}")
            return
        try:
            os.rename(self.partial, self.final)
        except OSError as exc:
            self._fail(f"无法提交成片：{exc}")
            return
        RecordingSession._owner = None
        self._set_state("idle")
        self.saved.emit(str(self.final))

    def _fail(self, error):
        self.timer.stop()
        if self.recorder is not None:
            self.capture_session.deleteLater()
            self.recorder = None
        try:
            if self.partial.stat().st_size:
                error += f"\n待恢复文件：{self.partial}"
            else:
                self.partial.unlink(missing_ok=True)
        except FileNotFoundError:
            pass
        except OSError:
            error += f"\n临时文件：{self.partial}"
        RecordingSession._owner = None
        self._set_state("idle")
        self.failed.emit(error)
