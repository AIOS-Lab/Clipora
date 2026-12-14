from PyQt6.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QScrollArea, QSizePolicy, QSpinBox, QVBoxLayout, QWidget,
)


class PreferencesPage(QWidget):
    theme_changed = pyqtSignal(str)
    models_requested = pyqtSignal()
    data_requested = pyqtSignal()

    def __init__(self, tray, settings, parent=None):
        super().__init__(parent)
        self._tray = tray
        self._settings = settings
        self._media_keys = tray.media_keys
        self._hotkeys = {}

        scroll = QScrollArea(self)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        cards = QVBoxLayout(content)
        cards.setContentsMargins(0, 0, 12, 12)
        cards.setSpacing(14)
        scroll.setWidget(content)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(scroll)

        from ui.release import add_release_controls
        release = QFrame()
        release.setObjectName('releaseCard')
        section = QVBoxLayout(release)
        section.setContentsMargins(16, 12, 16, 12)
        section.setSpacing(4)
        add_release_controls(section)
        cards.addWidget(release)
        self._build_capture_card(cards)
        self._build_hotkeys_card(cards)
        self._build_appearance_card(cards)
        self._build_tools_card(cards)
        cards.addStretch()
        self.refresh()

    @staticmethod
    def _card(cards, title, description):
        card = QFrame()
        card.setObjectName('settingsCard')
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        heading = QLabel(title)
        heading.setProperty('role', 'sectionTitle')
        layout.addWidget(heading)
        layout.addWidget(PreferencesPage._muted_label(description))
        cards.addWidget(card)
        return layout

    @staticmethod
    def _muted_label(text=''):
        label = QLabel(text)
        label.setProperty('role', 'muted')
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        return label

    @staticmethod
    def _row(card, label, *controls):
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(label)
        row.addStretch(1)
        for control in controls:
            if isinstance(control, (QSpinBox, QComboBox, QLineEdit)):
                control.setFixedSize(170, 30)
            if isinstance(control, QPushButton):
                control.setFixedSize(94, 30)
            row.addWidget(control)
        card.addLayout(row)

    @staticmethod
    def _button(name, text, callback):
        button = QPushButton(text)
        button.setObjectName(name)
        button.clicked.connect(callback)
        return button

    def _build_capture_card(self, cards):
        card = self._card(cards, '剪贴板', '控制历史采集和复制后的面板行为。')
        self._pause = self._add_toggle(card, 'pauseCapture', '暂停采集', self._tray.pause_capture_action)
        sync = QCheckBox('启动时保存剪贴板中已有的内容')
        sync.setObjectName('syncStartup')
        sync.setChecked(self._settings.value('capture/sync_startup', True, type=bool))
        sync.toggled.connect(lambda enabled: self._settings.setValue('capture/sync_startup', enabled))
        card.addWidget(sync)
        self._popup = self._add_toggle(card, 'autoPopup', '复制后自动弹出', self._tray.auto_popup_action)

        edit = self._button('editExclusions', '编辑名单…', self._tray.exclude_action.trigger)
        self._row(card, QLabel('排除应用'), edit)
        self._exclusions = self._muted_label()
        self._exclusions.setObjectName('excludedProcessesSummary')
        self._exclusions.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        card.addWidget(self._exclusions)
        self._tray.exclude_action.triggered.connect(self._refresh_exclusions)

        self._recent = QSpinBox()
        self._recent.setObjectName('recentLimit')
        self._recent.setRange(50, 100)
        self._recent.setSuffix(' 条')
        self._recent.setKeyboardTracking(False)
        label = QLabel('快捷粘贴最近记录')
        label.setBuddy(self._recent)
        self._row(card, label, self._recent)
        card.addWidget(self._muted_label('搜索仍可查找全部历史。'))
        self._recent.valueChanged.connect(self._save_recent_limit)

        from core.retention import POLICIES, current_policy
        from PyQt6.QtWidgets import QMessageBox

        retention = QComboBox()
        retention.setObjectName('historyRetention')
        for key, (title, _) in POLICIES.items():
            retention.addItem(title, key)
        retention.setCurrentIndex(retention.findData(current_policy(self._settings)))
        label = QLabel('历史保留范围')
        label.setBuddy(retention)
        self._row(card, label, retention)
        card.addWidget(self._muted_label('启用后每 15 分钟检查一次。收藏和置顶始终保留，录屏单独管理。'))

        def save_policy():
            key = retention.currentData()
            if key != 'all' and QMessageBox.question(
                self, '确认自动清理',
                f'普通历史仅保留{retention.currentText()}。超出范围的现有和未来记录、备注及对应图片将永久删除。建议先在数据管理中备份。确定启用吗？',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
            ) != QMessageBox.StandardButton.Yes:
                with QSignalBlocker(retention):
                    retention.setCurrentIndex(retention.findData(current_policy(self._settings)))
                return
            self._settings.setValue('history/retention', key)
            self._settings.sync()

        retention.currentIndexChanged.connect(save_policy)

    @staticmethod
    def _add_toggle(card, name, text, action):
        control = QCheckBox(text)
        control.setObjectName(name)
        card.addWidget(control)
        control.toggled.connect(action.setChecked)
        action.toggled.connect(control.setChecked)
        return control

    def _build_hotkeys_card(self, cards):
        card = self._card(cards, '全局快捷键', '输入组合键名称，例如 Alt+V 或 Ctrl+Alt+F8。清空后保存即可停用。')
        for key, text, name in (('paste', '快捷粘贴', 'Paste'), ('capture', '截图', 'Capture'), ('record', '录屏', 'Record')):
            editor = QLineEdit()
            editor.setObjectName(key + 'Hotkey')
            label = QLabel(text)
            label.setBuddy(editor)
            save = self._button(
                'apply' + name + 'Hotkey', '保存', lambda checked=False, k=key: self._save_hotkey(k),
            )
            save.setAccessibleName('保存' + text + '快捷键')
            editor.returnPressed.connect(save.click)
            self._row(card, label, editor, save)
            status = self._muted_label()
            status.setObjectName(key + 'HotkeyStatus')
            card.addWidget(status)
            self._hotkeys[key] = editor, status
            self._media_keys.actions[key].changed.connect(lambda k=key: self._refresh_hotkey(k))

    def _build_appearance_card(self, cards):
        card = self._card(cards, '外观', '选择应用配色。')
        self._theme = QComboBox()
        self._theme.setObjectName('themeChoice')
        for text, value in (('跟随系统', 'system'), ('浅色', 'light'), ('深色', 'dark')):
            self._theme.addItem(text, value)
        label = QLabel('主题')
        label.setBuddy(self._theme)
        self._row(card, label, self._theme)
        self._theme.currentIndexChanged.connect(self._save_theme)
        adaptive = QCheckBox('快捷粘贴浮窗随记录数量调整高度')
        adaptive.setObjectName('adaptivePopup')
        adaptive.setChecked(self._settings.value('quick_paste/adaptive', False, type=bool))
        adaptive.toggled.connect(lambda enabled: self._settings.setValue('quick_paste/adaptive', enabled))
        card.addWidget(adaptive)

    def _build_tools_card(self, cards):
        card = self._card(cards, '模型与数据', '开启后，翻译、改写、检索和整理会向配置的模型服务发送相关文字或候选片段。关闭后停止发起新请求，本地搜索仍可用。')
        consent = QCheckBox('开启智能服务（含模型列表与连接测试）')
        consent.setObjectName('enableModelRequests')
        consent.setChecked(self._settings.value('privacy/model_requests', False, type=bool))
        consent.toggled.connect(self._save_consent)
        card.addWidget(consent)
        for name, label, text, callback in (
            ('openPromptSettings', '提示词', '打开设置…', self._tray.prompt_settings_signal.emit),
            ('openGeneralModels', '通用模型', '打开设置…', self._tray.llm_settings_signal.emit),
            ('openSmartModels', '智能模型', '打开设置…', self.models_requested.emit),
            ('openDataManagement', '数据管理', '打开管理…', self.data_requested.emit),
            ('openLogs', '运行日志', '打开目录', self._tray.open_logs_signal.emit),
        ):
            button = self._button(name, text, callback)
            button.setAccessibleName(label + ' · ' + text)
            self._row(card, QLabel(label), button)

    def refresh(self):
        self._settings.sync()
        with QSignalBlocker(self._pause), QSignalBlocker(self._popup):
            self._pause.setChecked(self._tray.pause_capture_action.isChecked())
            self._popup.setChecked(self._tray.auto_popup_action.isChecked())
        self._refresh_exclusions()

        try:
            limit = int(self._settings.value('quick_paste/recent_limit', 100))
        except (ValueError, TypeError):
            limit = 100
        with QSignalBlocker(self._recent):
            self._recent.setValue(limit)

        theme = self._settings.value('appearance/theme', 'system', type=str)
        with QSignalBlocker(self._theme):
            index = self._theme.findData(theme)
            self._theme.setCurrentIndex(index if index >= 0 else 0)
        for key in self._hotkeys:
            self._refresh_hotkey(key)

    def _refresh_exclusions(self):
        processes = self._tray.excluded_processes()
        self._exclusions.setText('、'.join(processes) if processes else '未排除应用。')

    def _refresh_hotkey(self, key):
        editor, status = self._hotkeys[key]
        current = self._media_keys.current(key)
        editor.setText(current)
        if key in self._media_keys.active:
            status.setText('全局快捷键已注册。')
        elif current:
            status.setText('当前组合键未注册。')
        else:
            status.setText('已停用。')

    def _save_hotkey(self, key):
        editor, status = self._hotkeys[key]
        error = self._media_keys.change(key, editor.text())
        if error:
            previous = self._media_keys.current(key) if key in self._media_keys.active else ''
            status.setText(error + (f' 仍使用 {previous}。' if previous else ''))
        else:
            self._refresh_hotkey(key)

    def _save_consent(self, enabled):
        self._settings.setValue('privacy/model_requests', enabled)
        self._settings.sync()

    def _save_recent_limit(self, limit):
        self._settings.setValue('quick_paste/recent_limit', limit)
        self._settings.sync()

    def _save_theme(self, index):
        theme = self._theme.itemData(index)
        self._settings.setValue('appearance/theme', theme)
        self._settings.sync()
        self.theme_changed.emit(theme)
