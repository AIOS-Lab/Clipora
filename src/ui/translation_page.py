from PyQt6.QtCore import QThreadPool, Qt
from PyQt6.QtWidgets import QApplication, QLabel, QPlainTextEdit, QPushButton, QHBoxLayout, QVBoxLayout, QWidget

from ui.screenshot_results import _Work, translate


class TranslationPage(QWidget):
    def __init__(self):
        super().__init__()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText('输入或粘贴文字，按 Ctrl+Enter 翻译为简体中文')
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setPlaceholderText('译文将在这里显示')
        box.addWidget(self.input)
        row = QHBoxLayout()
        self.status = QLabel('使用模型设置中选择的翻译服务')
        self.status.setWordWrap(True)
        row.addWidget(self.status, 1)
        self.submit = QPushButton('翻译为中文')
        self.submit.setProperty('accent', True)
        self.submit.clicked.connect(self.start)
        row.addWidget(self.submit)
        box.addLayout(row)
        box.addWidget(self.output)
        self.copy = QPushButton('复制译文')
        self.copy.setEnabled(False)
        self.copy.clicked.connect(lambda: QApplication.clipboard().setText(self.output.toPlainText()))
        box.addWidget(self.copy, 0, Qt.AlignmentFlag.AlignRight)
        self.input.textChanged.connect(self.reset_result)

    def reset_result(self):
        self.output.clear()
        self.copy.setEnabled(False)

    def start(self):
        if not self.submit.isEnabled():
            return
        self.source = self.input.toPlainText().strip()
        if not self.source:
            return
        self.submit.setEnabled(False)
        self.status.setText('正在翻译…')
        self.job = _Work(translate, self.source)
        self.job.signals.done.connect(self.complete, Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(self.job)

    def complete(self, text, error):
        self.submit.setEnabled(True)
        if self.input.toPlainText().strip() != self.source:
            self.status.setText('原文已更改，请重新翻译')
            return
        self.status.setText(error or '翻译完成')
        self.output.setPlainText(text or '')
        self.copy.setEnabled(bool(text))
