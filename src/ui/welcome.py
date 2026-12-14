from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from ui.workspace_style import stylesheet


def choose_capture(root):
    dialog = QDialog()
    from ui.brand import NAME, app_icon
    dialog.setWindowTitle(NAME)
    dialog.setWindowIcon(app_icon())
    dialog.setStyleSheet(stylesheet(QApplication.palette().window().color().lightness() < 128))
    dialog.setFixedWidth(468)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(28, 26, 28, 24)
    layout.setSpacing(14)

    def paragraph(text, name=''):
        label = QLabel(text)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setObjectName(name)
        label.setWordWrap(True)
        layout.addWidget(label)
        return label

    paragraph('拾光   /   Clipora', 'indicator')
    paragraph('随时找回复制过的内容', 'heading')
    paragraph('开启记录后，复制的文字和图片会保存在这台电脑上，可能包含密码和验证码。')
    hotkey = QComboBox()
    hotkey.setAccessibleName('快捷粘贴')
    hotkey.addItem('快捷粘贴　Ctrl+Shift+V', 'Ctrl+Shift+V')
    hotkey.addItem('快捷粘贴　Alt+V', 'Alt+V')
    hotkey.addItem('仅通过托盘打开，稍后在设置中自定义', '')
    layout.addWidget(hotkey)
    paragraph('你可以在设置中暂停记录、排除应用，或通过数据管理清除历史。')
    path = paragraph(f'本地保存位置\n{root}')
    path.setProperty('role', 'muted')
    path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    sync = QCheckBox('每次启动时也保存剪贴板中已有的内容')
    layout.addWidget(sync)
    layout.addSpacing(6)
    actions = QHBoxLayout()
    layout.addLayout(actions)
    actions.addStretch()
    pause = QPushButton('暂不记录')
    pause.setObjectName('pauseCapture')
    pause.clicked.connect(lambda: dialog.done(2))
    actions.addWidget(pause)
    start = QPushButton('开启本地记录')
    start.setObjectName('startCapture')
    start.setProperty('accent', True)
    start.clicked.connect(dialog.accept)
    actions.addWidget(start)
    result = dialog.exec()
    if not result:
        return None
    return result == 2, sync.isChecked() and result != 2, hotkey.currentData()
