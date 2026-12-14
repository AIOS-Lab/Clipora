from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from core.app_settings import AppSettings
from core.organization import organization_options


class OrganizationDialog(QDialog):
    def __init__(self, manager, parent=None):
        super().__init__(parent)
        self._manager = manager
        self.setWindowTitle("智能整理")
        self.setModal(False)

        layout = QVBoxLayout(self)
        opt_in = AppSettings.settings().value("memory_analysis/auto_analyze_text", False, type=bool)
        self._add_switch(layout, "auto_analyze_text", "自动分析新复制的文本（发送到已配置模型）",
                         "memory_analysis/auto_analyze_text", opt_in)
        options = organization_options()
        for name, label in (
            ("auto_category", "自动应用模型分类"),
            ("suggest_favorite", "保留模型收藏建议"),
            ("auto_favorite", "自动应用模型收藏"),
        ):
            self._add_switch(layout, name, label, f"organization/{name}", options[name])

        self._status = QLabel(self)
        layout.addWidget(self._status)
        self._suggestion = QLabel(self)
        self._suggestion.setObjectName("latest_suggestion")
        self._suggestion.setTextFormat(Qt.TextFormat.PlainText)
        self._suggestion.setWordWrap(True)
        layout.addWidget(self._suggestion)
        buttons = QHBoxLayout()
        self._pause = QPushButton(self)
        self._pause.clicked.connect(self._toggle_pause)
        self._retry = QPushButton("重试失败", self)
        self._retry.clicked.connect(manager.retry_organization_failures)
        self._cancel = QPushButton("取消队列", self)
        self._cancel.clicked.connect(manager.cancel_organization_tasks)
        close = QPushButton("关闭", self)
        close.clicked.connect(self.close)
        for button in (self._pause, self._retry, self._cancel, close):
            buttons.addWidget(button)
        layout.addLayout(buttons)

        history_buttons = QHBoxLayout()
        history = QPushButton("提交一批历史文本到模型", self)
        history.clicked.connect(self._queue_history)
        self._undo = QPushButton("撤销上次自动整理", self)
        self._undo.clicked.connect(manager.undo_last_organization)
        history_buttons.addWidget(history)
        history_buttons.addWidget(self._undo)
        layout.addLayout(history_buttons)
        manager.organization_changed.connect(self._refresh)
        self._refresh()

    def reject(self):
        if self.isWindow():
            super().reject()
        else:
            self.window().hide()

    def _add_switch(self, layout, name, label, key, checked):
        checkbox = QCheckBox(label, self)
        checkbox.setObjectName(name)
        checkbox.setChecked(checked)
        checkbox.toggled.connect(lambda enabled: self._save_switch(key, enabled))
        layout.addWidget(checkbox)

    def _save_switch(self, key, enabled):
        settings = AppSettings.settings()
        settings.setValue(key, enabled)
        settings.sync()
        self._refresh()

    def _toggle_pause(self):
        self._manager.set_organization_paused(not self._manager.organization_status()["paused"])

    def _queue_history(self):
        if not self._manager.queue_organization_history():
            self._status.setText("没有加入历史条目。请检查队列、模型配置与未分析文本。")

    def _refresh(self):
        status = self._manager.organization_status()
        self._status.setText("等待 {pending} 项 · 运行 {running} 项 · 失败 {failed} 项".format(**status))
        self._pause.setText("继续队列" if status["paused"] else "暂停队列")
        self._retry.setEnabled(bool(status["failed"]))
        self._cancel.setEnabled(bool(status["pending"] or status["running"]))
        self._undo.setEnabled(status["can_undo"])
        category, favorite = self._manager.latest_organization_suggestion()
        parts = [f"最近建议分类：{category}"] if category else []
        if favorite:
            parts.append("建议收藏")
        self._suggestion.setText(" · ".join(parts))
        self._suggestion.setVisible(bool(parts))
