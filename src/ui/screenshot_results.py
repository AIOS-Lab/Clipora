from PyQt6.QtCore import Qt, QObject, QRunnable, QThreadPool, pyqtSignal, QRect, QSaveFile, QIODevice
from PyQt6.QtGui import QPixmap, QFont, QFontMetrics, QPainter, QColor
from PyQt6.QtWidgets import (QApplication, QDialog, QFileDialog, QHBoxLayout, QLabel, QPlainTextEdit,
                             QPushButton, QTabWidget, QVBoxLayout)

from core.local_ocr import recognize


def translate(text):
    from discovery import translate_text
    return translate_text(text)


class _Signals(QObject):
    done = pyqtSignal(object, str)


class _Work(QRunnable):
    def __init__(self, function, value):
        super().__init__()
        self.function = function
        self.value = value
        self.signals = _Signals()

    def run(self):
        try:
            result = self.function(self.value)
        except Exception as exc:
            self.signals.done.emit(None, str(exc)[:160])
        else:
            self.signals.done.emit(result, '')


class ScreenshotResults(QDialog):
    def __init__(self, manager, item):
        super().__init__()
        self.manager = manager
        self.item = item
        self.result = None
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle('截图文字')
        self.resize(820, 480)
        layout = QVBoxLayout(self)
        views = QHBoxLayout()
        layout.addLayout(views, 1)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.overlay = None
        self.preview.setMinimumSize(180, 120)
        self.preview.setSizePolicy(self.preview.sizePolicy().Policy.Ignored, self.preview.sizePolicy().Policy.Ignored)
        views.addWidget(self.preview, 1)
        self.tabs = QTabWidget()
        self.original = QPlainTextEdit()
        self.translated = QPlainTextEdit()
        for field, title in [(self.original, '原文'), (self.translated, '译文')]:
            field.setReadOnly(True)
            self.tabs.addTab(field, title)
        views.addWidget(self.tabs, 1)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        self.status = QLabel()
        self.status.setWordWrap(True)
        buttons.addWidget(self.status, 1)
        self.retry = QPushButton('重新识别')
        self.retry.clicked.connect(lambda: self.start(False))
        self.translate_button = QPushButton('翻译')
        self.translate_button.clicked.connect(self._translate)
        copy = QPushButton('复制选中或全部')
        copy.clicked.connect(self._copy)
        self.tabs.currentChanged.connect(self._refresh_preview)
        self.save_image = QPushButton('保存图片')
        self.save_image.clicked.connect(self._save_image)
        copy_image = QPushButton('复制图片')
        copy_image.clicked.connect(lambda: QApplication.clipboard().setImage(self.preview_image()))
        self.translate_button.setEnabled(False)
        self._refresh_preview()
        for button in (self.retry, self.translate_button, copy, copy_image, self.save_image):
            button.setAutoDefault(False)
            buttons.addWidget(button)

    def preview_image(self):
        if self.tabs.currentIndex() == 1 and self.overlay is not None:
            return self.overlay
        return self.item['image']

    def _render_translation(self, text):
        image = self.item['image'].copy()
        image.setDevicePixelRatio(1.0)
        painter = QPainter(image)
        try:
            font = QFont('Microsoft YaHei')
            painter.setPen(QColor('#102a43'))
            for line, translated in zip(self.result.lines, text.split('\n')):
                box = QRect(line.left, line.top, line.right - line.left, line.bottom - line.top).intersected(image.rect())
                if box.isEmpty() or not translated.strip():
                    continue
                painter.fillRect(box, QColor('#f0f8ff'))
                font.setPixelSize(max(1, box.height()))
                metrics = QFontMetrics(font)
                ratio = min(box.width() / max(1, metrics.horizontalAdvance(translated)), box.height() / max(1, metrics.height()))
                font.setPixelSize(max(1, int(box.height() * ratio * 0.94)))
                painter.setFont(font)
                painter.drawText(box, Qt.AlignmentFlag.AlignCenter, translated)
        finally:
            painter.end()
        return image

    def _refresh_preview(self):
        pixmap = QPixmap.fromImage(self.preview_image())
        pixmap.setDevicePixelRatio(1.0)
        self.preview.setPixmap(pixmap.scaled(self.preview.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                             Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refresh_preview()

    def _save_image(self):
        path, _ = QFileDialog.getSaveFileName(self, '保存当前图片', '截图.png', 'PNG (*.png)')
        if not path:
            return
        target = QSaveFile(path if path.lower().endswith('.png') else path + '.png')
        if (target.open(QIODevice.OpenModeFlag.WriteOnly) and self.preview_image().save(target, 'PNG')
                and target.commit()):
            self.status.setText('图片已保存')
        else:
            self.status.setText('保存失败，请检查文件位置与剩余空间')

    def _copy(self):
        field = self.tabs.currentWidget()
        text = field.textCursor().selectedText().replace('\u2029', '\n') or field.toPlainText()
        if text:
            QApplication.clipboard().setText(text)
            self.status.setText('已复制')

    def _run(self, function, value, slot):
        self.retry.setEnabled(False)
        self.translate_button.setEnabled(False)
        self.job = _Work(function, value)
        self.job.signals.done.connect(slot, Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(self.job)

    def start(self, auto_translate):
        self.auto_translate = auto_translate
        self.status.setText('正在本地识别…')
        self._run(recognize, self.item['image'], self._recognized)

    def _persist(self, translation=''):
        try:
            saved = self.manager.store.save_ocr(self.item['id'], self.item['signature'], self.result, translation)
            if saved:
                self.manager._notify('update', self.item)
            self.status.setText('已加入历史检索' if saved else '原图已变更，结果仅在本窗口显示')
        except Exception:
            self.status.setText('写入历史失败，仍可复制结果')

    def _recognized(self, result, error):
        self.retry.setEnabled(True)
        if result is None or not result.text.strip():
            self.status.setText('识别失败 · ' + error if error else '未发现文字')
            self.translate_button.setEnabled(self.result is not None)
            return
        self.result = result
        self.overlay = None
        self.original.setPlainText(result.text)
        self.translated.clear()
        self.tabs.setCurrentIndex(0)
        self.translate_button.setEnabled(True)
        self._persist()
        if self.auto_translate:
            self._translate()

    def _translate(self):
        self.status.setText('正在翻译…')
        self._run(translate, self.result.text, self._translated)

    def _translated(self, text, error):
        self.retry.setEnabled(True)
        self.translate_button.setEnabled(True)
        if not text:
            self.status.setText('翻译失败 · ' + (error or '返回内容为空'))
            return
        self.overlay = self._render_translation(text)
        self.translated.setPlainText(text)
        self.tabs.setCurrentIndex(1)
        self._refresh_preview()
        self._persist(text)
