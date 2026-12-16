from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import QColor, QKeySequence, QPainter, QPen, QRegion
from PyQt6.QtWidgets import QFrame, QGridLayout, QLineEdit, QPushButton, QWidget

from .canvas import draw_mark, screen_position


WINDOW_FLAGS = (
    Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
)

# macOS 上常驻置顶（AboveWindow 层级）的覆盖层在关闭后，原生 NSWindow 不会被及时释放，
# 会残留一个置顶全屏窗口拦截交互。瞬态选区覆盖层以前置 Tool 窗口即可，不挂常驻置顶层级。
OVERLAY_FLAGS = (
    Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
)

TOOLS = {
    'select': '选区', 'rectangle': '矩形', 'arrow': '箭头', 'brush': '画笔',
    'text': '文字', 'mosaic': '马赛克',
}
ACTIONS = {
    'undo': '撤销', 'copy': '复制', 'save': '保存', 'pin': '钉图',
    'recognize': '识别', 'translate': '翻译', 'cancel': '取消',
}


class CaptureOverlay(QWidget):
    def __init__(self, session, frame):
        super().__init__(None, OVERLAY_FLAGS)
        self.session = session
        self.frame = frame
        self.setObjectName('captureOverlay')
        self.setProperty('capture_owned', True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.winId()
        if frame.screen is not None:
            self.windowHandle().setScreen(frame.screen)
        self.setGeometry(frame.geometry)

        self.toolbar = QFrame(self)
        self.toolbar.setObjectName('captureToolbar')
        self.toolbar.setStyleSheet('''
            QFrame#captureToolbar { background: #fcfcfc; border: 1px solid #c8ced5; border-radius: 7px; }
            QPushButton { border: none; border-radius: 4px; color: #1f2937; padding: 5px; }
            QPushButton:hover { background: #e9eef4; }
            QPushButton:checked { background: #d8f4e6; color: #125b3b; }
            QPushButton:disabled { color: #8e969e; }
            QPushButton#copy { background: #168653; color: white; }
            QPushButton#copy:hover { background: #106b44; }
        ''')
        layout = QGridLayout(self.toolbar)
        layout.setContentsMargins(5, 4, 5, 4)
        layout.setSpacing(2)
        columns = max(1, (frame.geometry.width() - 18) // 46)
        self.buttons = {}
        for index, (action, text) in enumerate((TOOLS | ACTIONS).items()):
            button = QPushButton(text, self.toolbar)
            button.setObjectName(action)
            button.setFixedWidth(44)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setCheckable(action in TOOLS)
            button.clicked.connect(lambda checked, name=action: session.action(name, self))
            layout.addWidget(button, index // columns, index % columns)
            self.buttons[action] = button
        self.toolbar.hide()

    def show_toolbar(self, selection):
        self.toolbar.adjustSize()
        part = self.frame.local_rect(selection.intersected(self.frame.desktop))
        x = max(0, min(part.right() + 1 - self.toolbar.width(), self.width() - self.toolbar.width()))
        y = part.bottom() + 8
        if y + self.toolbar.height() > self.height():
            y = part.top() - self.toolbar.height() - 6
        if y < 0:
            y = max(0, part.bottom() + 1 - self.toolbar.height() - 6)
        self.toolbar.move(x, y)
        for tool in TOOLS:
            self.buttons[tool].setChecked(self.session.tool == tool)
        self.buttons['undo'].setEnabled(bool(self.session.marks))
        self.toolbar.show()
        self.toolbar.raise_()

    def make_editor(self, position):
        editor = QLineEdit(self)
        editor.setPlaceholderText('输入文字，回车确认')
        editor.installEventFilter(self)
        local = self.frame.local_point(position).toPoint()
        width = min(210, self.width())
        editor.resize(width, editor.sizeHint().height())
        editor.move(max(0, min(local.x(), self.width() - width)), max(0, min(local.y(), self.height() - editor.height())))
        editor.editingFinished.connect(self.session.finish_text)
        editor.show()
        editor.setFocus()
        return editor

    def eventFilter(self, watched, event):
        if watched is self.session.editor and event.type() == event.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.session.finish_text(commit=key != Qt.Key.Key_Escape)
                self.setFocus()
                return True
        return super().eventFilter(watched, event)

    def paintEvent(self, event):
        session = self.session
        rect = self.rect()
        image = self.frame.image
        source = QRectF(0, 0, image.width(), image.height())
        desktop = self.frame.desktop
        selection = self.frame.local_rect(session.selection)
        painter = QPainter(self)
        try:
            painter.drawImage(QRectF(rect), image, source)
            painter.save()
            painter.setClipRegion(QRegion(rect).subtracted(QRegion(selection)))
            painter.fillRect(rect, QColor(13, 20, 28, 154))
            painter.restore()
            if selection.isEmpty():
                return
            preview = session.preview()
            if preview is not None and not preview.isNull():
                painter.drawImage(QRectF(selection), preview)
            draft = session.draft
            if draft is not None and draft.tool != 'mosaic':
                painter.save()
                painter.setClipRect(selection)
                painter.scale(rect.width() / desktop.width(), rect.height() / desktop.height())
                painter.translate(-desktop.topLeft())
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                draw_mark(painter, draft)
                painter.restore()
            painter.setPen(QPen(QColor('#23ce82'), 2))
            painter.drawRect(selection.adjusted(0, 0, -1, -1))
            if session.tool == 'select' and not session.marks and not session.gesture:
                for x, y in session.handles():
                    handle = self.frame.local_point(QPoint(x, y)).toPoint()
                    painter.fillRect(QRect(handle - QPoint(3, 3), handle + QPoint(3, 3)), QColor('#23ce82'))
        finally:
            painter.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self.session.action('cancel', self)
        elif event.button() == Qt.MouseButton.LeftButton:
            self.session.press(self, screen_position(self.frame, event.globalPosition().toPoint()))

    def mouseMoveEvent(self, event):
        position = screen_position(self.frame, event.globalPosition().toPoint())
        self.session.move(position)
        self.setCursor(self.session.cursor(position))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.session.release(screen_position(self.frame, event.globalPosition().toPoint()))

    def mouseDoubleClickEvent(self, event):
        if (event.button() == Qt.MouseButton.LeftButton and self.session.tool == 'select'
                and self.session.selection.contains(screen_position(self.frame, event.globalPosition().toPoint()))):
            self.session.action('copy', self)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.session.action('cancel', self)
        elif event.matches(QKeySequence.StandardKey.Undo):
            self.session.action('undo', self)
        elif event.matches(QKeySequence.StandardKey.Save):
            self.session.action('save', self)
        elif event.matches(QKeySequence.StandardKey.Copy) or event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.session.action('copy', self)
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        self.session.close()
        super().closeEvent(event)


class PinnedImage(QWidget):
    def __init__(self, image, position, logical_size, screen):
        super().__init__(None, WINDOW_FLAGS)
        self.image = image
        self.drag_offset = None
        self.setObjectName('capturePin')
        self.setProperty('capture_owned', True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle('钉图')
        self.setToolTip('拖动移动，滚轮缩放，双击或 Esc 关闭')
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        if screen is not None:
            self.winId()
            self.windowHandle().setScreen(screen)
            available = screen.availableGeometry()
            logical_size = logical_size.scaled(available.size(), Qt.AspectRatioMode.KeepAspectRatio) if (
                logical_size.width() > available.width() or logical_size.height() > available.height()
            ) else logical_size
            position = QPoint(
                max(available.left(), min(position.x(), available.right() + 1 - logical_size.width())),
                max(available.top(), min(position.y(), available.bottom() + 1 - logical_size.height())),
            )
        self.resize(logical_size)
        self.move(position)
        self.close_button = QPushButton('×', self)
        self.close_button.setAccessibleName('关闭钉图')
        self.close_button.setFixedSize(24, 24)
        self.close_button.setStyleSheet('QPushButton { color: white; background: #222d; border: 0; } QPushButton:hover { background: #bf2934; }')
        self.close_button.clicked.connect(self.close)
        self.close_button.move(max(0, self.width() - 24), 0)
        self.close_button.hide()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(QRectF(self.rect()), self.image)
        painter.end()

    def enterEvent(self, event):
        self.close_button.show()

    def leaveEvent(self, event):
        self.close_button.hide()

    def resizeEvent(self, event):
        self.close_button.move(max(0, self.width() - self.close_button.width()), 0)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_offset = event.globalPosition() - QPointF(self.pos())

    def mouseMoveEvent(self, event):
        if self.drag_offset is not None:
            self.move((event.globalPosition() - self.drag_offset).toPoint())

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_offset = None

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.close()

    def wheelEvent(self, event):
        steps = event.angleDelta().y() / 120
        if steps:
            factor = 1.15 ** steps
            width = max(24, min(self.width() * factor, self.image.width() * 3, 8192))
            height = width * self.image.height() / self.image.width()
            if height > 8192:
                width *= 8192 / height
                height = 8192
            self.resize(max(1, round(width)), max(1, round(height)))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)
