import ctypes
import os


ERROR_ALREADY_EXISTS = 183
DEFAULT_MUTEX_NAME = "Local\\WinClipboardAIEnhancer"


class SingleInstanceGuard:
    """使用 Windows 命名 mutex 防止重复启动。"""

    def __init__(self, name: str = DEFAULT_MUTEX_NAME, *, kernel32=None, enabled: bool | None = None):
        self.name = name
        self._kernel32 = kernel32
        self._enabled = os.name == "nt" if enabled is None else enabled
        self._handle = None

    def acquire(self) -> bool:
        if not self._enabled:
            return True
        if self._handle:
            return True

        kernel32 = self._kernel32 or ctypes.windll.kernel32
        handle = kernel32.CreateMutexW(None, False, self.name)
        if not handle:
            raise OSError("无法创建单实例互斥锁")

        if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return False

        self._kernel32 = kernel32
        self._handle = handle
        return True

    def release(self) -> None:
        if not self._handle:
            return
        self._kernel32.CloseHandle(self._handle)
        self._handle = None

    def __enter__(self):
        if not self.acquire():
            raise RuntimeError("已有实例正在运行")
        return self

    def __exit__(self, _exc_type, _exc, _tb):
        self.release()
