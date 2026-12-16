from functools import cache
from pathlib import Path

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer

_ICONS_DIR = Path(__file__).resolve().parent / 'assets/icons'


@cache
def _svg_source(name: str) -> str:
    return (_ICONS_DIR / f'{name}.svg').read_text(encoding='utf-8')


def pixmap(name: str, size: int, color: QColor | str) -> QPixmap:
    color = QColor(color)
    # lucide 用 stroke="currentColor"，QtSvg 不解析 currentColor，按目标色替换后再渲染。
    source = _svg_source(name).replace('currentColor', color.name())
    renderer = QSvgRenderer(source.encode('utf-8'))
    device_ratio = 2
    pm = QPixmap(size * device_ratio, size * device_ratio)
    pm.setDevicePixelRatio(device_ratio)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()
    return pm


def icon(name: str, size: int, color: QColor | str) -> QIcon:
    """加载 assets/icons 下的 lucide SVG，按给定单色渲染为 QIcon。"""
    return QIcon(pixmap(name, size, color))
