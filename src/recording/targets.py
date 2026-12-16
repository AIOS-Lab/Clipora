import ctypes
import math
import sys
from ctypes import wintypes

from PyQt6.QtCore import QRect, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QWidget


def physical_region(rectangle, scale, width, height):
    left = max(0, math.ceil(rectangle.x() * scale / 2) * 2)
    top = max(0, math.ceil(rectangle.y() * scale / 2) * 2)
    right = min(width, math.floor((rectangle.x() + rectangle.width()) * scale)) & ~1
    bottom = min(height, math.floor((rectangle.y() + rectangle.height()) * scale)) & ~1
    if right - left < 16 or bottom - top < 16:
        return None
    return left, top, right, bottom


if hasattr(ctypes, "WinDLL"):
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    dwmapi = ctypes.WinDLL("dwmapi")
    enum_callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [enum_callback, wintypes.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
else:
    user32 = None


def window_pid(handle):
    pid = wintypes.DWORD()
    if user32:
        user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
    return pid.value


def _visible_window(handle):
    if not user32.IsWindowVisible(handle) or user32.IsIconic(handle):
        return False
    cloaked = wintypes.DWORD()
    dwmapi.DwmGetWindowAttribute(handle, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
    return not cloaked.value


def _mac_window_map() -> dict[int, int]:
    from Quartz import (
        CGWindowListCopyWindowInfo,
        kCGNullWindowID,
        kCGWindowListExcludeDesktopElements,
        kCGWindowListOptionOnScreenOnly,
    )

    entries = CGWindowListCopyWindowInfo(
        kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements, kCGNullWindowID
    ) or []
    window_map = {}
    for entry in entries:
        wid = entry.get("kCGWindowNumber")
        owner = entry.get("kCGWindowOwnerPID")
        if wid is not None and owner is not None:
            window_map[int(wid)] = int(owner)
    return window_map


def _mac_list_windows(exclude) -> list[tuple[int, int, str]]:
    from Quartz import (
        CGWindowListCopyWindowInfo,
        kCGNullWindowID,
        kCGWindowListExcludeDesktopElements,
        kCGWindowListOptionOnScreenOnly,
    )

    entries = CGWindowListCopyWindowInfo(
        kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements, kCGNullWindowID
    ) or []
    windows = []
    for entry in entries:
        wid = entry.get("kCGWindowNumber")
        owner = entry.get("kCGWindowOwnerPID")
        title = entry.get("kCGWindowName") or entry.get("kCGWindowOwnerName") or ""
        if wid is None or owner is None or str(wid) == str(exclude):
            continue
        windows.append((int(wid), int(owner), title))
    return sorted(windows, key=lambda row: row[2].casefold())


def window_available(handle, pid):
    if sys.platform == "darwin":
        try:
            return _mac_window_map().get(int(handle)) == int(pid)
        except Exception:
            return False
    return user32 is not None and window_pid(handle) == pid and _visible_window(handle)


def list_windows(exclude):
    if sys.platform == "darwin":
        return _mac_list_windows(exclude)
    if not user32:
        return []
    windows = []

    @enum_callback
    def visit(handle, _data):
        if handle != exclude and _visible_window(handle):
            text = ctypes.create_unicode_buffer(user32.GetWindowTextLengthW(handle) + 1)
            if user32.GetWindowTextW(handle, text, len(text)) and (pid := window_pid(handle)):
                windows.append((handle, pid, text.value))
        return True

    user32.EnumWindows(visit, 0)
    return sorted(windows, key=lambda row: row[2].casefold())


def exclude_control_window(handle):
    if sys.platform != "darwin" and user32:
        user32.SetWindowDisplayAffinity(handle, 0x11)


class RegionPicker(QWidget):
    selected = pyqtSignal(object)
    dismissed = pyqtSignal()

    def __init__(self, screen):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.screen_name = screen.name()
        self.start = None
        self.selection = QRect()
        self.winId()
        self.windowHandle().setScreen(screen)
        self.setGeometry(screen.geometry())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 100))
        if self.selection.isValid():
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
            painter.fillRect(self.selection, Qt.GlobalColor.transparent)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            painter.setPen(QPen(QColor("#39a4ff"), 2))
            painter.drawRect(self.selection)
        else:
            painter.setPen(Qt.GlobalColor.white)
            painter.drawText(self.rect().adjusted(0, 30, 0, 0), Qt.AlignmentFlag.AlignHCenter,
                             "拖动框选录制区域，Esc 取消")

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.start = event.position().toPoint()

    def mouseMoveEvent(self, event):
        if self.start is not None:
            self.selection = QRect(self.start, event.position().toPoint()).normalized().intersected(self.rect())
            self.update()

    def mouseReleaseEvent(self, event):
        if self.start is None or event.button() != Qt.MouseButton.LeftButton:
            return
        ratio = self.devicePixelRatioF()
        selection = QRect(self.start, event.position().toPoint()).normalized().intersected(self.rect())
        bounds = physical_region(selection, ratio, round(self.width() * ratio), round(self.height() * ratio))
        self.start = None
        if bounds:
            self.selected.emit(bounds)
            self.close()
        else:
            self.selection = QRect()
            self.update()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        self.dismissed.emit()
        event.accept()
