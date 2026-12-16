from pathlib import Path

from PyQt6.QtCore import QIODevice, QObject, QPointF, QRect, QSaveFile, Qt, pyqtSignal
from PyQt6.QtGui import QCursor, QImage
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox

from .canvas import Mark, freeze_screens, render_selection
from .overlay import TOOLS, CaptureOverlay, PinnedImage


class ScreenshotController(QObject):
    image_ready = pyqtSignal(QImage)
    recognize_requested = pyqtSignal(QImage, bool)
    capture_failed = pyqtSignal(str)
    session_closed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._session = None
        self._pins = set()

    def start(self):
        if self._session is not None:
            return
        frames = freeze_screens()
        if not frames:
            self.capture_failed.emit('无法取得屏幕图像。')
            return
        self._session = CaptureSession(self, frames)
        self._session.show()

    def _pin(self, image, selection, frame):
        logical = frame.local_rect(selection).translated(frame.geometry.topLeft())
        pin = PinnedImage(image, logical.topLeft(), logical.size(), frame.screen)
        self._pins.add(pin)
        self.destroyed.connect(pin.close)
        pin.destroyed.connect(lambda: self._pins.discard(pin))
        pin.show()


class CaptureSession:
    def __init__(self, controller, frames):
        self.controller = controller
        self.frames = frames
        self.overlays = [CaptureOverlay(self, frame) for frame in frames]
        self.selection = QRect()
        self.tool = 'select'
        self.marks = []
        self.draft = None
        self.editor = None
        self.text_position = None
        self.gesture = None
        self.anchor = None
        self.initial = QRect()
        self.edges = (0, 0)
        self.toolbar_overlay = self.overlays[0]
        self._preview = None
        self._closed = False
        self._saving = False

    def show(self):
        app = QApplication.instance()
        app.screenAdded.connect(self.close)
        app.screenRemoved.connect(self.close)
        for overlay in self.overlays:
            self.controller.destroyed.connect(overlay.close)
            if overlay.frame.screen is not None:
                overlay.frame.screen.geometryChanged.connect(self.close)
            overlay.show()
        active = next((overlay for overlay in self.overlays if overlay.frame.geometry.contains(QCursor.pos())), self.overlays[0])
        active.activateWindow()
        active.setFocus()

    def _refresh(self):
        for overlay in self.overlays:
            overlay.update()
            overlay.toolbar.hide()
        if self.gesture or self.editor is not None or self.selection.isEmpty():
            return
        if not self.toolbar_overlay.frame.desktop.intersects(self.selection):
            self.toolbar_overlay = max(self.overlays, key=self._selected_area)
        self.toolbar_overlay.show_toolbar(self.selection)

    def _selected_area(self, overlay):
        part = overlay.frame.desktop.intersected(self.selection)
        return part.width() * part.height()

    def handles(self):
        for x in (self.selection.left(), self.selection.right()):
            for y in (self.selection.top(), self.selection.bottom()):
                yield x, y

    def _edges_at(self, position):
        selection = self.selection
        if selection.isEmpty() or not selection.adjusted(-5, -5, 5, 5).contains(position):
            return 0, 0
        x = position.x()
        y = position.y()
        horizontal = -1 if abs(x - selection.left()) <= 5 else int(abs(x - selection.right()) <= 5)
        vertical = -1 if abs(y - selection.top()) <= 5 else int(abs(y - selection.bottom()) <= 5)
        return horizontal, vertical

    def cursor(self, position):
        if self.tool == 'select' and not self.marks:
            x, y = self._edges_at(position)
            if x and y:
                return Qt.CursorShape.SizeFDiagCursor if x == y else Qt.CursorShape.SizeBDiagCursor
            if x:
                return Qt.CursorShape.SizeHorCursor
            if y:
                return Qt.CursorShape.SizeVerCursor
            if self.selection.contains(position):
                return Qt.CursorShape.SizeAllCursor
        if self.tool == 'text' and self.selection.contains(position):
            return Qt.CursorShape.IBeamCursor
        return Qt.CursorShape.CrossCursor

    def press(self, overlay, position):
        if self._closed or self._saving or self.gesture:
            return
        if self.editor is not None:
            self.finish_text()
        self.anchor = position
        self.initial = QRect(self.selection)
        if self.tool == 'select':
            self.edges = self._edges_at(position)
            if self.marks:
                return
            if any(self.edges):
                self.gesture = 'resize'
            elif self.selection.contains(position):
                self.gesture = 'move'
            else:
                self.selection = QRect()
                self.gesture = 'select'
        elif self.selection.contains(position):
            if self.tool == 'text':
                self.text_position = QPointF(position)
                self.editor = overlay.make_editor(position)
            else:
                self.gesture = 'draw'
                self.draft = Mark(self.tool, [QPointF(position)])
        self._refresh()

    def move(self, position):
        if not self.gesture:
            return
        delta = position - self.anchor
        if self.gesture == 'select':
            self.selection = QRect(min(position.x(), self.anchor.x()), min(position.y(), self.anchor.y()), abs(delta.x()), abs(delta.y()))
        elif self.gesture == 'move':
            self.selection = self.initial.translated(delta)
        elif self.gesture == 'resize':
            self.selection = self._resize(delta)
        elif self.draft.tool == 'brush':
            point = QPointF(position)
            if point != self.draft.points[-1]:
                self.draft.points.append(point)
        else:
            self.draft.points[1:] = [QPointF(position)]
        for overlay in self.overlays:
            overlay.update()

    def _resize(self, delta):
        selection = QRect(self.initial)
        x, y = self.edges
        if x < 0:
            selection.setLeft(min(selection.right() - 1, selection.left() + delta.x()))
        elif x > 0:
            selection.setRight(max(selection.left() + 1, selection.right() + delta.x()))
        if y < 0:
            selection.setTop(min(selection.bottom() - 1, selection.top() + delta.y()))
        elif y > 0:
            selection.setBottom(max(selection.top() + 1, selection.bottom() + delta.y()))
        return selection

    def release(self, position):
        if not self.gesture:
            return
        self.move(position)
        if self.draft is not None:
            if self.draft.tool == 'brush' or self.draft.points[0] != self.draft.points[-1]:
                self.marks.append(self.draft)
                self._preview = None
            self.draft = None
        if self.selection.width() < 2 or self.selection.height() < 2 or not any(map(self._selected_area, self.overlays)):
            self.selection = self.initial
        self.toolbar_overlay = next((overlay for overlay in self.overlays if overlay.frame.desktop.contains(position)), self.toolbar_overlay)
        self.gesture = None
        self._refresh()

    def finish_text(self, commit=True):
        editor, self.editor = self.editor, None
        if editor is None:
            return
        text = editor.text().strip()
        editor.hide()
        editor.deleteLater()
        if commit and text:
            self.marks.append(Mark('text', [self.text_position], text))
            self._preview = None
        if not self._closed:
            self._refresh()

    def preview(self):
        if self.draft is not None and self.draft.tool == 'mosaic':
            return render_selection(self.frames, self.selection, [*self.marks, self.draft])
        if self.marks and self._preview is None:
            self._preview = render_selection(self.frames, self.selection, self.marks)
        return self._preview

    def action(self, action, overlay):
        if self._closed or self._saving:
            return
        if action == 'cancel':
            self.close()
            return
        if self.gesture or self.selection.isEmpty():
            return
        self.finish_text()
        if action in TOOLS:
            self.tool = action
            self._refresh()
        elif action == 'undo':
            if self.marks:
                self.marks.pop()
                self._preview = None
                self._refresh()
        else:
            self._finish(action, overlay)

    def _finish(self, action, overlay):
        image = render_selection(self.frames, self.selection, self.marks)
        if image.isNull():
            self.controller.capture_failed.emit('无法生成截图。')
            return
        if action == 'save':
            self._saving = True
            try:
                if not self._save(image, overlay) or self._closed:
                    return
            finally:
                self._saving = False
        selection, frame = QRect(self.selection), overlay.frame
        if action == 'pin':
            frame = next((item for item in self.frames if item.desktop.contains(selection.topLeft())), frame)
        self.close()
        if action in ('recognize', 'translate'):
            self.controller.recognize_requested.emit(image, action == 'translate')
        else:
            if action == 'pin':
                self.controller._pin(image, selection, frame)
            self.controller.image_ready.emit(image)

    def _save(self, image, overlay):
        filename, _ = QFileDialog.getSaveFileName(overlay, '保存截图', '截图.png', 'PNG 图片 (*.png)')
        if not filename or self._closed:
            return False
        path = Path(filename)
        if path.suffix.lower() != '.png':
            path = path.with_name(path.name + '.png')
        output = QSaveFile(str(path))
        if output.open(QIODevice.OpenModeFlag.WriteOnly) and image.save(output, 'PNG') and output.commit():
            return True
        if output.isOpen():
            output.cancelWriting()
        QMessageBox.warning(overlay, '保存截图', f'无法保存到 {path}。')
        return False

    def close(self):
        if self._closed:
            return
        self._closed = True
        self.controller._session = None
        app = QApplication.instance()
        app.screenAdded.disconnect(self.close)
        app.screenRemoved.disconnect(self.close)
        self.finish_text(commit=False)
        for overlay in self.overlays:
            if overlay.frame.screen is not None:
                overlay.frame.screen.geometryChanged.disconnect(self.close)
            overlay.close()
            overlay.deleteLater()
        self.overlays.clear()
        self.frames.clear()
        self._preview = None
        self.draft = None
        self.marks.clear()
        self.controller.session_closed.emit()
