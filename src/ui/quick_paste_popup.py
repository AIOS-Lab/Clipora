from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from PyQt6.QtCore import QEvent, QPoint, QSignalBlocker, QSize, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QCursor, QGuiApplication, QImage, QKeyEvent, QPixmap
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core.app_settings import AppSettings


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class _GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", _RECT),
    ]


@dataclass
class _FocusTarget:
    foreground_hwnd: int | None
    focus_hwnd: int | None
    thread_id: int | None


def _get_foreground_window():
    try:
        return ctypes.windll.user32.GetForegroundWindow()
    except Exception:
        return None


def _mac_focus_target() -> _FocusTarget | None:
    try:
        from AppKit import NSWorkspace

        app = NSWorkspace.sharedWorkspace().frontmostApplication()
        if app is None:
            return None
        return _FocusTarget(app, app, None)
    except Exception:
        return None


def _get_focus_target() -> _FocusTarget | None:
    if sys.platform != "win32":
        return _mac_focus_target()
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None

        thread_id = user32.GetWindowThreadProcessId(hwnd, None)
        info = _GUITHREADINFO()
        info.cbSize = ctypes.sizeof(_GUITHREADINFO)
        focus_hwnd = hwnd
        if user32.GetGUIThreadInfo(thread_id, ctypes.byref(info)):
            focus_hwnd = info.hwndFocus or info.hwndCaret or hwnd

        return _FocusTarget(hwnd, focus_hwnd, thread_id)
    except Exception:
        return None


