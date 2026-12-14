from functools import cache

from PyQt6.QtCore import Qt, QRectF
from PyQt6.QtGui import QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPixmap, QColor

NAME = '拾光 Clipora'
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def mark(size):
    image = QImage(256, 256, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    gradient = QLinearGradient(32, 0, 215, 256)
    gradient.setColorAt(0, QColor('#12ab86'))
    gradient.setColorAt(1, QColor('#005b50'))
    painter.setBrush(gradient)
    painter.drawRoundedRect(QRectF(4, 4, 248, 248), 60, 60)
    painter.save()
    painter.translate(109, 120)
    painter.rotate(-12)
    painter.setBrush(QColor('#82e6c6'))
    painter.drawRoundedRect(QRectF(-61, -72, 118, 143), 22, 22)
    painter.restore()
    painter.setBrush(QColor('#f4fff9'))
    painter.drawRoundedRect(QRectF(78, 72, 118, 140), 22, 22)
    painter.setBrush(QColor('#09846b'))
    painter.drawRoundedRect(QRectF(98, 146, 76, 13), 6, 6)
    painter.drawRoundedRect(QRectF(98, 172, 50, 13), 6, 6)
    painter.translate(181, 75)
    for radius, color in ((61, '#09846b'), (45, '#ffe39a')):
        star = QPainterPath()
        star.moveTo(0, -radius)
        for x, y in ((radius, 0), (0, radius), (-radius, 0), (0, -radius)):
            star.quadTo(0, 0, x, y)
        painter.setBrush(QColor(color))
        painter.drawPath(star)
    painter.end()
    return image.scaledToWidth(size, Qt.TransformationMode.SmoothTransformation)


@cache
def app_icon():
    icon = QIcon()
    for size in SIZES:
        icon.addPixmap(QPixmap.fromImage(mark(size)))
    return icon
