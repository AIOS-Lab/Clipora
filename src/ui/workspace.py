from datetime import datetime

from PyQt6.QtCore import Qt, QTimer, QSignalBlocker, QSize
from PyQt6.QtGui import QFont, QIcon, QPainter, QColor, QPixmap, QShortcut, QKeySequence
from PyQt6.QtWidgets import (
    QApplication, QWidget, QLabel, QFrame, QPushButton, QHBoxLayout, QVBoxLayout,
    QStackedWidget, QTabWidget, QSplitter, QSizePolicy, QStyledItemDelegate,
    QStyle, QPlainTextEdit, QScrollArea, QDialog, QButtonGroup,
)

from ui.panel import HistoryPanel
from ui.workspace_style import stylesheet


class HistoryCards(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(180, 60)

    def paint(self, painter, option, index):
        item = index.data(Qt.ItemDataRole.UserRole)
        if not item:
            return super().paint(painter, option, index)
        dark = self.parent().window().dark
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        rect = option.rect.adjusted(1, 2, -3, -2)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        if selected or hover:
            bg = ('#223f3b' if dark else '#e4f5ef') if selected else ('#293038' if dark else '#f3f6f8')
            painter.setBrush(QColor(bg))
            painter.drawRoundedRect(rect, 6, 6)
        else:
            painter.fillRect(rect.left() + 46, rect.bottom(), rect.width() - 54, 1, QColor('#2d343b' if dark else '#edf0f3'))
        if selected:
            painter.setBrush(QColor('#54d3b0' if dark else '#098164'))
            painter.drawRoundedRect(rect.left(), rect.center().y() - 11, 2, 24, 1, 1)
        pad = 46
        is_image = item['type'] == 'image'
        symbol = rect.adjusted(10, 14, 0, 0)
        symbol.setSize(QSize(28, 28))
        thumb = QPixmap(item['thumb_path']) if is_image and item.get('thumb_path') else QPixmap()
        if not thumb.isNull():
            thumb = thumb.scaled(28, 28, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            painter.drawPixmap(symbol.center().x() - thumb.width() // 2, symbol.center().y() - thumb.height() // 2, thumb)
        else:
            glyph = {'链接': '链', '代码': '</>', '待办': '待', '配置/账号': '@', 'Prompt': 'P', '图片': '图'}.get(item.get('category_name'), '文')
            painter.setPen(QColor('#8cb4ab' if dark else '#52796f'))
            painter.drawText(symbol, Qt.AlignmentFlag.AlignCenter, glyph)
        title = item.get('analysis_title') or item.get('content') or ''
        if is_image:
            title = item.get('note') or f"图片  {item.get('width', 0)} × {item.get('height', 0)}"
        category = item.get('category_name') or '未分类'
        flags = ''.join('  ·  ' + name for field, name in [('is_favorite', '收藏'), ('is_pinned', '置顶')] if item.get(field))
        date = datetime.fromtimestamp(item['timestamp']).strftime('%m/%d  %H:%M')
        headline = title.strip().partition('\n')[0][:200] or '空白文本'
        for y, text, size, color in [(6, headline, 12, '#e2e8ec' if dark else '#202d37'),
                                     (27, f'{date}    {category}{flags}', 11, '#9caeb8' if dark else '#61707c')]:
            font = QFont(option.font)
            font.setPixelSize(size)
            painter.setFont(font)
            painter.setPen(QColor(color))
            box = rect.adjusted(pad, y, -10, 0)
            box.setHeight(23)
            painter.drawText(box, Qt.AlignmentFlag.AlignVCenter, painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, box.width()))
        painter.restore()


class Workspace(HistoryPanel):
    GEOMETRY_VERSION = 5

    def init_ui(self):
        from ui.brand import NAME, app_icon
        self.setWindowTitle(NAME)
        self.setWindowIcon(app_icon())
        self.resize(1080, 712)
        self.setMinimumSize(830, 600)
        self.setObjectName('workspace')
        self.dark = False
        self.tray = self.popup = self.assistant_dialog = self.preferences = self.organization = None
        self._located_id = None
        self.nav = {}
        self.pages = {}
        self.group = QButtonGroup(self)
        self.workspace_stack = QStackedWidget()
        self.workspace_stack.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(12)
        self.sidebar = QWidget()
        self.sidebar.setFixedWidth(154)
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(0, 10, 0, 6)
        side.setSpacing(4)
        identity = QHBoxLayout()
        identity.setContentsMargins(9, 0, 0, 6)
        identity.setSpacing(9)
        logo = QLabel()
        logo.setPixmap(self.windowIcon().pixmap(32, 32))
        identity.addWidget(logo)
        names = QVBoxLayout()
        names.setSpacing(1)
        brand = QLabel(NAME)
        brand.setObjectName('brand')
        names.addWidget(brand)
        self.indicator = QLabel('正在记录')
        self.indicator.setObjectName('indicator')
        names.addWidget(self.indicator)
        identity.addLayout(names, 1)
        side.addLayout(identity)
        sections = {'history': '内容', 'capture': '屏幕捕获', 'assistant': '智能工具'}
        for key, label, glyph in [('history', '剪贴板', 'E77F'), ('favorites', '我的收藏', 'E734'),
                                  ('capture', '截图与标注', 'E722'), ('record', '屏幕录制', 'E714'),
                                  ('videos', '录屏文件', 'E8B7'), ('assistant', '智能检索', 'E721'),
                                  ('organization', '智能整理', 'E8FD'), ('translate', '快捷翻译', 'E8C1'),
                                  ('data', '数据管理', 'EDA2'), ('settings', '设置', 'E713')]:
            if key in sections:
                section = QLabel(sections[key])
                section.setObjectName('navSection')
                side.addWidget(section)
            if key == 'data':
                side.addStretch()
            button = QPushButton(label)
            button.setProperty('nav', True)
            button.setProperty('glyph', glyph)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            if key not in ('capture', 'record'):
                button.setCheckable(True)
                self.group.addButton(button)
            button.clicked.connect(lambda checked=False, page=key: self.navigate(page))
            side.addWidget(button)
            self.nav[key] = button
        outer.addWidget(self.sidebar)
        self.container = QFrame()
        self.container.setObjectName('surface')
        outer.addWidget(self.container, 1)
        body = QVBoxLayout(self.container)
        body.setContentsMargins(20, 14, 20, 14)
        body.setSpacing(12)
        head = QHBoxLayout()
        self.heading = QLabel('剪贴板')
        self.heading.setObjectName('heading')
        head.addWidget(self.heading)
        self.header_summary_label = QLabel()
        self.header_summary_label.setProperty('role', 'muted')
        self.header_summary_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        head.addWidget(self.header_summary_label, 1)
        self.history_view_btn = QPushButton('返回列表')
        self.history_view_btn.clicked.connect(self._back_to_history)
        self.history_view_btn.hide()
        head.addWidget(self.history_view_btn)
        self.search_button = QPushButton('搜索  Ctrl+F')
        self.search_button.clicked.connect(self.focus_search)
        head.addStretch()
        self.search_button.setFixedWidth(102)
        head.addWidget(self.search_button)
        from core.release import REPO_URL, WEBSITE
        from ui.release import external_link
        head.setSpacing(8)
        head.addWidget(external_link(REPO_URL.removeprefix('https://'), REPO_URL, 'repositoryLink'))
        divider = QLabel('·')
        divider.setProperty('role', 'muted')
        head.addWidget(divider)
        head.addWidget(external_link('prismor.org', WEBSITE, 'websiteLink'))
        body.addLayout(head)
        body.addWidget(self.workspace_stack, 1)
        self.pages['history'] = QWidget()
        self.workspace_stack.addWidget(self.pages['history'])
        layout = QVBoxLayout(self.pages['history'])
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        filters = self._build_filter_bar()
        filters.layout().setContentsMargins(0, 0, 0, 0)
        filters.layout().setSpacing(8)
        for control in (self.search_edit, self.type_filter_combo, self.category_filter_combo):
            control.setFixedHeight(30)
        self.search_edit.setClearButtonEnabled(True)
        self.search_button.hide()
        self.workspace_stack.currentChanged.connect(
            lambda index: self.search_button.setVisible(self.workspace_stack.widget(index) is not self.pages['history'])
        )
        self.search_edit.setPlaceholderText('搜索历史、备注或图片文字    Ctrl+F')
        self.search_edit.textChanged.disconnect()
        self.debounce = QTimer(self, singleShot=True, interval=180)
        self.debounce.timeout.connect(self._on_filter_changed)
        self.search_edit.textChanged.connect(lambda: self.debounce.start())
        self.search_edit.returnPressed.connect(self._on_filter_changed)
        self.assistant_btn = QPushButton('AI 检索')
        self.assistant_btn.setFixedHeight(30)
        self.assistant_btn.clicked.connect(self._search_with_ai)
        filters.layout().addWidget(self.assistant_btn)
        layout.addWidget(filters)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(20)
        self.splitter.addWidget(self._build_history_column())
        self.list_widget.setItemDelegate(HistoryCards(self.list_widget))
        self.list_widget.setMouseTracking(True)
        self.list_widget.setUniformItemSizes(True)
        self.details = QTabWidget()
        self.details.addTab(self._build_original_column(), '内容详情')
        self.details.addTab(self._build_ai_column(), 'AI 分析与改写')
        self.splitter.addWidget(self.details)
        self.splitter.setSizes([360, 440])
        self.splitter.splitterMoved.connect(self._save_splitter_sizes)
        layout.addWidget(self.splitter, 1)
        layout.addWidget(self._build_footer())
        from PyQt6.QtWidgets import QGraphicsDropShadowEffect
        for widget, blur, offset, alpha in ((self.paste_btn, 9, 2, 48), (self.container, 18, 3, 32)):
            shadow = QGraphicsDropShadowEffect(widget)
            shadow.setBlurRadius(blur)
            shadow.setOffset(0, offset)
            shadow.setColor(QColor(3, 16, 24, alpha))
            widget.setGraphicsEffect(shadow)
        self.load_more_btn.setObjectName('moreHistory')
        self.load_more_btn.setFixedWidth(100)
        self.load_more_btn.parentWidget().layout().setAlignment(self.load_more_btn, Qt.AlignmentFlag.AlignHCenter)
        self.preview_stack.currentChanged.connect(lambda _: self.save_btn.setVisible(self.preview_stack.currentWidget() is self.image_preview))
        self.save_btn.hide()
        self.auto_popup_check.hide()
        self.size_grip.hide()
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.image_preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.empty_state.setWordWrap(True)
        self.pages['data'] = self._build_data_management_page()
        self.pages['data'].layout().addWidget(self.clear_btn)
        self.clear_btn.setText('清空全部历史…')
        self.workspace_stack.addWidget(self.pages['data'])
        for widget in (self.empty_state, self.analysis_empty_state, self.image_preview, self.status_label, self.data_summary_label):
            widget.setStyleSheet('')
        self.status_label.setProperty('role', 'muted')
        self.nav['history'].setChecked(True)
        self.page = 'history'
        self.reload_categories()
        self.reload_prompt_options()
        self._restore_splitter_sizes()
        self._sync_action_state()
        self.apply_theme(self._settings.value('appearance/theme', 'system'))
        QApplication.styleHints().colorSchemeChanged.connect(self._system_changed)
        for key, action in [('Ctrl+F', self.focus_search), ('Ctrl+,', self.open_settings),
                            ('Ctrl+Return', self._search_with_ai)]:
            QShortcut(QKeySequence(key), self, activated=action)

    def _system_changed(self, scheme):
        if self.theme == 'system':
            self.apply_theme('system')

    def apply_theme(self, mode):
        self.theme = mode
        self.dark = mode == 'dark' or (mode == 'system' and QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark)
        self.setStyleSheet(stylesheet(self.dark))
        for button in self.nav.values():
            pix = QPixmap(40, 40)
            pix.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pix)
            font = QFont('Segoe Fluent Icons')
            font.setPixelSize(32)
            painter.setFont(font)
            painter.setPen(QColor('#bbd6d0' if self.dark else '#405e59'))
            painter.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, chr(int(button.property('glyph'), 16)))
            painter.end()
            pix.setDevicePixelRatio(2)
            button.setIcon(QIcon(pix))
            button.setIconSize(QSize(17, 17))
        if self.popup is not None:
            self.popup.apply_theme(self.dark)
        self.list_widget.viewport().update()

    def bind_tools(self, tray, popup):
        self.tray, self.popup = tray, popup
        popup.open_main_requested.connect(self.show_panel)
        popup.open_settings_requested.connect(self.open_settings)
        popup.apply_theme(self.dark)
        tray.pause_capture_action.toggled.connect(self._capture_status)
        self._capture_status(tray.pause_capture_action.isChecked())

    def _capture_status(self, paused):
        self.indicator.setText('已暂停记录' if paused else '正在记录')

    def _show_window(self):
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()

    def show_panel(self):
        self.navigate('history')
        self._show_window()

    def open_settings(self):
        self.navigate('settings')
        self._show_window()

    def show_data_management(self):
        self.navigate('data')
        self._show_window()

    def open_assistant(self):
        self.navigate('assistant')
        self._show_window()

    def _search_with_ai(self):
        if self.page == 'translate':
            self.pages['translate'].start()
            return
        if self.page in ('assistant', 'videos'):
            if self.assistant_dialog.tabs.currentIndex() == 0:
                self.assistant_dialog.ask()
            return
        if self.page not in ('history', 'favorites'):
            return
        term = self.search_edit.text().strip()
        self.debounce.stop()
        self.open_assistant()
        assistant = self.assistant_dialog
        assistant.query_edit.clear()
        assistant.question.setText(term)
        assistant.question.setFocus()
        if term:
            assistant.query_edit.setText(term)
            assistant.run_search()

    def focus_search(self):
        if self.page not in ('history', 'favorites'):
            self.navigate('history')
        self.search_edit.setFocus()
        self.search_edit.selectAll()

    def _new_page(self, key):
        if key == 'assistant':
            from discovery import AssistantDialog
            self.assistant_dialog = AssistantDialog(self.clipboard_mgr, self)
            self.assistant_dialog.setWindowFlags(Qt.WindowType.Widget)
            self.assistant_dialog.locate_requested.connect(self.locate_entry)
            return self.assistant_dialog
        if key == 'settings':
            from ui.preferences import PreferencesPage
            self.preferences = PreferencesPage(self.tray, self._settings)
            self.preferences.theme_changed.connect(self.apply_theme)
            self.preferences.models_requested.connect(lambda: self.navigate('models'))
            self.preferences.data_requested.connect(self.show_data_management)
            return self.preferences
        if key == 'organization':
            from ui.organization import OrganizationDialog
            self.organization = OrganizationDialog(self.clipboard_mgr, self)
            self.organization.setWindowFlags(Qt.WindowType.Widget)
            for button in self.organization.findChildren(QPushButton):
                if button.text() == '关闭':
                    button.hide()
            self.organization.layout().addStretch()
            return self.organization
        if key == 'translate':
            from ui.translation_page import TranslationPage
            return TranslationPage()
        raise KeyError(key)

    def navigate(self, key):
        if key == 'capture':
            self.hide()
            QTimer.singleShot(180, self.tray.screenshot_action.trigger)
            return
        if key == 'record':
            self.tray.record_action.trigger()
            self.nav[self.page].setChecked(True)
            return
        page = {'favorites': 'history', 'models': 'assistant', 'videos': 'assistant'}.get(key, key)
        if page not in self.pages:
            self.pages[page] = self._new_page(page)
            self.workspace_stack.addWidget(self.pages[page])
        self.page = 'assistant' if key == 'models' else key
        self.nav[self.page].setChecked(True)
        self.heading.setText(self.nav[self.page].text())
        self.workspace_stack.setCurrentWidget(self.pages[page])
        self.header_summary_label.setVisible(page == 'history')
        self.history_view_btn.setVisible(page == 'history' and self._located_id is not None)
        if page == 'history':
            with QSignalBlocker(self.favorite_filter_check):
                changed = self.favorite_filter_check.isChecked() != (key == 'favorites')
                self.favorite_filter_check.setChecked(key == 'favorites')
            if changed or self._located_id:
                self._on_filter_changed()
            elif self._history_dirty:
                self.load_history()
        elif page == 'data':
            self.refresh_data_management()
        elif page == 'settings':
            self.preferences.refresh()
        elif page == 'assistant':
            a = self.assistant_dialog
            a.tabs.setCurrentIndex(int(key == 'models'))
            if key == 'videos':
                a.type_combo.setCurrentIndex(a.type_combo.findData('video'))
                a.query_edit.clear()
                a.run_search()
            elif key == 'assistant' and a.type_combo.currentData() == 'video':
                a.type_combo.setCurrentIndex(0)
                a.run_search()

    def _on_filter_changed(self):
        self.debounce.stop()
        self.history_view_btn.hide()
        if self.page in ('history', 'favorites'):
            self.page = 'favorites' if self.favorite_filter_check.isChecked() else 'history'
            self.nav[self.page].setChecked(True)
            self.heading.setText(self.nav[self.page].text())
        super()._on_filter_changed()

    def locate_entry(self, item_id):
        self.show_panel()
        item = self.clipboard_mgr.store.get_item(item_id)
        if not item:
            self._set_status('记录已删除，请重新搜索')
            return
        self.debounce.stop()
        self._located_id = item_id
        self._sync_history_rows([item])
        self.details.setCurrentIndex(0)
        self.history_view_btn.setText('返回列表')
        self.history_view_btn.show()
        self.load_more_btn.hide()

    def _back_to_history(self):
        self._on_filter_changed()

    def _show_empty_state(self):
        filtered = (self.search_edit.text().strip() or self.favorite_filter_check.isChecked()
                    or self.type_filter_combo.currentIndex() > 0 or self.category_filter_combo.currentIndex() > 0)
        self.empty_state.setText('没有匹配的记录，试试更短的关键词或取消筛选。' if filtered else '复制文本或图片后，内容会显示在这里。')
        super()._show_empty_state()

    def _restore_geometry(self):
        if self._settings.value('panel/geometry_version', 0, type=int) == self.GEOMETRY_VERSION:
            super()._restore_geometry()
        else:
            self.move(self._available_geometry().center() - self.rect().center())

    def _update_header_summary(self, item=None):
        self.header_summary_label.setText(f'已显示 {self.list_widget.count()} 条')

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
        elif self.list_widget.hasFocus() and event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return):
            self.paste_selected_item()
        else:
            QWidget.keyPressEvent(self, event)