def _restore_focus_target(target: _FocusTarget | None) -> None:
    if not target or not target.foreground_hwnd:
        return

    if sys.platform == "darwin" and not isinstance(target.foreground_hwnd, int):
        try:
            target.foreground_hwnd.activateWithOptions_(0)
        except Exception:
            pass
        return

    try:
        user32 = ctypes.windll.user32
        foreground_hwnd = target.foreground_hwnd
        focus_hwnd = target.focus_hwnd or foreground_hwnd
        current_thread = user32.GetCurrentThreadId()
        target_thread = target.thread_id or user32.GetWindowThreadProcessId(foreground_hwnd, None)
        attached = False

        if target_thread and target_thread != current_thread:
            attached = bool(user32.AttachThreadInput(current_thread, target_thread, True))

        try:
            user32.ShowWindow(foreground_hwnd, 5)
            user32.SetForegroundWindow(foreground_hwnd)
            user32.BringWindowToTop(foreground_hwnd)
            user32.SetFocus(focus_hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(current_thread, target_thread, False)
    except Exception:
        pass


def _send_ctrl_v() -> None:
    if sys.platform == "darwin":
        from core.paste_bridge import post_cmd_v

        post_cmd_v()
        return
    try:
        user32 = ctypes.windll.user32
        keyeventf_keyup = 0x0002
        vk_control = 0x11
        vk_v = 0x56
        user32.keybd_event(vk_control, 0, 0, 0)
        user32.keybd_event(vk_v, 0, 0, 0)
        user32.keybd_event(vk_v, 0, keyeventf_keyup, 0)
        user32.keybd_event(vk_control, 0, keyeventf_keyup, 0)
    except Exception:
        pass


def _caret_screen_pos() -> QPoint | None:
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None

        thread_id = user32.GetWindowThreadProcessId(hwnd, None)
        info = _GUITHREADINFO()
        info.cbSize = ctypes.sizeof(_GUITHREADINFO)
        if not user32.GetGUIThreadInfo(thread_id, ctypes.byref(info)):
            return None

        if not info.hwndCaret:
            return None

        point = wintypes.POINT(info.rcCaret.left, info.rcCaret.bottom)
        if not user32.ClientToScreen(info.hwndCaret, ctypes.byref(point)):
            return None

        return QPoint(point.x, point.y)
    except Exception:
        return None


class PasteRow(QWidget):
    def bind_actions(self, items, index, favorite, pin, item):
        self.index = index
        self.actions = ((favorite, item.get('is_favorite')), (pin, item.get('is_pinned')))
        items.currentRowChanged.connect(self.select_row)
        self.select_row(items.currentRow())

    def select_row(self, current):
        self.selected = current == self.index
        self.show_actions(self.underMouse())

    def show_actions(self, hover):
        for button, marked in self.actions:
            button.setVisible(bool(hover or self.selected or marked))

    def enterEvent(self, event):
        self.show_actions(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.show_actions(False)
        super().leaveEvent(event)


class QuickPastePopup(QWidget):
    """高频粘贴路径：最近内容快速选择并直接粘贴。"""

    ROW_HEIGHT = 56
    MAX_ITEMS = 10
    open_main_requested = pyqtSignal()
    open_settings_requested = pyqtSignal()

    def __init__(self, clipboard_mgr):
        super().__init__()
        self.clipboard_mgr = clipboard_mgr
        self._focus_target: _FocusTarget | None = None
        self._items: list[dict[str, Any]] = []
        self._recent_items: list[dict[str, Any]] = []
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(180)
        self._search_timer.timeout.connect(self._load_items)
        self._checked_item_ids: set[str] = set()
        self._checked_item_cache: dict[str, dict[str, Any]] = {}
        self._checked_item_positions: dict[str, int] = {}
        self._row_checkboxes: dict[int, QCheckBox] = {}
        self._suppress_next_item_paste = False
        self._anchor: QPoint | None = None
        self._paste_target: _FocusTarget | None = None
        self._paste_queue: list[dict[str, Any]] = []
        self._paste_busy = False
        self._paste_timer = QTimer(self)
        self._paste_timer.setSingleShot(True)
        self._paste_timer.timeout.connect(self._send_pending_paste)
        self._paste_interval = QTimer(self)
        self._paste_interval.setSingleShot(True)
        self._paste_interval.timeout.connect(self._continue_paste)
        self._page_offset = 0
        self._visible_capacity = self.MAX_ITEMS
        self._has_next_page = False
        self._updating_category_filter = False
        self._selected_category: dict[str, Any] | None = None
        self._category_tab_buttons: dict[int | str | None, QPushButton] = {}
        self._row_favorite_buttons: dict[int, QPushButton] = {}
        self._row_pin_buttons: dict[int, QPushButton] = {}
        self._app_event_filter_installed = False
        self._image_preview_label: QLabel | None = None

        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumWidth(420)

        self._build_ui()
        self._build_image_preview()
        self.apply_theme(False)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)

        self.container = QWidget()
        self.container.setObjectName("quickPasteContainer")
        layout = QVBoxLayout(self.container)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.setSpacing(6)
        self.container.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索剪贴板")
        self.search_edit.setAccessibleName("搜索剪贴板")
        self.search_edit.setMinimumHeight(38)
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._on_search_text_changed)
        self.search_edit.installEventFilter(self)
        self.search_box = QWidget()
        self.search_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        search_layout = QHBoxLayout(self.search_box)
        search_layout.setContentsMargins(0, 0, 0, 0)
        search_layout.setSpacing(6)
        search_layout.addWidget(self.search_edit, 1)

        self.global_search_check = QCheckBox("全局")
        self.global_search_check.setToolTip("开启后搜索全部历史，不受当前分类或常用标签限制")
        self.global_search_check.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.global_search_check.stateChanged.connect(lambda _state: self._on_search_scope_changed())
        search_layout.addWidget(self.global_search_check)
        self.open_main_button = self._action_button("主界面", self._open_main)
        self.open_settings_button = self._action_button("设置", self._open_settings)
        search_layout.addWidget(self.open_main_button)
        search_layout.addWidget(self.open_settings_button)
        layout.addWidget(self.search_box)

        self.category_tabs_area = QScrollArea()
        self.category_tabs_area.setWidgetResizable(True)
        self.category_tabs_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.category_tabs_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.category_tabs_area.setFrameShape(QScrollArea.Shape.NoFrame)
        self.category_tabs_area.setFixedHeight(34)
        self.category_tabs_area.viewport().installEventFilter(self)
        self.category_tabs_area.setStyleSheet('QScrollArea, QWidget#categoryStrip, QWidget#qt_scrollarea_viewport {background:transparent;border:none;}')

        self.category_tabs_widget = QWidget()
        self.category_tabs_widget.setObjectName('categoryStrip')
        self.category_tabs_layout = QHBoxLayout(self.category_tabs_widget)
        self.category_tabs_layout.setContentsMargins(0, 0, 0, 0)
        self.category_tabs_layout.setSpacing(6)
        self.category_tabs_layout.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.category_tabs_area.setWidget(self.category_tabs_widget)
        layout.addWidget(self.category_tabs_area)

        self.status_widget = QWidget()
        self.status_widget.setFixedHeight(26)
        status = QHBoxLayout(self.status_widget)
        status.setContentsMargins(3, 0, 0, 0)
        self.title_label = QLabel("剪贴板历史")
        self.title_label.setProperty("role", "muted")
        status.addWidget(self.title_label, 1)
        self.back_to_all_button = self._action_button("返回全部", self._return_to_all_categories)
        self.back_to_all_button.setToolTip("回到全部剪贴板历史")
        self.back_to_all_button.hide()
        status.addWidget(self.back_to_all_button)
        layout.addWidget(self.status_widget)

        self.list_widget = QListWidget()
        self.list_widget.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list_widget.setUniformItemSizes(True)
        self.list_widget.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.list_widget.itemClicked.connect(self._paste_list_item)
        self.list_widget.installEventFilter(self)
        self.list_widget.viewport().installEventFilter(self)
        layout.addWidget(self.list_widget)

        self.footer_widget = QWidget()
        self.footer_widget.setObjectName("quickPasteFooter")
        self.footer_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        footer = QHBoxLayout()
        footer.setContentsMargins(2, 6, 2, 0)
        footer.setSpacing(6)

        self._shortcut_hint = "数字粘贴  Ctrl+数字多选  Tab 搜索"
        self.hint_label = QLabel(self._shortcut_hint)
        self.hint_label.setProperty("role", "muted")
        self.hint_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.hint_label.setToolTip("数字键直接粘贴，Ctrl+数字或空格勾选，Enter 粘贴，Tab 搜索")
        footer.addWidget(self.hint_label, 1)

        self.keep_open_button = self._action_button("固定")
        self.keep_open_button.setCheckable(True)
        self.keep_open_button.setAccessibleName("固定浮层以连续粘贴")
        self.keep_open_button.toggled.connect(self._update_keep_open_button)
        self._update_keep_open_button()
        footer.addWidget(self.keep_open_button)

        self.paste_checked_button = self._action_button("粘贴选中", self._paste_checked_items)
        self.paste_checked_button.setProperty("role", "primary")
        self.paste_checked_button.setEnabled(False)
        footer.addWidget(self.paste_checked_button)
        self.footer_widget.setLayout(footer)
        layout.addWidget(self.footer_widget)

        outer.addWidget(self.container, 0, Qt.AlignmentFlag.AlignTop)

    def apply_theme(self, dark: bool) -> None:
        background, surface, text, muted, border, hover, selected, accent_text = (
            ("#191c20", "#22262b", "#f0f3f4", "#aab5b7", "#384147", "#30383b", "#203d35", "#8fe4c8")
            if dark else
            ("#f4f5f6", "#ffffff", "#1b2528", "#526267", "#d9e0e1", "#eaf0ef", "#e1f2eb", "#087c60")
        )
        accent = "#087c60"
        self.container.setStyleSheet(f"""
            #quickPasteContainer {{
                background: {background}; border: 0.5px solid {border}; border-radius: 10px;
            }}
            QLabel, QCheckBox {{ color: {text}; background: transparent; border: none; }}
            QLabel[role="muted"] {{ color: {muted}; font-size: 12px; }}
            QLabel[role="cardTitle"] {{ font-size: 12px; font-weight: 400; }}
            QLabel[role="shortcut"] {{
                color: {muted}; background: {hover}; border-radius: 6px; font-weight: 600;
            }}
            QLabel[role="textIcon"], QLabel[role="imageThumb"] {{
                background: {selected}; color: {accent_text}; border-radius: 6px; font-weight: 600;
            }}
            QListWidget {{ background: transparent; color: {muted}; border: none; outline: none; }}
            QListWidget::item {{
                background: {surface}; border: 0; border-bottom: 0.5px solid {border};
                margin-bottom: 0px;
            }}
            QListWidget::item:hover {{ background: {hover}; }}
            QListWidget::item:selected {{ background: {selected}; border-color: {accent}; color: {text}; }}
            QLineEdit {{
                background: {surface}; color: {text}; placeholder-text-color: {muted};
                border: 0.5px solid {border}; border-radius: 6px; padding: 0 11px;
                font-size: 12px; selection-background-color: {accent}; selection-color: white;
            }}
            QLineEdit:focus {{ border-color: {accent}; }}
            QPushButton {{
                background: {surface}; color: {text}; border: 0.5px solid {border};
                border-radius: 6px; padding: 4px 8px;
            }}
            QPushButton:hover {{ background: {hover}; border-color: {accent}; }}
            QPushButton:checked {{ background: {selected}; color: {accent_text}; border-color: {accent}; }}
            QPushButton[role="categoryTab"] {{ background:transparent; color:{muted}; border:0; border-bottom:2px solid transparent; border-radius:0; padding:4px 9px; font-size:12px; }}
            QPushButton[role="categoryTab"]:checked {{ color:{accent_text}; border-bottom-color:{accent_text}; }}
            QPushButton[role="categoryTab"]:hover {{ background:{hover}; }}
            QPushButton[role="quickAction"] {{ padding: 3px 0; }}
            QPushButton[role="primary"] {{ background: {accent}; color: white; font-weight: 600; }}
            QPushButton[role="primary"]:hover {{ background: #09674f; }}
            QPushButton[role="primary"]:disabled {{ background: {hover}; color: {muted}; border-color: {border}; }}
            QCheckBox {{ spacing: 4px; }}
            QCheckBox::indicator {{ width: 13px; height: 13px; border-radius: 4px; }}
            QCheckBox::indicator:unchecked {{ background: {surface}; border: 0.5px solid {muted}; }}
            QCheckBox::indicator:checked {{ background: {accent}; border: 0.5px solid {accent_text}; }}
            #quickPasteFooter {{ border-top: 0.5px solid {border}; }}
        """)
        self._image_preview_label.setStyleSheet(
            f"background: {surface}; border: 0.5px solid {accent}; border-radius: 6px; padding: 8px;"
        )

    def _action_button(self, text: str, callback=None) -> QPushButton:
        button = QPushButton(text)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        if callback is not None:
            button.clicked.connect(callback)
        return button

    def _update_keep_open_button(self) -> None:
        fixed = self.keep_open_button.isChecked()
        self.keep_open_button.setText("已固定" if fixed else "固定")
        self.keep_open_button.setToolTip("点击取消固定" if fixed else "固定浮层，连续粘贴")

    def _open_main(self) -> None:
        self._finish_paste()
        self.hide()
        self.open_main_requested.emit()

    def _open_settings(self) -> None:
        self._finish_paste()
        self.hide()
        self.open_settings_requested.emit()

    def show_near_caret(self) -> None:
        if self.isVisible():
            self.hide()
            return
        if self._paste_busy:
            return
        self._focus_target = _get_focus_target()
        self._anchor = _caret_screen_pos() or QCursor.pos()
        self.hint_label.setText(self._shortcut_hint)
        self._page_offset = 0
        self._clear_checked_items()
        with QSignalBlocker(self.search_edit):
            self.search_edit.clear()
        self._load_categories()
        self._load_items()
        self._position_near_caret()
        self._install_app_event_filter()
        self.show()
        self.activateWindow()
        self.raise_()
        self._focus_quick_keys()

    def showEvent(self, event):
        super().showEvent(event)
        self.list_widget.doItemsLayout()

    def _focus_quick_keys(self) -> None:
        self.list_widget.setFocus(Qt.FocusReason.ShortcutFocusReason)
        if self._items and self.list_widget.currentRow() < 0:
            self.list_widget.setCurrentRow(0)

    def _focus_search(self) -> None:
        self.search_edit.setFocus(Qt.FocusReason.TabFocusReason)
        self.search_edit.selectAll()

    def _read_history_page(self, *, reuse_recent: bool) -> list[dict[str, Any]]:
        store = getattr(self.clipboard_mgr, "store", None)
        query = self.search_edit.text().strip()
        category_id = self._selected_category_id()
        common_only = self._selected_common_only()
        limit = self._visible_capacity + 1
        if store is not None and not query and not common_only:
            if not reuse_recent:
                configured_limit = AppSettings.settings().value("quick_paste/recent_limit", 100)
                try:
                    recent_limit = max(50, min(100, int(configured_limit)))
                except (TypeError, ValueError):
                    recent_limit = 100
                self._recent_items = store.list_recent_summaries(recent_limit, category_id=category_id)
            return self._recent_items[self._page_offset : self._page_offset + limit]

        filters = dict(query=query, limit=limit, offset=self._page_offset,
                       category_id=category_id, common_only=common_only)
        if store is not None:
            return store.list_items(**filters, load_images=False)
        return self.clipboard_mgr.get_history(**filters)

    def _load_items(self, select_row: int = 0, *, reuse_recent: bool = False) -> None:
        self._search_timer.stop()
        self.list_widget.setEnabled(True)
        self._hide_image_preview()
        self._visible_capacity = self._resolve_visible_capacity()
        history = self._read_history_page(reuse_recent=reuse_recent)
        if not history and self._page_offset > 0:
            self._page_offset = max(0, self._page_offset - self._visible_capacity)
            history = self._read_history_page(reuse_recent=True)

        self._has_next_page = len(history) > self._visible_capacity
        self._items = history[: self._visible_capacity]
        if self._items and len(self._items) == self.list_widget.count() and all(
            self.list_widget.item(i).data(Qt.ItemDataRole.UserRole) == item
            for i, item in enumerate(self._items)
        ):
            for i, checkbox in self._row_checkboxes.items():
                with QSignalBlocker(checkbox):
                    checkbox.setChecked(self._item_key(self._items[i], i) in self._checked_item_ids)
            self._update_checked_controls()
            self._update_title()
            self.list_widget.setCurrentRow(max(0, min(select_row, len(self._items) - 1)))
            self.list_widget.setFixedHeight(self._stable_list_height())
            self._resize_to_current_content()
            return
        self._row_checkboxes.clear()
        self._row_favorite_buttons.clear()
        self._row_pin_buttons.clear()
        self._update_checked_controls()
        self.list_widget.clear()
        self._update_title()

        if not self._items:
            empty_text = (
                "暂无常用内容\n点击条目旁的 ☆ 或 置顶 后会出现在这里"
                if self._selected_common_only()
                else "没有找到匹配内容" if self.search_edit.text().strip() else "暂无剪贴板历史"
            )
            empty_item = QListWidgetItem(empty_text)
            empty_item.setFlags(Qt.ItemFlag.NoItemFlags)
            empty_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            empty_item.setSizeHint(QSize(400, self._stable_list_height()))
            self.list_widget.addItem(empty_item)
            self.list_widget.setFixedHeight(self._stable_list_height())
            self._resize_to_current_content()
            return

        for index, item in enumerate(self._items):
            list_item = QListWidgetItem()
            list_item.setData(Qt.ItemDataRole.UserRole, item)
            list_item.setSizeHint(QSize(400, self.ROW_HEIGHT))
            self.list_widget.addItem(list_item)
            self.list_widget.setItemWidget(list_item, self._build_row(index, item))

        self.list_widget.setCurrentRow(max(0, min(select_row, len(self._items) - 1)))
        self.list_widget.setFixedHeight(self._stable_list_height())
        self._resize_to_current_content()

    def _resolve_visible_capacity(self) -> int:
        screen = QGuiApplication.screenAt(self._anchor or QCursor.pos())
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        available = screen.availableGeometry()
        return max(1, min(self.MAX_ITEMS, (available.height() - 190) // self.ROW_HEIGHT))

    def _update_title(self) -> None:
        category_name = self._selected_category_name()
        caption = category_name or "剪贴板历史"
        if hasattr(self, "back_to_all_button"):
            self.back_to_all_button.setVisible(self._selected_category is not None)
        if not self._items:
            self.title_label.setText(caption)
            return

        start = self._page_offset + 1
        end = self._page_offset + len(self._items)
        suffix = "  可向下浏览" if self._has_next_page else ""
        self.title_label.setText(f"{caption}  {start}–{end}{suffix}")

    def _load_categories(self) -> None:
        if not hasattr(self, "category_tabs_layout"):
            return

        current_category_id = self._selected_category.get("id") if self._selected_category else None
        categories = []
        if hasattr(self.clipboard_mgr, "list_categories"):
            try:
                categories = self.clipboard_mgr.list_categories()
            except Exception:
                categories = []

        tab_keys = tuple((category.get('id'), category.get('name')) for category in categories)
        if tab_keys == getattr(self, '_rendered_categories', None):
            return
        self._rendered_categories = tab_keys
        self._updating_category_filter = True
        self._clear_category_tabs()
        self._add_category_tab(None, "全部")
        self._add_category_tab("common", "常用")
        seen_ids = {None}
        for category in categories:
            name = str(category.get("name") or "").strip()
            category_id = category.get("id")
            if not name or category_id in seen_ids:
                continue
            self._add_category_tab(category_id, name)
            seen_ids.add(category_id)

        if current_category_id not in self._category_tab_buttons:
            current_category_id = None
        self._set_selected_category(current_category_id, reload_items=False)
        self._updating_category_filter = False

    def _clear_category_tabs(self) -> None:
        while self.category_tabs_layout.count():
            item = self.category_tabs_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
        self._category_tab_buttons.clear()

    def _add_category_tab(self, category_id: int | str | None, name: str) -> None:
        button = QPushButton(name)
        button.setCheckable(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setProperty("role", "categoryTab")
        button.setToolTip("只看收藏或置顶内容" if category_id == "common" else f"只看{name}分类" if category_id is not None else "查看全部分类")
        button.clicked.connect(lambda _checked=False, cid=category_id: self._on_category_tab_clicked(cid))
        self.category_tabs_layout.addWidget(button)
        self._category_tab_buttons[category_id] = button

    def _selected_category_id(self) -> int | None:
        if self._is_global_search_enabled():
            return None
        if self._selected_category is None or self._selected_category.get("id") == "common":
            return None
        return self._selected_category.get("id")

    def _selected_common_only(self) -> bool:
        if self._is_global_search_enabled():
            return False
        return self._selected_category is not None and self._selected_category.get("id") == "common"

    def _is_global_search_enabled(self) -> bool:
        return bool(
            hasattr(self, "global_search_check")
            and self.global_search_check.isChecked()
            and self.search_edit.text().strip()
        )

    def _selected_category_name(self) -> str:
        return "" if self._selected_category is None else str(self._selected_category.get("name") or "").strip()

    def _on_category_tab_clicked(self, category_id: int | str | None) -> None:
        if self._updating_category_filter:
            return
        self._set_selected_category(category_id, reload_items=True)

    def _return_to_all_categories(self) -> None:
        self._set_selected_category(None, reload_items=True)

    def _set_selected_category(self, category_id: int | str | None, *, reload_items: bool) -> None:
        button = self._category_tab_buttons.get(category_id) or self._category_tab_buttons.get(None)
        resolved_id = category_id if category_id in self._category_tab_buttons else None
        self._selected_category = None if resolved_id is None else {"id": resolved_id, "name": button.text() if button else ""}
        for tab_id, tab_button in self._category_tab_buttons.items():
            tab_button.blockSignals(True)
            tab_button.setChecked(tab_id == resolved_id)
            tab_button.blockSignals(False)
        if button is not None:
            self.category_tabs_area.ensureWidgetVisible(button, 4, 0)
        if hasattr(self, "back_to_all_button"):
            self.back_to_all_button.setVisible(self._selected_category is not None)
        if not reload_items:
            return
        self._page_offset = 0
        self._clear_checked_items()
        self._load_items()

    def _on_search_text_changed(self, text: str) -> None:
        self._page_offset = 0
        self._clear_checked_items()
        if text.strip():
            self._hide_image_preview()
            self.list_widget.setEnabled(False)
            self._search_timer.start()
        else:
            self._load_items()

    def _on_search_scope_changed(self) -> None:
        self._page_offset = 0
        self._clear_checked_items()
        self._load_items()

    def _shift_category_tab(self, delta: int) -> None:
        if not self._category_tab_buttons:
            return
        tab_ids = list(self._category_tab_buttons.keys())
        current_id = None if self._selected_category is None else self._selected_category.get("id")
        try:
            current_index = tab_ids.index(current_id)
        except ValueError:
            current_index = 0
        self._set_selected_category(tab_ids[(current_index + delta) % len(tab_ids)], reload_items=True)

    def _build_row(self, index: int, item: dict[str, Any]) -> QWidget:
        row = PasteRow()
        row.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        row.setFixedHeight(self.ROW_HEIGHT)

        layout = QHBoxLayout(row)
        layout.setContentsMargins(9, 5, 9, 8)
        layout.setSpacing(8)

        badge = QLabel("0" if index == 9 else str(index + 1))
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setFixedSize(22, 22)
        badge.setProperty("role", "shortcut")
        layout.addWidget(badge)

        if item.get("type") == "image":
            layout.addWidget(self._build_image_thumb(item))
            title = f"图片 {item.get('width', 0)} x {item.get('height', 0)}"
            detail = "悬停预览"
        else:
            icon = self._build_text_icon()
            icon.setText({'链接': '链', '代码': '</>', '待办': '待', '配置/账号': '@', 'Prompt': 'P'}.get(item.get('category_name'), '文'))
            layout.addWidget(icon)
            content = self._item_text(item)
            headline = str(item.get('text_content') or item.get('content') or '').strip().partition('\n')[0].strip()
            title = headline[:32] + ('…' if len(headline) > 32 else '')
            detail = f"{len(content)} 字符"

        category_name = str(item.get("category_name") or "").strip()
        if category_name:
            detail = f"{category_name}  {detail}"

        text_box = QWidget()
        text_layout = QVBoxLayout(text_box)
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(3)

        title_label = QLabel(title)
        title_label.setTextFormat(Qt.TextFormat.PlainText)
        title_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        title_label.setProperty("role", "cardTitle")
        title_label.setWordWrap(False)
        text_layout.addWidget(title_label)

        created_at = item.get("timestamp") or item.get("created_at") or 0
        try:
            time_text = datetime.fromtimestamp(float(created_at)).strftime("%H:%M:%S")
        except (TypeError, ValueError, OSError):
            time_text = ""
        detail_label = QLabel(f"{time_text}  {detail}".strip())
        detail_label.setTextFormat(Qt.TextFormat.PlainText)
        detail_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        detail_label.setProperty("role", "muted")
        detail_label.setWordWrap(False)
        text_layout.addWidget(detail_label)

        layout.addWidget(text_box, 1)

        favorite_button = QPushButton("★" if item.get("is_favorite") else "☆")
        favorite_button.setToolTip("加入常用" if not item.get("is_favorite") else "取消收藏")
        favorite_button.setFixedWidth(30)
        favorite_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        favorite_button.setProperty("role", "quickAction")
        favorite_button.clicked.connect(lambda _checked=False, row_index=index: self._toggle_item_favorite(row_index))
        layout.addWidget(favorite_button)
        self._row_favorite_buttons[index] = favorite_button

        pin_button = QPushButton("置顶" if not item.get("is_pinned") else "已顶")
        pin_button.setToolTip("置顶到常用" if not item.get("is_pinned") else "取消置顶")
        pin_button.setFixedWidth(42)
        pin_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        pin_button.setProperty("role", "quickAction")
        pin_button.clicked.connect(lambda _checked=False, row_index=index: self._toggle_item_pinned(row_index))
        layout.addWidget(pin_button)
        self._row_pin_buttons[index] = pin_button

        checkbox = QCheckBox()
        checkbox.setToolTip("勾选后可按 Enter 批量粘贴")
        checkbox.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        checkbox.setChecked(self._item_key(item, index) in self._checked_item_ids)
        checkbox.clicked.connect(lambda checked, row_index=index: self._set_checked(row_index, checked))
        layout.addWidget(checkbox)
        self._row_checkboxes[index] = checkbox
        row.bind_actions(self.list_widget, index, favorite_button, pin_button, item)
        return row

    def _build_image_thumb(self, item: dict[str, Any]) -> QLabel:
        thumb = QLabel()
        thumb.setObjectName("quickPasteImageThumb")
        thumb.setProperty("role", "imageThumb")
        thumb.setFixedSize(38, 38)
        image = item.get("thumb_image") or item.get("image") or QImage(item.get("thumb_path") or "")
        if image is not None and not image.isNull():
            pixmap = QPixmap.fromImage(image).scaled(
                38,
                38,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            thumb.setPixmap(pixmap)
        else:
            thumb.setText("图")
        thumb._preview_item = item
        thumb.setToolTip("悬停查看大图")
        thumb.setMouseTracking(True)
        thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        return thumb

    def _build_image_preview(self) -> None:
        self._image_preview_label = QLabel(self)
        self._image_preview_label.setWindowFlags(
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput
        )
        self._image_preview_label.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._image_preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._image_preview_label.hide()

    def _show_image_preview(self, source: QWidget) -> None:
        if self._image_preview_label is None:
            return
        item = self._resolve_item(source._preview_item)
        image = (item or {}).get("image")
        if image is None or image.isNull():
            image = (item or {}).get("thumb_image")
        if image is None or image.isNull():
            return
        pixmap = QPixmap.fromImage(image).scaled(
            260, 220, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
        self._image_preview_label.setPixmap(pixmap)
        self._image_preview_label.adjustSize()

        pos = QCursor.pos() + QPoint(18, 18)
        screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            width = self._image_preview_label.width()
            height = self._image_preview_label.height()
            if pos.x() + width > available.right():
                pos.setX(max(available.left(), QCursor.pos().x() - width - 18))
            if pos.y() + height > available.bottom():
                pos.setY(max(available.top(), QCursor.pos().y() - height - 18))
        self._image_preview_label.move(pos)
        self._image_preview_label.show()

    def _hide_image_preview(self) -> None:
        if self._image_preview_label is not None:
            self._image_preview_label.hide()

    def _build_text_icon(self) -> QLabel:
        icon = QLabel("文")
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setFixedSize(38, 38)
        icon.setProperty("role", "textIcon")
        return icon

    def _item_text(self, item: dict[str, Any]) -> str:
        return " ".join(str(item.get("text_content") or item.get("content") or "").split())

    def _position_near_caret(self) -> None:
        anchor = self._anchor or _caret_screen_pos() or QCursor.pos()
        screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
        available = screen.availableGeometry()

        width, height = self._resize_to_current_content(available=available)

        x = anchor.x()
        y = anchor.y() + 10
        if x + width > available.right():
            x = available.right() - width + 1
        if y + height > available.bottom():
            y = anchor.y() - height - 10
        x = max(available.left() + 8, x)
        y = max(available.top() + 8, y)
        self.move(x, y)

    def _resize_to_current_content(self, *, available=None) -> tuple[int, int]:
        if not hasattr(self, "container"):
            return self.width(), self.height()
        if available is None:
            screen = QGuiApplication.screenAt(self._anchor or QCursor.pos()) or QGuiApplication.primaryScreen()
            available = screen.availableGeometry()
        width = max(1, min(552, available.width() - 16))

        self.setMinimumSize(0, 0)
        self.setMaximumSize(16777215, 16777215)
        self.resize(width, max(1, self._current_content_height()))
        self._activate_layout_tree()
        content_height = self._current_content_height()
        height = min(content_height, available.height() - 32)
        self.setFixedSize(width, height)
        if self.isVisible() and self.y() + height > available.bottom() - 8:
            self.move(self.x(), available.bottom() - height - 8)
        return width, height

    def _stable_list_height(self) -> int:
        rows = self._visible_capacity
        if AppSettings.settings().value('quick_paste/adaptive', False, type=bool):
            rows = min(rows, max(2, len(self._items)))
        return rows * self.ROW_HEIGHT + 8

    def _activate_layout_tree(self) -> None:
        for widget in (self.list_widget, self.container, self):
            layout = widget.layout()
            if layout is not None:
                layout.invalidate()
                layout.activate()

    def _current_content_height(self) -> int:
        outer_margins = self.layout().contentsMargins()
        container_layout = self.container.layout()
        inner_margins = container_layout.contentsMargins()
        spacing = container_layout.spacing()
        sections = [
            self.search_box.sizeHint().height(),
            self.category_tabs_area.height(),
            self.status_widget.height(),
            self.list_widget.height(),
            self.footer_widget.sizeHint().height(),
        ]
        return (
            outer_margins.top()
            + outer_margins.bottom()
            + inner_margins.top()
            + inner_margins.bottom()
            + sum(sections)
            + spacing * (len(sections) - 1)
        )

    def _paste_list_item(self, list_item: QListWidgetItem) -> None:
        if self._suppress_next_item_paste:
            self._suppress_next_item_paste = False
            return
        item = list_item.data(Qt.ItemDataRole.UserRole)
        if item:
            self._paste_item(item)

    def _paste_current(self) -> None:
        current = self.list_widget.currentItem()
        if current:
            self._paste_list_item(current)

    def _paste_by_index(self, index: int) -> None:
        if 0 <= index < len(self._items):
            self._paste_item(self._items[index])

    def _set_checked(self, index: int, checked: bool) -> None:
        if not 0 <= index < len(self._items):
            return

        self._suppress_next_item_paste = True
        item = self._items[index]
        item_key = self._item_key(item, index)
        if checked:
            self._checked_item_ids.add(item_key)
            self._checked_item_cache[item_key] = item
            self._checked_item_positions[item_key] = self._page_offset + index
        else:
            self._checked_item_ids.discard(item_key)
            self._checked_item_cache.pop(item_key, None)
            self._checked_item_positions.pop(item_key, None)
        checkbox = self._row_checkboxes.get(index)
        if checkbox is not None and checkbox.isChecked() != checked:
            checkbox.setChecked(checked)
        self._update_checked_controls()
        QTimer.singleShot(0, self._clear_item_paste_suppression)

    def _toggle_item_favorite(self, index: int) -> None:
        if not 0 <= index < len(self._items) or not hasattr(self.clipboard_mgr, "set_item_favorite"):
            return
        self._suppress_next_item_paste = True
        item = self._items[index]
        updated = self.clipboard_mgr.set_item_favorite(item["id"], not item.get("is_favorite", False))
        if updated:
            self._items[index] = updated
        self._load_items(select_row=min(index, max(0, len(self._items) - 1)))
        QTimer.singleShot(0, self._clear_item_paste_suppression)

    def _toggle_item_pinned(self, index: int) -> None:
        if not 0 <= index < len(self._items) or not hasattr(self.clipboard_mgr, "set_item_pinned"):
            return
        self._suppress_next_item_paste = True
        item = self._items[index]
        updated = self.clipboard_mgr.set_item_pinned(item["id"], not item.get("is_pinned", False))
        if updated:
            self._items[index] = updated
        self._load_items(select_row=min(index, max(0, len(self._items) - 1)))
        QTimer.singleShot(0, self._clear_item_paste_suppression)

    def _toggle_checked(self, index: int) -> None:
        if 0 <= index < len(self._items):
            item_key = self._item_key(self._items[index], index)
            self._set_checked(index, item_key not in self._checked_item_ids)

    def _toggle_current_checked(self) -> None:
        self._toggle_checked(self.list_widget.currentRow())

    def _clear_checked_items(self) -> None:
        self._checked_item_ids.clear()
        self._checked_item_cache.clear()
        self._checked_item_positions.clear()
        self._update_checked_controls()

    def _item_key(self, item: dict[str, Any], index: int) -> str:
        return str(
            item.get("id")
            or item.get("signature")
            or f"{item.get('type', 'item')}:{item.get('timestamp', '')}:{self._page_offset + index}"
        )

    def _clear_item_paste_suppression(self) -> None:
        self._suppress_next_item_paste = False

    def _update_checked_controls(self) -> None:
        if hasattr(self, "paste_checked_button"):
            checked_count = len(self._checked_item_ids)
            self.paste_checked_button.setEnabled(bool(checked_count))
            self.paste_checked_button.setText(
                f"粘贴选中({checked_count})" if checked_count else "粘贴选中"
            )

    def _checked_items(self) -> list[dict[str, Any]]:
        keys = sorted(
            self._checked_item_ids,
            key=lambda item_key: self._checked_item_positions.get(item_key, 10**9),
        )
        return [self._checked_item_cache[item_key] for item_key in keys if item_key in self._checked_item_cache]

    def _move_selection(self, delta: int) -> None:
        if not self._items:
            return

        current_row = max(0, self.list_widget.currentRow())
        target_row = current_row + delta
        if 0 <= target_row < len(self._items):
            self.list_widget.setCurrentRow(target_row)
            return

        if target_row < 0 and self._page_offset > 0:
            self._shift_page(-1, select_row=0)
            return

        if target_row >= len(self._items) and self._has_next_page:
            self._shift_page(1, select_row=len(self._items) - 1)

    def _shift_page(self, row_delta: int, select_row: int | None = None) -> None:
        if row_delta == 0:
            return
        if row_delta > 0 and not self._has_next_page:
            return
        if row_delta < 0 and self._page_offset <= 0:
            return

        if self._search_timer.isActive():
            return
        current_row = self.list_widget.currentRow()
        self._page_offset = max(0, self._page_offset + row_delta)
        self._load_items(current_row if select_row is None else select_row, reuse_recent=True)

    def _resolve_item(self, item: dict[str, Any]) -> dict[str, Any] | None:
        store = getattr(self.clipboard_mgr, "store", None)
        return store.get_item(item["id"]) if store is not None else item

    def _paste_checked_items(self) -> None:
        if self._search_timer.isActive() or self._paste_busy:
            return
        items = self._checked_items()
        if not items:
            self._paste_current()
            return
        if len(items) == 1:
            self._paste_item(items[0])
            return
        resolved = [detail for item in items if (detail := self._resolve_item(item)) is not None]
        if len(resolved) < len(items):
            self.hint_label.setText("部分选中条目已删除，已跳过")
        if resolved:
            self._paste_items(resolved)

    def _paste_items(self, items: list[dict[str, Any]]) -> None:
        if all(item.get("type") != "image" for item in items):
            content = [str(item.get("text_content") or item.get("content") or "") for item in items]
            text = "\n".join(part for part in content if part)
            if not text:
                return
            items = [{"type": "text", "text_content": text}]
        self._begin_paste(items)

    def _paste_item(self, item: dict[str, Any]) -> None:
        if self._search_timer.isActive() or self._paste_busy:
            return
        detail = self._resolve_item(item)
        if detail is None:
            self._load_items()
            self.hint_label.setText("该条目已删除")
            return
        self._begin_paste([detail])

    def _begin_paste(self, items: list[dict[str, Any]]) -> None:
        self._paste_busy = True
        self._paste_target = self._focus_target
        self._paste_queue = list(items)
        self._hide_image_preview()
        if self.keep_open_button.isChecked():
            self._clear_checked_items()
            for checkbox in self._row_checkboxes.values():
                checkbox.setChecked(False)
        else:
            self.hide()
        if self._copy_pending_paste():
            _restore_focus_target(self._paste_target)
            self._paste_timer.start(220)

    def _copy_pending_paste(self) -> bool:
        try:
            self.clipboard_mgr.copy_item_to_clipboard(self._paste_queue.pop(0))
        except Exception:
            self._finish_paste()
            self.hint_label.setText("写入剪贴板失败")
            return False
        return True

    def _paste_target_is_active(self) -> bool:
        target = self._paste_target
        if not target:
            return False
        if sys.platform == "darwin" and not isinstance(target.foreground_hwnd, int):
            try:
                from AppKit import NSWorkspace

                return NSWorkspace.sharedWorkspace().frontmostApplication() is target.foreground_hwnd
            except Exception:
                return False
        return bool(target.foreground_hwnd and _get_foreground_window() == target.foreground_hwnd)

    def _continue_paste(self) -> None:
        if not self._paste_target_is_active():
            self._finish_paste()
        elif self._copy_pending_paste():
            self._paste_timer.start(220)

    def _send_pending_paste(self) -> None:
        if not self._paste_target_is_active():
            self._finish_paste()
            return
        _send_ctrl_v()
        if self._paste_queue:
            self._paste_interval.start(400)
        else:
            self._finish_paste()

    def _finish_paste(self) -> None:
        self._paste_timer.stop()
        self._paste_interval.stop()
        self._paste_queue.clear()
        self._paste_busy = False
        self._paste_target = None

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self._handle_key_event(event, allow_digit_paste=self.focusWidget() is not self.search_edit):
            return
        super().keyPressEvent(event)

    def _handle_key_event(self, event: QKeyEvent, *, allow_digit_paste: bool) -> bool:
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.hide()
            event.accept()
            return True
        if key == Qt.Key.Key_Tab:
            if allow_digit_paste:
                self._focus_search()
            else:
                self._focus_quick_keys()
            event.accept()
            return True
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._paste_checked_items()
            event.accept()
            return True

        modifiers = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        if allow_digit_paste and Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
            index = (key - Qt.Key.Key_1) % 10
            if modifiers == Qt.KeyboardModifier.ControlModifier:
                if not event.isAutoRepeat() and not self._search_timer.isActive():
                    self._toggle_checked(index)
            elif modifiers == Qt.KeyboardModifier.NoModifier:
                if not event.isAutoRepeat():
                    self._paste_by_index(index)
            else:
                return False
            event.accept()
            return True
        if allow_digit_paste and key == Qt.Key.Key_Space:
            self._toggle_current_checked()
            event.accept()
            return True
        if key == Qt.Key.Key_Up:
            self._move_selection(-1)
            event.accept()
            return True
        if key == Qt.Key.Key_Down:
            self._move_selection(1)
            event.accept()
            return True
        if key == Qt.Key.Key_PageUp:
            self._shift_page(-self._visible_capacity)
            event.accept()
            return True
        if key == Qt.Key.Key_PageDown:
            self._shift_page(self._visible_capacity)
            event.accept()
            return True
        return False

    def wheelEvent(self, event) -> None:
        self._handle_wheel_event(event)

    def eventFilter(self, source, event) -> bool:
        if event.type() == QEvent.Type.MouseButtonPress and self.isVisible():
            self._handle_global_mouse_press(event)
        if getattr(source, "property", lambda _name: None)("role") == "imageThumb":
            if event.type() == QEvent.Type.Enter:
                self._show_image_preview(source)
                return False
            if event.type() == QEvent.Type.Leave:
                self._hide_image_preview()
                return False
        list_widget = getattr(self, "list_widget", None)
        list_viewport = list_widget.viewport() if list_widget is not None else None
        if source in (list_widget, list_viewport) and event.type() == QEvent.Type.Wheel:
            self._handle_wheel_event(event)
            return True
        tabs = getattr(self, "category_tabs_area", None)
        if event.type() == QEvent.Type.Wheel and tabs is not None and source is tabs.viewport():
            delta = event.angleDelta()
            bar = tabs.horizontalScrollBar()
            bar.setValue(bar.value() - (delta.x() or delta.y()) // 2)
            return True
        if event.type() == QEvent.Type.KeyPress:
            if source is self.search_edit:
                return self._handle_key_event(event, allow_digit_paste=False)
            if source in (list_widget, list_viewport):
                return self._handle_key_event(event, allow_digit_paste=True)
        return super().eventFilter(source, event)

    def _handle_wheel_event(self, event) -> None:
        delta_y = event.angleDelta().y()
        if delta_y == 0:
            event.ignore()
            return

        rows = max(1, abs(delta_y) // 120)
        self._shift_page(rows if delta_y < 0 else -rows)
        event.accept()

    def _install_app_event_filter(self) -> None:
        if self._app_event_filter_installed:
            return
        app = QApplication.instance()
        if app is None:
            return
        app.installEventFilter(self)
        self._app_event_filter_installed = True

    def _remove_app_event_filter(self) -> None:
        if not self._app_event_filter_installed:
            return
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        self._app_event_filter_installed = False

    def _handle_global_mouse_press(self, event) -> None:
        global_pos = self._event_global_pos(event)
        if (not self.keep_open_button.isChecked() and global_pos is not None
                and not self._is_global_point_inside_popup(global_pos)):
            self.hide()

    def _event_global_pos(self, event) -> QPoint | None:
        if hasattr(event, "globalPosition"):
            return event.globalPosition().toPoint()
        if hasattr(event, "globalPos"):
            return event.globalPos()
        return None

    def _is_global_point_inside_popup(self, point: QPoint) -> bool:
        return self.frameGeometry().contains(point)

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)

    def hideEvent(self, event) -> None:
        self._search_timer.stop()
        self._hide_image_preview()
        self._remove_app_event_filter()
        super().hideEvent(event)
