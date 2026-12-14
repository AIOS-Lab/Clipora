import ctypes as ct
from ctypes import wintypes as wt

from PyQt6.QtGui import QImage

from .targets import user32, window_available


class MonitorInfo(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("bounds", wt.RECT), ("work", wt.RECT),
                ("flags", wt.DWORD), ("name", wt.WCHAR * 32)]


class BitmapHeader(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("width", wt.LONG), ("height", wt.LONG),
                ("planes", wt.WORD), ("bits", wt.WORD), ("compression", wt.DWORD),
                ("image_size", wt.DWORD), ("x_density", wt.LONG), ("y_density", wt.LONG),
                ("colors", wt.DWORD), ("important", wt.DWORD)]


if user32:
    gdi = ct.WinDLL("gdi32", use_last_error=True)
    monitor_callback = ct.WINFUNCTYPE(wt.BOOL, wt.HANDLE, wt.HDC, ct.POINTER(wt.RECT), wt.LPARAM)
    user32.EnumDisplayMonitors.argtypes = [wt.HDC, ct.POINTER(wt.RECT), monitor_callback, wt.LPARAM]
    user32.GetMonitorInfoW.argtypes = [wt.HANDLE, ct.POINTER(MonitorInfo)]
    user32.GetWindowRect.argtypes = [wt.HWND, ct.POINTER(wt.RECT)]
    user32.GetDC.argtypes = [wt.HWND]
    user32.GetDC.restype = wt.HDC
    user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
    user32.PrintWindow.argtypes = [wt.HWND, wt.HDC, wt.UINT]
    gdi.CreateCompatibleDC.argtypes = [wt.HDC]
    gdi.CreateCompatibleDC.restype = wt.HDC
    gdi.DeleteDC.argtypes = [wt.HDC]
    gdi.DeleteObject.argtypes = [wt.HANDLE]
    gdi.SelectObject.argtypes = [wt.HDC, wt.HANDLE]
    gdi.SelectObject.restype = wt.HANDLE
    gdi.CreateDIBSection.argtypes = [wt.HDC, ct.POINTER(BitmapHeader), wt.UINT,
                                   ct.POINTER(ct.c_void_p), wt.HANDLE, wt.DWORD]
    gdi.CreateDIBSection.restype = wt.HANDLE
    gdi.BitBlt.argtypes = [wt.HDC, ct.c_int, ct.c_int, ct.c_int, ct.c_int,
                          wt.HDC, ct.c_int, ct.c_int, wt.DWORD]


def monitor_bounds(name):
    result = []

    @monitor_callback
    def visit(handle, _dc, _rect, _data):
        info = MonitorInfo(size=ct.sizeof(MonitorInfo))
        if user32.GetMonitorInfoW(handle, ct.byref(info)) and info.name == name:
            result.append(info.bounds)
        return True

    user32.EnumDisplayMonitors(None, None, visit, 0)
    return result[0] if result else None


class NativeCapture:
    def __init__(self, target):
        if not user32:
            raise RuntimeError("屏幕录制需要 Windows")
        self.target = target
        self.handle = int(target.identity) if target.mode == "window" else None
        self.dc = self.memory = self.bitmap = self.original = None
        self.pixels = ct.c_void_p()
        self.size = None
        try:
            self.bounds = self._bounds()
            self.dc = user32.GetDC(None)
            self.memory = gdi.CreateCompatibleDC(self.dc) if self.dc else None
            if not self.memory:
                raise RuntimeError("无法创建画面采集缓冲区")
            self._resize(self.bounds[2:])
        except Exception:
            self.close()
            raise

    def _bounds(self):
        if self.handle is not None:
            rect = wt.RECT()
            if not window_available(self.handle, self.target.coordinates[0]) or not user32.GetWindowRect(self.handle, ct.byref(rect)):
                raise RuntimeError("所选窗口不可用")
            return 0, 0, rect.right - rect.left, rect.bottom - rect.top
        monitor = monitor_bounds(self.target.identity)
        x, y, right, bottom = self.target.coordinates
        if monitor is None or right > monitor.right - monitor.left or bottom > monitor.bottom - monitor.top:
            raise RuntimeError("所选显示器或区域不可用")
        return monitor.left + x, monitor.top + y, right - x, bottom - y

    def _resize(self, size):
        if size == self.size:
            return
        if self.bitmap:
            gdi.SelectObject(self.memory, self.original)
            gdi.DeleteObject(self.bitmap)
            self.bitmap = None
        width, height = size
        if width < 16 or height < 16:
            raise RuntimeError("录制范围过小")
        header = BitmapHeader(size=ct.sizeof(BitmapHeader), width=width, height=-height, planes=1, bits=32)
        self.bitmap = gdi.CreateDIBSection(self.memory, ct.byref(header), 0, ct.byref(self.pixels), None, 0)
        if not self.bitmap:
            raise RuntimeError("无法分配画面采集缓冲区")
        self.original = gdi.SelectObject(self.memory, self.bitmap)
        self.size = size

    def frame(self):
        current = self._bounds()
        if self.handle is None and current != self.bounds:
            raise RuntimeError("显示器布局已改变，录制区域不再有效")
        x, y, width, height = current
        self._resize((width, height))
        if self.handle is None:
            success = gdi.BitBlt(self.memory, 0, 0, width, height, self.dc, x, y, 0x40CC0020)
        else:
            success = user32.PrintWindow(self.handle, self.memory, 2)
        if not success:
            raise RuntimeError("无法读取所选目标的画面")
        if not gdi.GdiFlush():
            raise RuntimeError('画面采集缓冲区同步失败')
        return QImage(self.pixels.value, width, height, width * 4, QImage.Format.Format_RGB32).copy()

    def close(self):
        if self.bitmap:
            gdi.SelectObject(self.memory, self.original)
            gdi.DeleteObject(self.bitmap)
            self.bitmap = None
        if self.memory:
            gdi.DeleteDC(self.memory)
            self.memory = None
        if self.dc:
            user32.ReleaseDC(None, self.dc)
            self.dc = None
