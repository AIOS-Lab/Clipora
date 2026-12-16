import os
from datetime import datetime
from pathlib import Path

from core import keyboard_compat as keyboard
from PyQt6.QtCore import QEvent, QRect, QSignalBlocker, QThread, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QCursor, QFont, QGuiApplication, QImage, QKeyEvent, QPixmap
from PyQt6.QtWidgets import (
    QComboBox,
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QFrame,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizeGrip,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QScrollArea,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.app_settings import AppSettings
from core.ai_bridge import AIBridge


class AIRewriteThread(QThread):
    finished_signal = pyqtSignal(str)

    def __init__(self, ai_bridge, content, prompt_slot_id=None):
        super().__init__()
        self.ai = ai_bridge
        self.content = content
        self.prompt_slot_id = prompt_slot_id

    def run(self):
        new_content = self.ai.rewrite_text(
            self.content,
            prompt_slot_id=self.prompt_slot_id,
        )
        self.finished_signal.emit(new_content)


class HistoryPanel(QWidget):
    auto_popup_changed = pyqtSignal(bool)

    EDGE_MARGIN = 8  # 边缘拖拽感应宽度（px）
    GEOMETRY_VERSION = 4
    HISTORY_DISPLAY_LIMIT = 30

    def __init__(self, clipboard_mgr):
        super().__init__()
        self.clipboard_mgr = clipboard_mgr
        self.ai = AIBridge()
        self.auto_popup_enabled = False
        self._resize_edge = None  # 当前正在拖拽的边缘方向
        self._resize_start_pos = None
        self._resize_start_geometry = None
        self._move_drag_offset = None
        self._pending_rewrite_source_id = None
        self.rewrite_thread = None
        self._settings = AppSettings.settings()
        self._has_saved_geometry = False
        self._resize_widgets = set()
        self._move_widgets = set()
        self._updating_prompt_combo = False
        self._updating_filter_combo = False
        self._updating_detail = False
        self._analysis_value_labels = {}
        self._updating_auto_popup_check = False
        self._history_limit = self.HISTORY_DISPLAY_LIMIT
        self._has_more_history = False
        self._history_dirty = False
        self._selected_image_detail = None
        self._last_capture_text = ""
        self.init_ui()

        self.clipboard_mgr.set_callback(self.on_history_event)
        self.load_history()

        # 恢复窗口几何
        self._restore_geometry()

    def init_ui(self):
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.resize(760, 520)

        main_layout = QVBoxLayout()
        main_layout.setContentsMargins(8, 8, 8, 8)

        self.container = QWidget()
        self.container.setObjectName("container")
        self.container.setMouseTracking(True)
        self.container.setStyleSheet(
            """
            #container {
                background-color: #202327;
                color: #F5F7FA;
                border-radius: 12px;
                border: 1px solid #3A414A;
            }
            QWidget[panel="true"], #hudBar {
                background-color: #171B20;
                border: 1px solid #303741;
                border-radius: 8px;
            }
            QListWidget {
                border: 1px solid #303741;
                background-color: #111418;
                color: #DDE3EA;
                font-size: 13px;
                padding: 4px;
                border-radius: 6px;
            }
            QListWidget::item {
                border-bottom: 1px solid #262C33;
                padding: 9px;
            }
            QListWidget::item:selected {
                background-color: #245D8C;
                color: white;
            }
            QTextEdit {
                border: 1px solid #303741;
                background-color: #111418;
                color: #E9EEF5;
                padding: 8px;
                font-size: 13px;
                border-radius: 6px;
            }
            QTextEdit[analysis="true"] {
                background-color: #14181D;
                color: #C7D4E3;
            }
            QScrollArea {
                border: none;
                background: transparent;
            }
            QFrame[analysisCard="true"] {
                background-color: #14181D;
                border: 1px solid #303741;
                border-radius: 8px;
            }
            QLineEdit, QComboBox {
                border: 1px solid #303741;
                background-color: #111418;
                color: #E9EEF5;
                padding: 6px 8px;
                font-size: 13px;
                border-radius: 6px;
            }
            QComboBox QAbstractItemView {
                background-color: #111418;
                color: #E9EEF5;
                selection-background-color: #245D8C;
                outline: 0;
            }
            QCheckBox {
                color: #DDE3EA;
                spacing: 6px;
            }
            QCheckBox[footerSwitch="true"] {
                color: #DDE3EA;
                background-color: #171B20;
                border: 1px solid #3B4756;
                border-radius: 6px;
                padding: 6px 10px;
            }
            QCheckBox[footerSwitch="true"]:hover {
                background-color: #232A33;
            }
            QCheckBox[footerSwitch="true"]:checked {
                color: #D7EDFF;
                background-color: #14324A;
                border-color: #167DC2;
            }
            QSplitter::handle {
                background-color: #3A414A;
                border-radius: 2px;
            }
            QSplitter::handle:horizontal {
                width: 6px;
                margin: 0px;
            }
            QSplitter::handle:vertical {
                height: 6px;
                margin: 0px;
            }
            QSplitter::handle:hover {
                background-color: #5A9FD4;
            }
            QPushButton {
                background-color: #2B3440;
                color: white;
                padding: 6px 10px;
                border-radius: 6px;
                border: 1px solid #3B4756;
            }
            QPushButton:hover {
                background-color: #354251;
            }
            QPushButton:disabled {
                color: #8C96A3;
                background-color: #252B33;
                border-color: #2B323B;
            }
            QPushButton[accent="true"] {
                background-color: #0E639C;
                border-color: #167DC2;
            }
            QPushButton[accent="true"]:hover {
                background-color: #1177BB;
            }
            QPushButton[quiet="true"] {
                background-color: #232A33;
            }
            QLabel {
                border: none;
                background: transparent;
            }
            QLabel[role="sectionTitle"] {
                color: #F5F7FA;
                font-size: 13px;
                font-weight: 600;
            }
            QLabel[role="fieldTitle"] {
                color: #8FC7FF;
                font-size: 11px;
                font-weight: 600;
            }
            QLabel[role="analysisValue"] {
                color: #E9EEF5;
                font-size: 12px;
                line-height: 1.35;
            }
            QLabel[role="muted"] {
                color: #9FAAB6;
            }
            """
        )

        layout = QVBoxLayout(self.container)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        layout.addWidget(self._build_header())
        layout.addWidget(self._build_filter_bar())
        layout.addWidget(self._build_workspace(), 1)
        layout.addWidget(self._build_footer())

        main_layout.addWidget(self.container)
        self.setLayout(main_layout)

        self._register_interaction_widgets()
        self.reload_categories()
        self.reload_prompt_options()
        self._restore_splitter_sizes()
        self._sync_action_state()

    def _build_header(self):
        self.header_bar = QWidget()
        self.header_bar.setObjectName("headerBar")
        self.header_bar.setMouseTracking(True)
        header_layout = QHBoxLayout(self.header_bar)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(8)

        self.title_label = QLabel('拾光 Clipora')
        self.title_label.setFont(QFont("Microsoft YaHei UI", 12, QFont.Weight.Bold))
        self.title_label.setStyleSheet("color: #F5F7FA;")

        self.subtitle_label = QLabel("搜索、整理、复制与 AI 记忆分析")
        self.subtitle_label.setProperty("role", "muted")
        self.subtitle_label.setStyleSheet("font-size: 11px;")

        self.header_text = QWidget()
        self.header_text.setMouseTracking(True)
        header_text_layout = QVBoxLayout(self.header_text)
        header_text_layout.setContentsMargins(0, 0, 0, 0)
        header_text_layout.setSpacing(0)
        header_text_layout.addWidget(self.title_label)
        header_text_layout.addWidget(self.subtitle_label)

        self.header_summary_label = QLabel("")
        self.header_summary_label.setProperty("role", "muted")
        self.header_summary_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.header_summary_label.setWordWrap(False)

        view_layout = QHBoxLayout()
        view_layout.setContentsMargins(0, 0, 0, 0)
        view_layout.setSpacing(4)
        self.history_view_btn = QPushButton("历史整理")
        self._located_id = None
        self.assistant_dialog = None
        self.history_view_btn.clicked.connect(self._back_to_history)
        self.assistant_btn = QPushButton('智能检索')
        self.assistant_btn.clicked.connect(self.open_assistant)
        view_layout.addWidget(self.assistant_btn)
        self.ai_view_btn = QPushButton("AI")
        self.ai_view_btn.clicked.connect(lambda: self._set_workspace_mode("ai"))
        self.data_view_btn = QPushButton("数据管理")
        self.data_view_btn.clicked.connect(lambda: self._set_workspace_mode("data"))
        for button in (self.history_view_btn, self.ai_view_btn, self.data_view_btn):
            button.setProperty("quiet", True)
            view_layout.addWidget(button)

        close_btn = QPushButton("关闭")
        close_btn.setFixedWidth(64)
        close_btn.clicked.connect(self.hide)

        header_layout.addWidget(self.header_text)
        header_layout.addWidget(self.header_summary_label, 1)
        header_layout.addLayout(view_layout)
        header_layout.addStretch()
        header_layout.addWidget(close_btn)
        return self.header_bar

    def _build_filter_bar(self):
        filter_bar = QWidget()
        filter_bar.setObjectName("hudBar")
        filter_layout = QHBoxLayout(filter_bar)
        filter_layout.setContentsMargins(8, 6, 8, 6)
        filter_layout.setSpacing(6)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索文本、备注、分类、OCR 或分析结果")
        self.search_edit.textChanged.connect(lambda _text: self._on_filter_changed())
        filter_layout.addWidget(self.search_edit, 3)

        self.category_filter_combo = QComboBox()
        self.category_filter_combo.setMinimumWidth(120)
        self.category_filter_combo.currentIndexChanged.connect(lambda _index: self._on_filter_changed())
        filter_layout.addWidget(self.category_filter_combo, 1)

        self.type_filter_combo = QComboBox()
        self.type_filter_combo.addItem("全部类型", "all")
        self.type_filter_combo.addItem("文本", "text")
        self.type_filter_combo.addItem("图片", "image")
        self.type_filter_combo.currentIndexChanged.connect(lambda _index: self._on_filter_changed())
        filter_layout.addWidget(self.type_filter_combo)

        self.favorite_filter_check = QCheckBox("收藏")
        self.favorite_filter_check.setToolTip("只看收藏的历史项")
        self.favorite_filter_check.stateChanged.connect(lambda _state: self._on_filter_changed())
        filter_layout.addWidget(self.favorite_filter_check)
        return filter_bar

    def _build_workspace(self):
        self.workspace_stack = QStackedWidget()
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(6)
        self.splitter.setOpaqueResize(True)

        history_column = self._build_history_column()
        self.work_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.work_splitter.setChildrenCollapsible(False)
        self.work_splitter.setHandleWidth(6)
        self.work_splitter.setOpaqueResize(True)
        self.work_splitter.addWidget(self._build_original_column())
        self.work_splitter.addWidget(self._build_ai_column())
        self.work_splitter.setStretchFactor(0, 3)
        self.work_splitter.setStretchFactor(1, 2)
        self.work_splitter.setSizes([360, 240])
        self.work_splitter.splitterMoved.connect(self._save_splitter_sizes)

        self.splitter.addWidget(history_column)
        self.splitter.addWidget(self.work_splitter)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 3)
        self.splitter.setSizes([240, 500])
        self.splitter.splitterMoved.connect(self._save_splitter_sizes)
        self.workspace_stack.addWidget(self.splitter)
        self.workspace_stack.addWidget(self._build_data_management_page())
        return self.workspace_stack

    def _build_history_column(self):
        history_widget = QWidget()
        history_widget.setProperty("panel", True)
        history_widget.setMinimumWidth(220)
        history_layout = QVBoxLayout(history_widget)
        history_layout.setContentsMargins(0, 0, 0, 0)
        history_layout.setSpacing(8)

        header_layout = QHBoxLayout()
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.addWidget(self._section_label("历史"))
        header_layout.addStretch()
        hint_label = QLabel('双击粘贴')
        hint_label.setProperty('role', 'muted')
        header_layout.addWidget(hint_label)
        self.clear_btn = QPushButton("清空")
        self.clear_btn.setProperty("quiet", True)
        self.clear_btn.clicked.connect(self.prompt_clear_history)
        header_layout.addWidget(self.clear_btn)
        history_layout.addLayout(header_layout)

        header_layout.setContentsMargins(2, 4, 6, 4)

        self.list_widget = QListWidget()
        self.list_widget.setWordWrap(True)
        self.list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_widget.currentItemChanged.connect(self.on_current_item_changed)
        self.list_widget.itemDoubleClicked.connect(self.on_item_double_clicked)
        self.list_widget.setMinimumHeight(140)
        history_layout.addWidget(self.list_widget, 1)

        self.load_more_btn = QPushButton("加载更多")
        self.load_more_btn.setProperty("quiet", True)
        self.load_more_btn.clicked.connect(self.load_more_history)
        history_layout.addWidget(self.load_more_btn)
        return history_widget

    def _build_original_column(self):
        detail_widget = QWidget()
        detail_widget.setProperty("panel", True)
        detail_widget.setMinimumWidth(260)
        detail_layout = QVBoxLayout(detail_widget)
        detail_layout.setContentsMargins(2, 12, 2, 4)
        detail_layout.setSpacing(10)

        self.meta_label = QLabel("当前还没有捕获到内容。")
        self.meta_label.setWordWrap(True)
        self.meta_label.setProperty("role", "muted")
        detail_layout.addWidget(self.meta_label)

        organize_layout = QHBoxLayout()
        organize_layout.setContentsMargins(0, 0, 0, 0)
        organize_layout.setSpacing(6)

        category_label = QLabel("分类")
        category_label.setProperty("role", "muted")
        organize_layout.addWidget(category_label)

        self.detail_category_combo = QComboBox()
        self.detail_category_combo.setEditable(True)
        self.detail_category_combo.setMinimumWidth(110)
        organize_layout.addWidget(self.detail_category_combo, 1)

        self.apply_category_btn = QPushButton("改分类")
        self.apply_category_btn.clicked.connect(self.apply_selected_category)
        organize_layout.addWidget(self.apply_category_btn)
        detail_layout.addLayout(organize_layout)

        state_layout = QHBoxLayout()
        state_layout.setContentsMargins(0, 0, 0, 0)
        state_layout.setSpacing(6)
        self.favorite_btn = QPushButton("收藏")
        self.favorite_btn.clicked.connect(self.toggle_selected_favorite)
        state_layout.addWidget(self.favorite_btn)

        self.pin_btn = QPushButton("置顶")
        self.pin_btn.clicked.connect(self.toggle_selected_pinned)
        state_layout.addWidget(self.pin_btn)

        self.delete_btn = QPushButton("删除")
        self.delete_btn.setProperty("quiet", True)
        self.delete_btn.clicked.connect(self.delete_selected_item)
        state_layout.addStretch()
        state_layout.addWidget(self.delete_btn)
        detail_layout.addLayout(state_layout)

        self.preview_stack = QStackedWidget()

        self.empty_state = QLabel("复制一段文本或一张图片后，这里会显示详细预览。")
        self.empty_state.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_state.setStyleSheet(
            "color: #7E8A98; border: 1px dashed #3A414A; background: #14181D; padding: 24px; border-radius: 6px;"
        )
        self.empty_state.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.text_preview = QTextEdit()
        self.text_preview.setReadOnly(True)
        self.text_preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.image_preview = QLabel()
        self.image_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_preview.setMinimumHeight(84)
        self.image_preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.image_preview.setStyleSheet(
            "border: 1px solid #303741; background: #111418; padding: 12px; border-radius: 6px;"
        )

        self.preview_stack.addWidget(self.empty_state)
        self.preview_stack.addWidget(self.text_preview)
        self.preview_stack.addWidget(self.image_preview)
        self.preview_stack.setMinimumHeight(96)
        self.text_preview.setMinimumHeight(84)
        self.preview_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.text_preview.setObjectName('originalPreview')
        detail_layout.insertWidget(1, self.preview_stack, 1)
        self.delete_btn.setObjectName('removeEntry')
        for button in (self.favorite_btn, self.pin_btn, self.delete_btn):
            button.setProperty('secondary', True)

        note_layout = QHBoxLayout()
        note_layout.setContentsMargins(0, 0, 0, 0)
        note_layout.addWidget(self._section_label("备注"))
        note_layout.addStretch()
        self.save_note_btn = QPushButton("保存备注")
        self.save_note_btn.clicked.connect(self.save_selected_note)
        for action in (self.apply_category_btn, self.save_note_btn):
            action.setFixedSize(76, 28)
        self.detail_category_combo.setFixedHeight(28)
        note_layout.addWidget(self.save_note_btn)
        detail_layout.addLayout(note_layout)

        self.note_edit = QTextEdit()
        self.note_edit.setPlaceholderText('添加备注，方便以后搜索')
        self.note_edit.setMaximumHeight(58)
        detail_layout.addWidget(self.note_edit)
        return detail_widget

    def _build_ai_column(self):
        ai_widget = QWidget()
        ai_widget.setProperty("panel", True)
        ai_widget.setMinimumWidth(230)
        ai_layout = QVBoxLayout(ai_widget)
        ai_layout.setContentsMargins(8, 8, 8, 8)
        ai_layout.setSpacing(8)

        ai_layout.addWidget(self._section_label("AI / 记忆"))

        analysis_hint = QLabel("分析后会刷新下方标题、摘要、标签、分类建议和模型事实。")
        analysis_hint.setWordWrap(True)
        analysis_hint.setProperty("role", "muted")
        analysis_hint.setStyleSheet("font-size: 11px;")
        ai_layout.addWidget(analysis_hint)

        self.prompt_slot_combo = QComboBox()
        self.prompt_slot_combo.setMinimumWidth(140)
        self.prompt_slot_combo.setToolTip(
            "选择一个附加 Prompt 槽位；默认不选。当前选择会自动记住。"
        )
        self.prompt_slot_combo.currentIndexChanged.connect(self.on_prompt_slot_changed)
        ai_layout.addWidget(self.prompt_slot_combo)

        ai_action_layout = QHBoxLayout()
        ai_action_layout.setContentsMargins(0, 0, 0, 0)
        ai_action_layout.setSpacing(6)
        self.ai_btn = QPushButton("AI 优化")
        self.ai_btn.setProperty("accent", True)
        self.ai_btn.clicked.connect(self.on_ai_rewrite)
        ai_action_layout.addWidget(self.ai_btn)

        self.analysis_btn = QPushButton("分析记忆")
        self.analysis_btn.setToolTip(
            "重新调用记忆分析模型，为当前文本生成标题、摘要、标签、建议分类和备注建议。"
        )
        self.analysis_btn.clicked.connect(self.on_memory_analysis)
        ai_action_layout.addWidget(self.analysis_btn)
        ai_layout.addLayout(ai_action_layout)

        self.analysis_stack = QStackedWidget()
        self.analysis_stack.setMinimumHeight(180)
        self.analysis_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.analysis_empty_state = QLabel("选择一条历史记录后，这里会显示结构化记忆面板。")
        self.analysis_empty_state.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.analysis_empty_state.setWordWrap(True)
        self.analysis_empty_state.setStyleSheet(
            "color: #7E8A98; border: 1px dashed #3A414A; background: #14181D; padding: 24px; border-radius: 8px;"
        )

        self.analysis_scroll = QScrollArea()
        self.analysis_scroll.setWidgetResizable(True)
        self.analysis_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.analysis_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.analysis_scroll.viewport().setStyleSheet("background: transparent;")

        self.analysis_content = QWidget()
        self.analysis_content.setStyleSheet("background: transparent;")
        analysis_content_layout = QVBoxLayout(self.analysis_content)
        analysis_content_layout.setContentsMargins(0, 0, 0, 0)
        analysis_content_layout.setSpacing(6)

        for key, title in [
            ("title", "标题"),
            ("summary", "摘要"),
            ("tags", "标签"),
            ("category", "建议分类"),
            ("content_kind", "内容类型"),
            ("importance", "重要性"),
            ("next_action", "下一步"),
            ("note", "备注建议"),
            ("model", "模型事实"),
            ("status", "运行状态"),
        ]:
            analysis_content_layout.addWidget(self._build_analysis_card(key, title))
        analysis_content_layout.addStretch()

        self.analysis_scroll.setWidget(self.analysis_content)
        self.analysis_stack.addWidget(self.analysis_empty_state)
        self.analysis_stack.addWidget(self.analysis_scroll)
        ai_layout.addWidget(self.analysis_stack, 1)
        return ai_widget

    def _build_analysis_card(self, key, title):
        card = QFrame()
        card.setProperty("analysisCard", True)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(10, 8, 10, 8)
        card_layout.setSpacing(4)

        title_label = QLabel(title)
        title_label.setProperty("role", "fieldTitle")

        value_label = QLabel("暂无")
        value_label.setWordWrap(True)
        value_label.setProperty("role", "analysisValue")
        value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        card_layout.addWidget(title_label)
        card_layout.addWidget(value_label)
        self._analysis_value_labels[key] = value_label
        return card

    def _build_data_management_page(self):
        page = QWidget()
        page.setProperty("panel", True)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.addWidget(self._section_label("数据管理"))
        header.addStretch()
        refresh_btn = QPushButton("刷新")
        refresh_btn.clicked.connect(self.refresh_data_management)
        header.addWidget(refresh_btn)
        layout.addLayout(header)

        self.data_summary_label = QLabel("正在读取数据概况。")
        self.data_summary_label.setWordWrap(True)
        self.data_summary_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.data_summary_label.setStyleSheet(
            "color: #DDE3EA; background: #14181D; border: 1px solid #303741; border-radius: 8px; padding: 10px;"
        )
        layout.addWidget(self.data_summary_label)

        path_header = QHBoxLayout()
        path_header.addWidget(self._section_label("路径"))
        path_header.addStretch()
        open_data_btn = QPushButton("打开数据目录")
        open_data_btn.clicked.connect(self.open_data_directory)
        path_header.addWidget(open_data_btn)
        layout.addLayout(path_header)

        self.data_path_label = QLabel("暂无路径信息。")
        self.data_path_label.setWordWrap(True)
        self.data_path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.data_path_label.setProperty("role", "muted")
        layout.addWidget(self.data_path_label)

        action_header = QLabel("清理前建议先备份；以下清理默认保留收藏和置顶。")
        action_header.setWordWrap(True)
        action_header.setProperty("role", "muted")
        layout.addWidget(action_header)

        action_layout = QHBoxLayout()
        backup_btn = QPushButton("备份数据")
        backup_btn.setProperty("accent", True)
        backup_btn.clicked.connect(self.backup_data)
        action_layout.addWidget(backup_btn)

        clear_non_favorite_btn = QPushButton("清理非常用")
        clear_non_favorite_btn.clicked.connect(lambda: self.clear_items_by_scope("non_favorite"))
        action_layout.addWidget(clear_non_favorite_btn)

        clear_old_btn = QPushButton("清理30天前")
        clear_old_btn.clicked.connect(lambda: self.clear_items_by_scope("old"))
        action_layout.addWidget(clear_old_btn)

        clear_images_btn = QPushButton("清理图片")
        clear_images_btn.clicked.connect(lambda: self.clear_items_by_scope("images"))
        action_layout.addWidget(clear_images_btn)

        action_layout.addStretch()
        layout.addLayout(action_layout)
        layout.addStretch()
        return page

    def _build_footer(self):
        footer = QWidget()
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(0, 0, 0, 0)
        footer_layout.setSpacing(10)

        self.copy_btn = QPushButton("复制")
        self.copy_btn.clicked.connect(self.copy_selected_item)
        footer_layout.addWidget(self.copy_btn)

        self.paste_btn = QPushButton("复制并粘贴")
        self.paste_btn.setProperty("accent", True)
        self.paste_btn.clicked.connect(self.paste_selected_item)
        footer_layout.addWidget(self.paste_btn)

        self.save_btn = QPushButton("另存图片")
        self.save_btn.clicked.connect(self.save_selected_image)
        footer_layout.addWidget(self.save_btn)

        self.auto_popup_check = QCheckBox()
        self.auto_popup_check.setProperty("footerSwitch", True)
        self.auto_popup_check.setToolTip(
            "开启后，复制新内容会主动显示主面板。关闭后只后台记录，可通过快捷键或托盘打开。"
        )
        self.auto_popup_check.stateChanged.connect(self._on_auto_popup_check_changed)
        footer_layout.addWidget(self.auto_popup_check)
        self._sync_auto_popup_check()

        self.status_label = QLabel("等待新的剪切板内容。")
        self.status_label.setStyleSheet("color: #8FC7FF;")
        footer_layout.addWidget(self.status_label, 1)

        self.size_grip = QSizeGrip(self.container)
        self.size_grip.setToolTip("拖动这里调整窗口大小")
        footer_layout.addWidget(self.size_grip, 0, Qt.AlignmentFlag.AlignRight)
        return footer

    def _section_label(self, text):
        label = QLabel(text)
        label.setProperty("role", "sectionTitle")
        return label

    def open_assistant(self):
        try:
            if self.assistant_dialog is None:
                from discovery import AssistantDialog
                dialog = AssistantDialog(self.clipboard_mgr)
                dialog.locate_requested.connect(self.locate_entry)
                dialog.destroyed.connect(self._forget_assistant)
                self.assistant_dialog = dialog
            self.assistant_dialog.showNormal()
            self.assistant_dialog.raise_()
            self.assistant_dialog.activateWindow()
        except Exception as exc:
            QMessageBox.warning(self, '智能检索暂时不可用', str(exc))

    def _forget_assistant(self):
        self.assistant_dialog = None

    def locate_entry(self, item_id):
        item = self.clipboard_mgr.store.get_item(item_id)
        if self.assistant_dialog is not None:
            self.assistant_dialog.hide()
        self.show_panel()
        if not item:
            self._set_status('该记录已不存在，请重新搜索。')
            return
        self._located_id = item_id
        self.history_view_btn.setText('返回列表')
        self._sync_history_rows([item])
        self.load_more_btn.hide()
        self._set_status('已定位检索结果，点击“返回列表”恢复原筛选。')

    def _back_to_history(self):
        self._set_workspace_mode('history')
        if self._located_id is not None:
            self._located_id = None
            self.history_view_btn.setText('历史整理')
            self.load_history()

    def load_history(self):
        if self._updating_filter_combo:
            return
        if self._located_id is not None:
            item = self.clipboard_mgr.store.get_item(self._located_id)
            if item:
                self._sync_history_rows([item])
                self.load_more_btn.hide()
                return
            self._located_id = None
            self.history_view_btn.setText('历史整理')

        if self._history_dirty:
            self.reload_categories()
        filters = dict(
            query=self.search_edit.text().strip(),
            category_id=self.category_filter_combo.currentData(),
            item_type=self.type_filter_combo.currentData() or "all",
            favorite_only=self.favorite_filter_check.isChecked(),
            limit=self._history_limit + 1,
        )
        store = getattr(self.clipboard_mgr, "store", None)
        if store is not None:
            items = store.list_items(**filters, load_images=False)
        else:
            items = list(self.clipboard_mgr.get_history(**filters))
        self._history_dirty = False
        self._has_more_history = len(items) > self._history_limit
        self._sync_history_rows(items[: self._history_limit])
        self._sync_load_more_state()

    def _sync_history_rows(self, items):
        selected = self._selected_item()
        selected_id = selected.get("id") if selected else None
        scroll_bar = self.list_widget.verticalScrollBar()
        scroll_position = scroll_bar.value()
        visible_ids = {item["id"] for item in items}
        existing_rows = {}
        with QSignalBlocker(self.list_widget):
            for row in reversed(range(self.list_widget.count())):
                row_item = self.list_widget.item(row)
                item_id = (row_item.data(Qt.ItemDataRole.UserRole) or {}).get("id")
                if item_id in visible_ids:
                    existing_rows[item_id] = row_item
                else:
                    self.list_widget.takeItem(row)

            target_row = 0
            for row, item in enumerate(items):
                row_item = existing_rows.get(item["id"])
                if row_item is None:
                    self.list_widget.insertItem(row, self._build_list_item(item))
                else:
                    old_row = self.list_widget.row(row_item)
                    if old_row != row:
                        self.list_widget.insertItem(row, self.list_widget.takeItem(old_row))
                    if row_item.data(Qt.ItemDataRole.UserRole) != item:
                        self._update_list_item(row_item, item)
                if item["id"] == selected_id:
                    target_row = row

            if items:
                self.list_widget.setCurrentRow(target_row)
            scroll_bar.setValue(scroll_position)

        current = self._selected_item()
        if current != selected or current is None:
            self._render_item_detail(current)
        else:
            self._sync_action_state(current)

    def _set_workspace_mode(self, mode: str):
        if mode == "data":
            self.workspace_stack.setCurrentIndex(1)
            self.refresh_data_management()
        else:
            self.workspace_stack.setCurrentIndex(0)
            if mode == "ai":
                self.work_splitter.setSizes([260, 420])
            else:
                self.work_splitter.setSizes([420, 260])
        for button, button_mode in (
            (self.history_view_btn, "history"),
            (self.ai_view_btn, "ai"),
            (self.data_view_btn, "data"),
        ):
            button.setProperty("accent", button_mode == mode)
            button.style().unpolish(button)
            button.style().polish(button)

    def show_data_management(self):
        self.show_panel()
        self._set_workspace_mode("data")

    def _on_filter_changed(self):
        if self._updating_filter_combo:
            return
        self._located_id = None
        self.history_view_btn.setText('历史整理')
        self._history_limit = self.HISTORY_DISPLAY_LIMIT
        self.load_history()

    def load_more_history(self):
        self._history_limit += self.HISTORY_DISPLAY_LIMIT
        self.load_history()

    def on_history_event(self, event, item=None):
        if event == "status":
            message = item.get("message", "") if isinstance(item, dict) else ""
            if message:
                self._set_status(message)
            return

        if event == "clear":
            self._history_limit = self.HISTORY_DISPLAY_LIMIT
            self._history_dirty = True
            if self.isVisible():
                self.load_history()
            self._set_status("历史已清空。")
            return

        if event in {"add", "update", "delete"}:
            self._history_dirty = True
            if self.isVisible():
                self.load_history()
        if event == "add" and item is not None and item.get("source_kind") == "clipboard":
            self._set_recent_capture_status(item)
            if self.auto_popup_enabled:
                self.show_panel()

    def _build_list_item(self, item):
        list_item = QListWidgetItem()
        self._update_list_item(list_item, item)
        return list_item

    def _update_list_item(self, list_item, item):
        list_item.setText(self._build_item_text(item))
        list_item.setToolTip(self._build_item_tooltip(item))
        list_item.setData(Qt.ItemDataRole.UserRole, item)

    def _build_item_text(self, item):
        time_text = datetime.fromtimestamp(item["timestamp"]).strftime("%H:%M:%S")
        category_name = item.get("category_name") or "未分类"
        type_emoji = self._item_type_emoji(item)
        status_badges = self._item_status_badges(item)

        if item["type"] == "image":
            prefix = f"{type_emoji} {category_name}"
            title = f"{item['width']} x {item['height']}"
            detail = item.get("note") or "支持复制回剪切板与另存为图片文件"
        else:
            prefix = f"{type_emoji} {category_name}"
            content = item["content"].replace("\n", " ").strip()
            analysis_title = (item.get("analysis_title") or "").strip()
            analysis_summary = (item.get("analysis_summary") or "").strip()
            title_source = analysis_title or content
            title = title_source[:24] + ("..." if len(title_source) > 24 else "")
            detail_source = item.get("note") or analysis_summary or content
            detail = detail_source[:60] + ("..." if len(detail_source) > 60 else "")

        if status_badges:
            detail = f"{status_badges} {detail}"
        return f"{prefix}  {title}\n{time_text}  {detail}"

    def _build_item_tooltip(self, item):
        time_text = datetime.fromtimestamp(item["timestamp"]).strftime("%Y-%m-%d %H:%M:%S")
        prefix = self._item_type_emoji(item)
        category_name = item.get("category_name") or "未分类"
        if item["type"] == "image":
            title = f"{item['width']} x {item['height']}"
            detail = item.get("note") or "支持复制回剪切板与另存为图片文件"
        else:
            content = item["content"].replace("\n", " ").strip()
            analysis_title = (item.get("analysis_title") or "").strip()
            analysis_summary = (item.get("analysis_summary") or "").strip()
            title_source = analysis_title or content
            title = title_source[:48] + ("..." if len(title_source) > 48 else "")
            detail = item.get("note") or analysis_summary or content
        status_badges = self._item_status_badges(item)
        header = f"{prefix} {category_name} · {title}"
        if status_badges:
            header = f"{header} · {status_badges}"
        return f"{header}\n{time_text}\n{detail}"

    def _item_type_emoji(self, item):
        if item.get("type") == "image":
            return "🖼️"
        if item.get("source_kind") == "ai_result":
            return "✨"
        return "📝"

    def _item_status_badges(self, item):
        badges = []
        if item.get("is_pinned"):
            badges.append("📌")
        if item.get("is_favorite"):
            badges.append("⭐")
        if item.get("note"):
            badges.append("🗒️")
        return " ".join(badges)

    def on_current_item_changed(self, current, previous):
        del previous
        item = current.data(Qt.ItemDataRole.UserRole) if current else None
        self._render_item_detail(item)

    def _render_item_detail(self, item):
        if not item:
            self._show_empty_state()
            return

        self._updating_detail = True
        category_index = self.detail_category_combo.findText(item.get("category_name") or "")
        if category_index >= 0:
            self.detail_category_combo.setCurrentIndex(category_index)
        else:
            self.detail_category_combo.setEditText(item.get("category_name") or "其他")
        self.note_edit.setPlainText(item.get("note") or "")
        self._updating_detail = False

        created_at = datetime.fromtimestamp(item["timestamp"]).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        source = {'ai_result': 'AI 改写', 'screenshot': '截图'}.get(item.get('source_kind'), '剪贴板')
        if item['type'] == 'image':
            self.meta_label.setText(f"{source}  ·  {item['width']} × {item['height']}  ·  {created_at}")
            self._render_analysis_summary(item)
            self._update_image_preview(item)
            self.preview_stack.setCurrentWidget(self.image_preview)
        else:
            self.meta_label.setText(f"{source}  ·  {len(item['content'])} 字符  ·  {created_at}")
            self._render_analysis_summary(item)
            self.text_preview.setPlainText(item["content"])
            self.preview_stack.setCurrentWidget(self.text_preview)

        self._sync_action_state(item)

    def _show_empty_state(self):
        self.meta_label.setText("当前还没有捕获到内容。")
        self._show_analysis_empty_state()
        self.preview_stack.setCurrentWidget(self.empty_state)
        self.note_edit.clear()
        self._update_header_summary()
        self._sync_load_more_state()
        self._sync_action_state(None)

    def _sync_action_state(self, item=None):
        current_item = item or self._selected_item()
        has_item = current_item is not None
        is_text = has_item and current_item["type"] == "text"
        is_image = has_item and current_item["type"] == "image"

        self.copy_btn.setEnabled(has_item)
        self.paste_btn.setEnabled(has_item)
        self.ai_btn.setEnabled(is_text)
        self.analysis_btn.setEnabled(has_item and is_text)
        self.save_btn.setEnabled(is_image)
        self.clear_btn.setEnabled(self.list_widget.count() > 0)
        self.apply_category_btn.setEnabled(has_item)
        self.favorite_btn.setEnabled(has_item)
        self.pin_btn.setEnabled(has_item)
        self.delete_btn.setEnabled(has_item)
        self.save_note_btn.setEnabled(has_item)
        self.note_edit.setEnabled(has_item)
        self.detail_category_combo.setEnabled(has_item)
        if has_item:
            self.favorite_btn.setText("取消收藏" if current_item.get("is_favorite") else "收藏")
            self.pin_btn.setText("取消置顶" if current_item.get("is_pinned") else "置顶")
        else:
            self.favorite_btn.setText("收藏")
            self.pin_btn.setText("置顶")
        self._update_header_summary(current_item)

    def _selected_item(self):
        current_item = self.list_widget.currentItem()
        if not current_item:
            return None
        return current_item.data(Qt.ItemDataRole.UserRole)

    def _update_header_summary(self, item=None):
        total_count = self.list_widget.count()
        favorite_count = 0
        image_count = 0
        text_count = 0
        for row in range(total_count):
            row_item = self.list_widget.item(row)
            if not row_item:
                continue
            row_data = row_item.data(Qt.ItemDataRole.UserRole) or {}
            if row_data.get("is_favorite"):
                favorite_count += 1
            if row_data.get("type") == "image":
                image_count += 1
            else:
                text_count += 1

        if not total_count:
            summary = "暂无历史"
        else:
            selected_type = "未选中"
            if item is None:
                item = self._selected_item()
            if item:
                selected_type = "图片" if item.get("type") == "image" else "文本"
                if item.get("is_favorite"):
                    selected_type += " · 收藏"
                if item.get("is_pinned"):
                    selected_type += " · 置顶"
            more_text = "+" if self._has_more_history else ""
            summary = f"当前显示 {total_count}{more_text} · 文本 {text_count} · 图片 {image_count} · 收藏 {favorite_count} · 当前 {selected_type}"

        self.header_summary_label.setText(summary)

    def _sync_load_more_state(self):
        if not hasattr(self, "load_more_btn"):
            return
        self.load_more_btn.setVisible(self._has_more_history or self._history_limit > self.HISTORY_DISPLAY_LIMIT)
        self.load_more_btn.setEnabled(self._has_more_history)
        self.load_more_btn.setText("加载更多" if self._has_more_history else "已显示全部")

    def _set_recent_capture_status(self, item):
        item_type = "图片" if item.get("type") == "image" else "文本"
        category = item.get("category_name") or "未分类"
        try:
            captured_at = datetime.fromtimestamp(item.get("timestamp") or 0).strftime("%H:%M:%S")
        except (TypeError, ValueError, OSError):
            captured_at = ""
        suffix = f" · {captured_at}" if captured_at else ""
        self._last_capture_text = f"最近捕获：{item_type} · {category}{suffix}"
        self._set_status(self._last_capture_text)

    def refresh_data_management(self):
        if not hasattr(self.clipboard_mgr, "data_summary"):
            self.data_summary_label.setText("当前运行层暂不支持数据统计。")
            return
        summary = self.clipboard_mgr.data_summary()
        total_size = summary.get("db_size", 0) + summary.get("assets_size", 0) + summary.get("thumbs_size", 0)
        self.data_summary_label.setText(
            "\n".join(
                [
                    f"总历史：{summary.get('total', 0)} 条",
                    f"文本：{summary.get('text', 0)} 条    图片：{summary.get('image', 0)} 条",
                    f"收藏：{summary.get('favorite', 0)} 条    置顶：{summary.get('pinned', 0)} 条",
                    f"已分析：{summary.get('analyzed', 0)} 条",
                    f"数据库：{self._format_size(summary.get('db_size', 0))}",
                    f"图片资产：{self._format_size(summary.get('assets_size', 0))}    缩略图：{self._format_size(summary.get('thumbs_size', 0))}",
                    f"合计：{self._format_size(total_size)}",
                ]
            )
        )
        self.data_path_label.setText(
            "\n".join(
                [
                    f"数据库：{summary.get('db_path', '')}",
                    f"原图：{summary.get('assets_dir', '')}",
                    f"缩略图：{summary.get('thumbs_dir', '')}",
                ]
            )
        )

    def open_data_directory(self):
        summary = self.clipboard_mgr.data_summary() if hasattr(self.clipboard_mgr, "data_summary") else {}
        db_path = summary.get("db_path")
        if not db_path:
            self._set_status("没有可打开的数据目录。")
            return
        try:
            keyboard.open_path(str(Path(db_path).parent))
            self._set_status("已打开数据目录。")
        except OSError as exc:
            self._set_status(f"打开数据目录失败：{exc}")

    def backup_data(self):
        if not hasattr(self.clipboard_mgr, "create_data_backup"):
            self._set_status("当前运行层暂不支持备份。")
            return
        default_name = f"win-clipboard-backup-{datetime.now().strftime('%Y%m%d-%H%M%S')}.zip"
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "备份剪贴板数据",
            default_name,
            "ZIP 备份 (*.zip)",
        )
        if not file_path:
            self._set_status("已取消备份。")
            return
        target = self.clipboard_mgr.create_data_backup(Path(file_path))
        self.refresh_data_management()
        self._set_status(f"数据已备份到：{target}")

    def clear_items_by_scope(self, scope: str):
        if not hasattr(self.clipboard_mgr, "clear_items_by_scope"):
            self._set_status("当前运行层暂不支持受控清理。")
            return
        titles = {
            "non_favorite": ("清理非收藏/非置顶历史", "将删除所有未收藏且未置顶的历史项。"),
            "old": ("清理30天前历史", "将删除30天前且未收藏、未置顶的历史项。"),
            "images": ("清理图片历史", "将删除未收藏、未置顶的图片历史和图片文件。"),
        }
        title, message = titles.get(scope, ("清理历史", "将删除匹配的历史项。"))
        result = QMessageBox.question(
            self,
            title,
            f"{message}\n\n建议先点击“备份数据”。确定继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if result != QMessageBox.StandardButton.Yes:
            self._set_status("已取消清理。")
            return
        deleted = self.clipboard_mgr.clear_items_by_scope(scope, older_than_days=30)
        self.reload_categories()
        self.load_history()
        self.refresh_data_management()
        self._set_status(f"清理完成：删除 {deleted} 条。")

    def _format_size(self, size: int) -> str:
        value = float(size or 0)
        for unit in ("B", "KB", "MB", "GB"):
            if value < 1024 or unit == "GB":
                return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
            value /= 1024
        return f"{value:.1f} GB"

    def copy_selected_item(self):
        item = self._selected_item()
        if not item:
            self._set_status("请先选择一个历史项。")
            return

        if item["type"] == "image":
            item = {**item, "image": self._selected_image(item)}
        self.clipboard_mgr.copy_item_to_clipboard(item)
        if item["type"] == "image":
            self._set_status("图片已复制回剪切板。")
        else:
            self._set_status("文本已复制回剪切板。")

    def paste_selected_item(self):
        item = self._selected_item()
        if not item:
            self._set_status("请先选择一个历史项。")
            return

        self.copy_selected_item()
        self.hide()
        QTimer.singleShot(150, lambda: keyboard.send("ctrl+v"))

    def on_item_double_clicked(self, item):
        del item
        self.paste_selected_item()

    def on_ai_rewrite(self):
        item = self._selected_item()
        if not item:
            self._set_status("请先选择一段文本。")
            return

        if item["type"] != "text":
            self._set_status("当前仅支持对文本执行 AI 优化。")
            return

        self.ai_btn.setEnabled(False)
        self.ai_btn.setText("正在优化...")
        self._pending_rewrite_source_id = item["id"]
        if self.prompt_slot_combo.currentData() == AppSettings.DEFAULT_SELECTED_SLOT_ID:
            self._set_status("AI 正在按默认 Prompt 优化文本，请稍候。")
        else:
            self._set_status(
                f"AI 正在按槽位“{self.prompt_slot_combo.currentText()}”优化文本，请稍候。"
            )

        self.rewrite_thread = AIRewriteThread(
            self.ai,
            item["content"],
            prompt_slot_id=self.prompt_slot_combo.currentData(),
        )
        self.rewrite_thread.finished_signal.connect(self.on_rewrite_finished)
        self.rewrite_thread.start()

    def on_rewrite_finished(self, new_content):
        self.ai_btn.setEnabled(True)
        self.ai_btn.setText("AI 优化")
        source_item_id = self._pending_rewrite_source_id
        self._pending_rewrite_source_id = None

        if self._looks_like_error(new_content):
            self._set_status(new_content)
            return

        result_item = self.clipboard_mgr.add_ai_result(
            new_content,
            source_item_id=source_item_id,
        )
        if result_item is not None:
            self.clipboard_mgr.copy_item_to_clipboard(result_item)
            self.list_widget.setCurrentRow(0)

        self._set_status("AI 优化完成，结果已复制到剪切板，可直接粘贴或继续修改。")

    def on_memory_analysis(self):
        item = self._selected_item()
        if not item:
            self._set_status("请先选择一个历史项。")
            return

        if item["type"] != "text":
            self._set_status("当前仅支持对文本执行记忆整理。")
            return

        if self.clipboard_mgr.request_item_analysis(item["id"], force=True):
            self._set_status("记忆整理已启动。")

    def save_selected_image(self):
        item = self._selected_item()
        if not item or item["type"] != "image":
            self._set_status("当前选中的不是图片。")
            return

        default_name = f"win-clipboard-image-{datetime.now().strftime('%Y%m%d-%H%M%S')}.png"
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "另存图片",
            default_name,
            "PNG 图片 (*.png);;JPEG 图片 (*.jpg *.jpeg);;BMP 图片 (*.bmp)",
        )
        if not file_path:
            self._set_status("已取消保存。")
            return

        if self._selected_image(item).save(file_path):
            self._set_status(f"图片已保存到：{file_path}")
        else:
            self._set_status("图片保存失败。")

    def reload_categories(self):
        current_filter = self.category_filter_combo.currentData()
        current_detail = self.detail_category_combo.currentText().strip()
        categories = self.clipboard_mgr.list_categories()

        self._updating_filter_combo = True
        self.category_filter_combo.blockSignals(True)
        self.category_filter_combo.clear()
        self.category_filter_combo.addItem("全部分类", None)
        for category in categories:
            self.category_filter_combo.addItem(category["name"], category["id"])
        filter_index = self.category_filter_combo.findData(current_filter)
        self.category_filter_combo.setCurrentIndex(filter_index if filter_index >= 0 else 0)
        self.category_filter_combo.blockSignals(False)
        self._updating_filter_combo = False

        self.detail_category_combo.blockSignals(True)
        self.detail_category_combo.clear()
        for category in categories:
            self.detail_category_combo.addItem(category["name"], category["id"])
        if current_detail:
            detail_index = self.detail_category_combo.findText(current_detail)
            if detail_index >= 0:
                self.detail_category_combo.setCurrentIndex(detail_index)
            else:
                self.detail_category_combo.setEditText(current_detail)
        self.detail_category_combo.blockSignals(False)

    def apply_selected_category(self):
        item = self._selected_item()
        if not item:
            self._set_status("请先选择一个历史项。")
            return

        category_name = self.detail_category_combo.currentText().strip()
        if not category_name:
            self._set_status("分类名称不能为空。")
            return

        updated = self.clipboard_mgr.update_item_category(item["id"], category_name)
        self._replace_selected_item(updated)
        self.reload_categories()
        self.load_history()
        self._set_status(f"已改为分类：{updated.get('category_name') or category_name}")

    def save_selected_note(self):
        item = self._selected_item()
        if not item:
            self._set_status("请先选择一个历史项。")
            return

        updated = self.clipboard_mgr.update_item_note(item["id"], self.note_edit.toPlainText())
        self._replace_selected_item(updated)
        self.load_history()
        self._set_status("备注已保存。")

    def toggle_selected_favorite(self):
        item = self._selected_item()
        if not item:
            self._set_status("请先选择一个历史项。")
            return

        updated = self.clipboard_mgr.set_item_favorite(
            item["id"],
            not item.get("is_favorite", False),
        )
        self._replace_selected_item(updated)
        self.load_history()
        self._set_status("已收藏。" if updated.get("is_favorite") else "已取消收藏。")

    def toggle_selected_pinned(self):
        item = self._selected_item()
        if not item:
            self._set_status("请先选择一个历史项。")
            return

        updated = self.clipboard_mgr.set_item_pinned(
            item["id"],
            not item.get("is_pinned", False),
        )
        self._replace_selected_item(updated)
        self.load_history()
        self._set_status("已置顶。" if updated.get("is_pinned") else "已取消置顶。")

    def delete_selected_item(self):
        item = self._selected_item()
        if not item:
            self._set_status("请先选择一个历史项。")
            return

        result = QMessageBox.question(
            self,
            "删除历史项",
            "确定要删除当前选中的历史项吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if result != QMessageBox.StandardButton.Yes:
            self._set_status("已取消删除。")
            return

        self.clipboard_mgr.delete_item(item["id"])
        self.load_history()
        self._set_status("历史项已删除。")

    def _replace_selected_item(self, item):
        current = self.list_widget.currentItem()
        if not current or not item:
            return
        current.setData(Qt.ItemDataRole.UserRole, item)
        current.setText(self._build_item_text(item))
        self._render_item_detail(item)

    def _show_analysis_empty_state(self):
        if hasattr(self, "analysis_stack"):
            self.analysis_stack.setCurrentWidget(self.analysis_empty_state)

    def _set_analysis_values(self, values):
        for key, label in self._analysis_value_labels.items():
            text = str(values.get(key, "") or "").strip()
            label.setText(text or "暂无")
        self.analysis_stack.setCurrentWidget(self.analysis_scroll)
        self.analysis_scroll.verticalScrollBar().setValue(0)

    def _format_tag_list(self, tags):
        if not isinstance(tags, list):
            return ""
        cleaned = []
        for tag in tags:
            text = str(tag or "").strip()
            if text and text not in cleaned:
                cleaned.append(text)
        return "、".join(cleaned[:8])

    def _format_model_facts(self, item):
        analysis_json = item.get("analysis_json") or {}
        provider = (item.get("analysis_provider") or "").strip()
        requested_model = (item.get("analysis_requested_model") or "").strip()
        actual_model = (item.get("analysis_actual_model") or "").strip()
        duration_ms = item.get("analysis_duration_ms") or 0
        confidence = analysis_json.get("confidence")

        parts = []
        if provider:
            parts.append(f"提供方：{provider}")
        if requested_model:
            parts.append(f"请求模型：{requested_model}")
        if actual_model:
            parts.append(f"实际返回：{actual_model}")
        if requested_model or actual_model:
            tool_calls_text = "是" if item.get("analysis_tool_calls_supported") else "否"
            parts.append(f"tool_calls：{tool_calls_text}")
        if duration_ms:
            parts.append(f"耗时：{duration_ms} ms")
        if confidence not in (None, ""):
            try:
                parts.append(f"置信度：{float(confidence):.2f}")
            except (TypeError, ValueError):
                pass
        if item.get("analysis_created_at"):
            created_at = datetime.fromtimestamp(item["analysis_created_at"]).strftime(
                "%Y-%m-%d %H:%M:%S"
            )
            parts.append(f"分析时间：{created_at}")

        return "\n".join(parts) if parts else "未运行分析"

    def _format_status_text(self, item, has_analysis):
        status = (item.get("analysis_status") or "").strip()
        error_text = (item.get("analysis_error_text") or "").strip()
        if not status:
            status = "ok" if has_analysis else "未分析"
        status = {
            "ok": "已完成",
            "error": "分析失败",
            "disabled": "记忆分析已关闭",
            "missing_api_key": "缺少 API Key",
            "empty_text": "文本为空",
        }.get(status, status)
        if error_text:
            return f"{status}\n错误：{error_text}"
        return status

    def _analysis_values_for_image(self, item):
        category = item.get("category_name") or "图片"
        width = item.get("width") or 0
        height = item.get("height") or 0
        note = (item.get("note") or "").strip()
        return {
            "title": "图片记忆项",
            "summary": (
                f"原图和缩略图已保存，尺寸 {width} x {height}。"
                "当前版本暂不自动 OCR / 多模态描述。"
            ),
            "tags": "图片、原图、缩略图",
            "category": f"当前分类：{category}（图片分析暂未自动建议）",
            "content_kind": "image",
            "importance": "待判断",
            "next_action": "可先手动补备注；后续接入 OCR 或视觉模型后自动生成图像文本线索。",
            "note": note or "建议补充图片用途、来源或后续处理动作，方便以后翻找。",
            "model": "未运行 LLM；OCR / 视觉模型接口已预留。",
            "status": "图片资产已落盘。",
        }

    def _analysis_values_for_text(self, item):
        title = (item.get("analysis_title") or "").strip()
        summary = (item.get("analysis_summary") or "").strip()
        tags = self._format_tag_list(item.get("analysis_tags") or [])
        category = (item.get("analysis_suggested_category") or "").strip()
        content_kind = (item.get("analysis_content_kind") or "").strip()
        importance = (item.get("analysis_importance") or "").strip()
        next_action = (item.get("analysis_next_action") or "").strip()
        note = (item.get("analysis_note_suggestion") or "").strip()

        has_analysis = any(
            [
                title,
                summary,
                tags,
                category,
                content_kind,
                importance,
                next_action,
                note,
                item.get("analysis_status"),
                item.get("analysis_error_text"),
            ]
        )

        if not has_analysis:
            current_category = item.get("category_name") or "未分类"
            return {
                "title": "未生成",
                "summary": "点击“分析记忆”后，会生成标题、摘要、标签、建议分类、下一步和备注建议。",
                "tags": "暂无",
                "category": f"暂无（当前分类：{current_category}）",
                "content_kind": "text",
                "importance": "待判断",
                "next_action": "需要整理时，配置 LLM 设置后手动点击“分析记忆”。",
                "note": (item.get("note") or "").strip() or "可先手动写备注，备注也会进入搜索。",
                "model": "未运行分析",
                "status": "未分析",
            }

        if not title:
            title = "未生成"
        if not summary and item.get("analysis_status") and item.get("analysis_status") != "ok":
            summary = "记忆分析未完成，请检查 LLM 设置或日志。"

        return {
            "title": title,
            "summary": summary,
            "tags": tags,
            "category": category,
            "content_kind": content_kind,
            "importance": importance,
            "next_action": next_action,
            "note": note,
            "model": self._format_model_facts(item),
            "status": self._format_status_text(item, has_analysis=True),
        }

    def _render_analysis_summary(self, item):
        if not item:
            self._show_analysis_empty_state()
            return

        if item.get("type") == "image":
            self._set_analysis_values(self._analysis_values_for_image(item))
            return

        self._set_analysis_values(self._analysis_values_for_text(item))

    def prompt_clear_history(self):
        if not self.list_widget.count():
            self._set_status("当前没有可清理的历史。")
            return

        total_count = self.list_widget.count()
        if hasattr(self.clipboard_mgr, "data_summary"):
            try:
                total_count = int(self.clipboard_mgr.data_summary().get("total", total_count))
            except (TypeError, ValueError):
                pass
        result = QMessageBox.question(
            self,
            "清空历史",
            f"确定要清空数据库中的全部剪贴板历史吗？\n\n当前约 {total_count} 条历史会被删除，用户改分类形成的纠偏规则会保留。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if result == QMessageBox.StandardButton.Yes:
            self.clipboard_mgr.clear_history()

    def _sync_auto_popup_check(self):
        if not hasattr(self, "auto_popup_check"):
            return

        self._updating_auto_popup_check = True
        self.auto_popup_check.blockSignals(True)
        self.auto_popup_check.setChecked(self.auto_popup_enabled)
        self.auto_popup_check.setText(
            f"复制后弹出：{'开' if self.auto_popup_enabled else '关'}"
        )
        self.auto_popup_check.blockSignals(False)
        self._updating_auto_popup_check = False

    def _on_auto_popup_check_changed(self, _state):
        if self._updating_auto_popup_check:
            return

        enabled = self.auto_popup_check.isChecked()
        self.set_auto_popup_enabled(enabled, announce=True)
        self.auto_popup_changed.emit(enabled)

    def set_auto_popup_enabled(self, enabled, announce: bool = False):
        self.auto_popup_enabled = bool(enabled)
        self._sync_auto_popup_check()
        if announce:
            state_text = "已开启" if self.auto_popup_enabled else "已关闭"
            self._set_status(f"复制后自动弹出：{state_text}")

    def reload_prompt_options(self):
        prompt_settings = AppSettings.load_prompt_settings()
        current_selection = prompt_settings["selected_slot_id"]
        available_slots = AppSettings.get_available_prompt_slots()

        self._updating_prompt_combo = True
        self.prompt_slot_combo.blockSignals(True)
        self.prompt_slot_combo.clear()
        self.prompt_slot_combo.addItem("默认", AppSettings.DEFAULT_SELECTED_SLOT_ID)
        for slot in available_slots:
            self.prompt_slot_combo.addItem(slot["name"], slot["id"])

        selected_index = self.prompt_slot_combo.findData(current_selection)
        if selected_index < 0:
            selected_index = 0
        self.prompt_slot_combo.setCurrentIndex(selected_index)
        self.prompt_slot_combo.blockSignals(False)
        self._updating_prompt_combo = False

    def on_prompt_slot_changed(self, index):
        if self._updating_prompt_combo or index < 0:
            return

        slot_id = self.prompt_slot_combo.itemData(index)
        saved_slot_id = AppSettings.set_selected_slot_id(slot_id)
        if saved_slot_id == AppSettings.DEFAULT_SELECTED_SLOT_ID:
            self._set_status("AI 优化已切换为默认 Prompt。")
            return

        self._set_status(f"AI 优化已切换为槽位：{self.prompt_slot_combo.currentText()}")

    def show_panel(self):
        if self._history_dirty:
            self.load_history()
        if self.list_widget.count() and self.list_widget.currentRow() < 0:
            self.list_widget.setCurrentRow(0)

        # 如果有保存的几何信息，直接恢复；否则跟随鼠标
        if self._has_saved_geometry:
            pass  # 位置已在 _restore_geometry 中设定
        else:
            pos = QCursor.pos()
            available = QGuiApplication.primaryScreen().availableGeometry()
            x = max(available.left(), min(pos.x() - 260, available.right() - self.width()))
            y = max(available.top(), min(pos.y() - 120, available.bottom() - self.height()))
            self.move(x, y)

        self.show()
        self.raise_()
        self.activateWindow()
        self._set_workspace_mode("history")

    def eventFilter(self, watched, event):
        if watched in self._resize_widgets and self._handle_resize_event(watched, event):
            return True

        if watched in self._move_widgets and self._handle_move_event(event):
            return True

        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        item = self._selected_item()
        if item and item["type"] == "image":
            self._update_image_preview(item)

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            event.accept()
            return

        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.paste_selected_item()
            event.accept()
            return

        super().keyPressEvent(event)

    def hideEvent(self, event):
        self._save_geometry()
        super().hideEvent(event)

    def showEvent(self, event):
        self._ensure_visible_on_screen()
        super().showEvent(event)

    # ------------------------------------------------------------------
    #  内部方法: 窗口边缘拖拽调整大小
    # ------------------------------------------------------------------
    def _detect_edge(self, pos, rect=None):
        """检测鼠标是否处于窗口边缘，返回方向字符串或 None。"""
        m = self.EDGE_MARGIN
        rect = rect or self.rect()
        x, y = pos.x(), pos.y()

        on_left = x <= rect.left() + m
        on_right = x >= rect.right() - m
        on_top = y <= rect.top() + m
        on_bottom = y >= rect.bottom() - m

        if on_top and on_left:
            return "top-left"
        if on_top and on_right:
            return "top-right"
        if on_bottom and on_left:
            return "bottom-left"
        if on_bottom and on_right:
            return "bottom-right"
        if on_left:
            return "left"
        if on_right:
            return "right"
        if on_top:
            return "top"
        if on_bottom:
            return "bottom"
        return None

    def _update_cursor(self, edge):
        from PyQt6.QtCore import Qt as _Qt
        cursors = {
            "left": _Qt.CursorShape.SizeHorCursor,
            "right": _Qt.CursorShape.SizeHorCursor,
            "top": _Qt.CursorShape.SizeVerCursor,
            "bottom": _Qt.CursorShape.SizeVerCursor,
            "top-left": _Qt.CursorShape.SizeFDiagCursor,
            "bottom-right": _Qt.CursorShape.SizeFDiagCursor,
            "top-right": _Qt.CursorShape.SizeBDiagCursor,
            "bottom-left": _Qt.CursorShape.SizeBDiagCursor,
        }
        if edge and edge in cursors:
            self.setCursor(cursors[edge])
        else:
            self.unsetCursor()

    def _do_resize(self, global_pos):
        if self._resize_start_pos is None or self._resize_start_geometry is None:
            return

        delta = global_pos - self._resize_start_pos
        geo = QRect(self._resize_start_geometry)
        min_w, min_h = 560, 420

        edge = self._resize_edge
        if "right" in edge:
            geo.setWidth(max(min_w, self._resize_start_geometry.width() + delta.x()))
        if "bottom" in edge:
            geo.setHeight(max(min_h, self._resize_start_geometry.height() + delta.y()))
        if "left" in edge:
            new_left = min(
                self._resize_start_geometry.right() - min_w,
                self._resize_start_geometry.left() + delta.x(),
            )
            geo.setLeft(new_left)
        if "top" in edge:
            new_top = min(
                self._resize_start_geometry.bottom() - min_h,
                self._resize_start_geometry.top() + delta.y(),
            )
            geo.setTop(new_top)

        self.setGeometry(geo)

    def _register_interaction_widgets(self):
        self._resize_widgets = {self, self.container}
        self._move_widgets = {
            self.header_bar,
            self.header_text,
            self.title_label,
            self.subtitle_label,
        }

        for widget in self._resize_widgets | self._move_widgets:
            widget.setMouseTracking(True)
            widget.installEventFilter(self)

    def _handle_resize_event(self, watched, event):
        event_type = event.type()

        if event_type == QEvent.Type.Leave and self._resize_edge is None:
            self.unsetCursor()
            return False

        local_pos = self._map_event_pos_to_self(watched, event)
        if local_pos is None:
            return False

        edge_rect = self.rect() if watched is self else self.container.geometry()
        edge = self._detect_edge(local_pos, edge_rect)

        if event_type in (QEvent.Type.MouseMove, QEvent.Type.HoverMove):
            if self._resize_edge and hasattr(event, "buttons") and event.buttons() & Qt.MouseButton.LeftButton:
                self._do_resize(event.globalPosition().toPoint())
                return True

            self._update_cursor(edge)
            return edge is not None

        if event_type == QEvent.Type.MouseButtonPress:
            if event.button() == Qt.MouseButton.LeftButton and edge:
                self._resize_edge = edge
                self._resize_start_pos = event.globalPosition().toPoint()
                self._resize_start_geometry = QRect(self.geometry())
                return True

        if event_type == QEvent.Type.MouseButtonRelease:
            if event.button() == Qt.MouseButton.LeftButton and self._resize_edge:
                self._resize_edge = None
                self._resize_start_pos = None
                self._resize_start_geometry = None
                self.unsetCursor()
                return True

        return False

    def _handle_move_event(self, event):
        if self._resize_edge:
            return False

        event_type = event.type()
        if event_type == QEvent.Type.MouseButtonPress:
            if event.button() == Qt.MouseButton.LeftButton:
                self._move_drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                return True

        if event_type == QEvent.Type.MouseMove:
            if self._move_drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
                self.move(event.globalPosition().toPoint() - self._move_drag_offset)
                return True

        if event_type == QEvent.Type.MouseButtonRelease:
            if event.button() == Qt.MouseButton.LeftButton and self._move_drag_offset is not None:
                self._move_drag_offset = None
                return True

        return False

    def _map_event_pos_to_self(self, watched, event):
        if not hasattr(event, "position"):
            return None

        local_point = event.position().toPoint()
        if watched is self:
            return local_point

        return watched.mapTo(self, local_point)

    # ------------------------------------------------------------------
    #  内部方法: 窗口几何持久化
    # ------------------------------------------------------------------
    def _save_geometry(self):
        geo = self.geometry()
        self._settings.setValue("panel/x", geo.x())
        self._settings.setValue("panel/y", geo.y())
        self._settings.setValue("panel/width", geo.width())
        self._settings.setValue("panel/height", geo.height())
        self._settings.setValue("panel/geometry_version", self.GEOMETRY_VERSION)
        self._save_splitter_sizes()
        self._settings.sync()

    def _restore_geometry(self):
        x = self._settings.value("panel/x", None)
        if x is None:
            self._has_saved_geometry = False
            return
        try:
            x = int(x)
            y = int(self._settings.value("panel/y", 100))
            w = int(self._settings.value("panel/width", 700))
            h = int(self._settings.value("panel/height", 500))
            version = int(self._settings.value("panel/geometry_version", 0))
        except (TypeError, ValueError):
            self._has_saved_geometry = False
            return

        if version < self.GEOMETRY_VERSION:
            w = min(w, 760)
            h = min(h, 520)

        self.setGeometry(self._clamp_geometry_to_screen(QRect(x, y, w, h)))
        self._has_saved_geometry = True

    def _save_splitter_sizes(self, *args):
        del args
        main_sizes = self.splitter.sizes()
        if len(main_sizes) >= 2:
            self._settings.setValue("panel/splitter_left", main_sizes[0])
            self._settings.setValue("panel/splitter_right", main_sizes[1])

        if hasattr(self, "work_splitter"):
            work_sizes = self.work_splitter.sizes()
            if len(work_sizes) >= 2:
                self._settings.setValue("panel/work_splitter_original", work_sizes[0])
                self._settings.setValue("panel/work_splitter_ai", work_sizes[1])

    def _restore_splitter_sizes(self):
        try:
            version = int(self._settings.value("panel/geometry_version", 0))
        except (TypeError, ValueError):
            version = 0
        if version < self.GEOMETRY_VERSION:
            return

        left = self._settings.value("panel/splitter_left", None)
        right = self._settings.value("panel/splitter_right", None)
        if left is not None and right is not None:
            try:
                left = int(left)
                right = int(right)
            except (TypeError, ValueError):
                left = right = 0
            if left > 0 and right > 0:
                self.splitter.setSizes([left, right])

        original = self._settings.value("panel/work_splitter_original", None)
        ai = self._settings.value("panel/work_splitter_ai", None)
        if original is None or ai is None or not hasattr(self, "work_splitter"):
            return

        try:
            original = int(original)
            ai = int(ai)
        except (TypeError, ValueError):
            return

        if original > 0 and ai > 0:
            self.work_splitter.setSizes([original, ai])

    def _available_geometry(self):
        screen = QGuiApplication.primaryScreen()
        return screen.availableGeometry() if screen else QRect(0, 0, 1280, 720)

    def _clamp_geometry_to_screen(self, geometry: QRect, keep_size: bool = False) -> QRect:
        available = self._available_geometry()
        margin = 12
        max_width = max(self.minimumWidth(), available.width() - margin * 2)
        max_height = max(self.minimumHeight(), available.height() - margin * 2)

        width = geometry.width() if keep_size else min(geometry.width(), max_width)
        height = geometry.height() if keep_size else min(geometry.height(), max_height)
        width = min(width, available.width() - margin * 2)
        height = min(height, available.height() - margin * 2)

        x = max(
            available.left() + margin,
            min(geometry.x(), available.right() - width - margin + 1),
        )
        y = max(
            available.top() + margin,
            min(geometry.y(), available.bottom() - height - margin + 1),
        )
        return QRect(x, y, width, height)

    def _ensure_visible_on_screen(self):
        self.setGeometry(self._clamp_geometry_to_screen(self.geometry()))

    # ------------------------------------------------------------------
    #  内部方法: 通用辅助
    # ------------------------------------------------------------------
    def _set_status(self, text):
        self.status_label.setText(text)

    def _looks_like_error(self, text):
        return text.startswith("[") and any(
            keyword in text for keyword in ("错误", "异常", "失败", "超时", "配置")
        )

    def _selected_image(self, item):
        image = item.get("image")
        if image is not None:
            return image
        key = (item["id"], item.get("asset_path"), item.get("thumb_path"))
        if self._selected_image_detail is None or self._selected_image_detail[0] != key:
            store = getattr(self.clipboard_mgr, "store", None)
            detail = store.get_item(item["id"]) if store is not None else None
            image = detail["image"] if detail is not None else QImage()
            self._selected_image_detail = (key, image)
        return self._selected_image_detail[1]

    def _update_image_preview(self, item):
        pixmap = QPixmap.fromImage(self._selected_image(item))
        preview_size = self.image_preview.size()
        scaled = pixmap.scaled(
            max(preview_size.width() - 24, 200),
            max(preview_size.height() - 24, 200),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.image_preview.setPixmap(scaled)
