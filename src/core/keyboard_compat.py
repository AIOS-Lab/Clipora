"""跨平台按键与目录打开兼容层。

原 PyPI ``keyboard`` 包在本机 Python 3.14 / macOS 上导入即崩溃，且其全局钩子
与按键注入本就是 Windows 实现。应用实际只用到 ``send`` 与打开目录：

- ``send``：macOS 经 ``core.paste_bridge`` 后置 ``Cmd+V``；其余平台延迟导入真实
  ``keyboard`` 包并沿用原行为。
- ``open_path``：替代 Windows 专属 ``os.startfile``，在各平台用对应系统命令打开目录。
"""

from __future__ import annotations

import os
import subprocess
import sys

__all__ = ["send", "open_path"]


def send(hotkey: str) -> None:
    combo = (hotkey or "").lower().replace(" ", "")
    if sys.platform == "darwin":
        if combo in ("ctrl+v", "command+v", "cmd+v", "meta+v"):
            from core.paste_bridge import post_cmd_v

            post_cmd_v()
        return
    import keyboard

    keyboard.send(hotkey)


def open_path(path: str) -> None:
    """跨平台打开本地目录。"""
    try:
        if sys.platform == "win32":
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.run(["open", str(path)], check=False)
        else:
            subprocess.run(["xdg-open", str(path)], check=False)
    except Exception:
        pass
