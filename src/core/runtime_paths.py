import os
import sys
from pathlib import Path

from PyQt6.QtCore import QStandardPaths


APP_FOLDER_NAME = "WinClipboardAIEnhancer"
PORTABLE_MARKER_FILE = "portable_mode.flag"
PORTABLE_DATA_DIRNAME = "data"
LEGACY_SOURCE_RUNTIME_NAMES = ("pythonw", "python")


def get_app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def is_portable_mode() -> bool:
    if os.environ.get("WIN_CLIPBOARD_AI_PORTABLE", "").strip() == "1":
        return True
    return (get_app_root() / PORTABLE_MARKER_FILE).exists()


def get_data_root() -> Path:
    if is_portable_mode():
        path = get_app_root() / PORTABLE_DATA_DIRNAME
        path.mkdir(parents=True, exist_ok=True)
        return path

    base_dir = QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.AppDataLocation
    )
    if base_dir:
        path = _resolve_non_portable_data_root(Path(base_dir))
        path.mkdir(parents=True, exist_ok=True)
        return path

    fallback = Path.home() / ".win_clipboard_ai_enhancer"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def _resolve_non_portable_data_root(base_dir: Path) -> Path:
    path = base_dir
    if path.name.lower() != APP_FOLDER_NAME.lower():
        path = path / APP_FOLDER_NAME

    legacy_path = _existing_legacy_source_data_root(path)
    if legacy_path is not None:
        return legacy_path
    return path


def _existing_legacy_source_data_root(candidate_path: Path) -> Path | None:
    """让 python.exe 源码运行复用 pythonw.exe 已有历史库，避免历史分裂。"""
    parent = candidate_path.parent
    if parent.name.lower() not in LEGACY_SOURCE_RUNTIME_NAMES:
        return None
    if candidate_path.name.lower() != APP_FOLDER_NAME.lower():
        return None

    current_db = candidate_path / "clipboard.db"
    current_size = current_db.stat().st_size if current_db.exists() else 0

    for runtime_name in LEGACY_SOURCE_RUNTIME_NAMES:
        sibling = parent.parent / runtime_name / APP_FOLDER_NAME
        if sibling == candidate_path:
            continue
        sibling_db = sibling / "clipboard.db"
        sibling_size = sibling_db.stat().st_size if sibling_db.exists() else 0
        if sibling_size > 4096 and (current_size <= 4096 or sibling_size > current_size * 4):
            return sibling
    return None


def get_settings_path() -> Path:
    return get_data_root() / "settings.ini"


def get_database_path() -> Path:
    return get_data_root() / "clipboard.db"


def get_assets_dir() -> Path:
    path = get_data_root() / "assets"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_thumbs_dir() -> Path:
    path = get_data_root() / "thumbs"
    path.mkdir(parents=True, exist_ok=True)
    return path
