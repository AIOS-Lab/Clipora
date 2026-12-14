from dataclasses import dataclass
from math import atan2, cos, floor, pi, sin

from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QScreen
from PyQt6.QtWidgets import QApplication


@dataclass
class ScreenFrame:
    geometry: QRect
    image: QImage
    screen: QScreen | None = None
    physical: bool = False

    @property
    def desktop(self):
        if self.physical:
            return QRect(self.geometry.topLeft(), self.image.size())
        return self.geometry

    @property
    def ui_scale(self):
        return self.image.devicePixelRatio() if self.physical else 1

    def local_point(self, point):
        local = point - self.geometry.topLeft()
        if self.physical:
            return QPointF(local.x() * self.geometry.width() / self.image.width(),
                           local.y() * self.geometry.height() / self.image.height())
        return QPointF(local)

    def local_rect(self, rect):
        if rect.isEmpty():
            return QRect()
        end = rect.topLeft() + QPoint(rect.width(), rect.height())
        return QRectF(self.local_point(rect.topLeft()), self.local_point(end)).toRect()


def freeze_screens():
    frames = []
    physical = QApplication.platformName() == 'windows'
    for screen in QApplication.screens():
        image = screen.grabWindow(0).toImage()
        if not image.isNull():
            frames.append(ScreenFrame(screen.geometry(), image, screen, physical))
    return frames


def screen_position(frame, global_position):
    if not frame.physical:
        return global_position
    from ctypes import byref, windll
    from ctypes.wintypes import POINT

    point = POINT()
    if windll.user32.GetPhysicalCursorPos(byref(point)):
        return QPoint(point.x, point.y)
    origin = frame.geometry.topLeft()
    return origin + (global_position - origin) * frame.ui_scale


@dataclass
class Mark:
    tool: str
    points: list[QPointF]
    text: str = ''


def _pixel_rect(rect, origin, sx, sy):
    x, y = rect.x() - origin.x(), rect.y() - origin.y()
    left, top = floor(x * sx + 0.5), floor(y * sy + 0.5)
    right = floor((x + rect.width()) * sx + 0.5)
    bottom = floor((y + rect.height()) * sy + 0.5)
    return QRect(left, top, right - left, bottom - top)


def render_selection(frames, selection, marks):
    slices = [(frame, frame.desktop.intersected(selection)) for frame in frames]
    slices = [(frame, rect) for frame, rect in slices if not rect.isEmpty()]
    if not slices:
        return QImage()

    scale = max(1 if frame.physical else frame.image.devicePixelRatio() for frame, _ in slices)
    bounds = _pixel_rect(selection, selection.topLeft(), scale, scale)
    result = QImage(bounds.size(), QImage.Format.Format_RGB32)
    if result.isNull():
        return result
    result.fill(Qt.GlobalColor.black)
    origin = selection.topLeft()
    painter = QPainter(result)
    try:
        for frame, rect in slices:
            sx = frame.image.width() / frame.desktop.width()
            sy = frame.image.height() / frame.desktop.height()
            source = _pixel_rect(rect, frame.desktop.topLeft(), sx, sy)
            target = _pixel_rect(rect, origin, scale, scale)
            painter.drawImage(QRectF(target), frame.image, QRectF(source))
    finally:
        painter.end()

    for mark in marks:
        if mark.tool == 'mosaic':
            _mosaic(result, selection, mark, scale)
            continue
        painter = QPainter(result)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.scale(scale, scale)
            painter.translate(-origin.x(), -origin.y())
            draw_mark(painter, mark)
        finally:
            painter.end()
    return result


def draw_mark(painter, mark):
    color = QColor('#eb363e')
    painter.setPen(QPen(color, 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    first, last = mark.points[0], mark.points[-1]
    if mark.tool == 'rectangle':
        painter.drawRect(QRectF(first, last).normalized())
    elif mark.tool == 'arrow':
        painter.drawLine(first, last)
        angle = atan2(last.y() - first.y(), last.x() - first.x())
        for offset in (-pi / 6, pi / 6):
            tip = last - QPointF(13 * cos(angle + offset), 13 * sin(angle + offset))
            painter.drawLine(last, tip)
    elif mark.tool == 'brush':
        path = QPainterPath(first)
        for point in mark.points[1:]:
            path.lineTo(point)
        if first == last and len(mark.points) <= 2:
            painter.drawPoint(first)
        else:
            painter.drawPath(path)
    elif mark.tool == 'text':
        font = QFont(painter.font())
        font.setPixelSize(20)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(first + QPointF(0, painter.fontMetrics().ascent()), mark.text)


def _mosaic(image, selection, mark, scale):
    rect = QRectF(mark.points[0], mark.points[-1]).normalized().toAlignedRect()
    rect = _pixel_rect(rect.intersected(selection), selection.topLeft(), scale, scale)
    if rect.isEmpty():
        return
    tile = round(12 * scale)
    sample = image.copy(rect).scaled(
        max(1, rect.width() // tile), max(1, rect.height() // tile),
        Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation,
    )
    painter = QPainter(image)
    try:
        painter.drawImage(QRectF(rect), sample)
    finally:
        painter.end()
