import importlib.util
import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from PyQt6.QtGui import QColor, QFont, QImage, QPainter
from PyQt6.QtWidgets import QApplication


def test_ocr_empty_image_rejected():
    assert importlib.util.find_spec('core.local_ocr')
    from core.local_ocr import recognize
    with pytest.raises(ValueError):
        recognize(QImage())


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows OCR')
def test_recognize_bilingual_image():
    app = QApplication.instance() or QApplication([])
    from core.local_ocr import recognize
    from PyQt6.QtGui import QFontDatabase
    if 'Microsoft YaHei' not in QFontDatabase.families():
        font_id = QFontDatabase.addApplicationFont(str(Path(os.environ['SystemRoot']) / 'Fonts/msyh.ttc'))
        assert font_id >= 0
    image = QImage(920, 240, QImage.Format.Format_RGB32)
    image.fill(QColor('white'))
    painter = QPainter(image)
    painter.setFont(QFont('Microsoft YaHei', 32))
    painter.drawText(50, 80, '中文识别测试')
    painter.drawText(50, 165, 'Windows 2026')
    painter.end()
    result = recognize(image)
    text = result.text.replace(' ', '')
    assert '中文' in text and '2026' in text and 'windows' in text.lower()
    assert len(result.lines) >= 2
    for row in result.lines:
        assert row.text.strip()
        assert 0 <= row.left < row.right <= image.width()
        assert 0 <= row.top < row.bottom <= image.height()
    assert result.lines[0].top < result.lines[-1].top
