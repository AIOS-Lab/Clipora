import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog, QLineEdit, QPushButton


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def solid(width, height, color, dpr=1):
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    image.setDevicePixelRatio(dpr)
    return image


def test_mixed_dpi_crop_handles_negative_origins_and_screen_gaps():
    from capture.canvas import ScreenFrame, render_selection

    left = ScreenFrame(QRect(-12, -4, 8, 8), solid(12, 12, 'red', 1.5))
    right = ScreenFrame(QRect(0, 0, 10, 10), solid(20, 20, 'blue', 2))
    image = render_selection([left, right], QRect(-8, -2, 14, 7), [])
    assert image.devicePixelRatio() == 1
    assert (image.width(), image.height()) == (28, 14)
    assert image.pixelColor(0, 0) == QColor('red')
    assert image.pixelColor(9, 6) == QColor('black')
    assert image.pixelColor(17, 0) == QColor('black')
    assert image.pixelColor(17, 5) == QColor('blue')
    image = render_selection([left, right], QRect(-12, -4, 8, 8), [])
    assert (image.width(), image.height()) == (12, 12)


def test_fractional_dpi_crop_preserves_exact_aligned_source_pixels():
    from capture.canvas import ScreenFrame, render_selection

    original = solid(12, 12, 'black', 1.5)
    for x in range(12):
        original.setPixelColor(x, 3, QColor(x * 20, 5, 7))
    image = render_selection([ScreenFrame(QRect(-30, -20, 8, 8), original)], QRect(-28, -18, 4, 4), [])
    assert [image.pixelColor(x, 0).red() for x in range(6)] == [60, 80, 100, 120, 140, 160]


@pytest.fixture
def capture(app, monkeypatch):
    from capture import ScreenshotController
    from capture import controller
    from capture.canvas import ScreenFrame

    screen = app.primaryScreen()
    source = solid(550, 420, 'white')
    for x in range(140, 160, 2):
        for y in range(100, 120):
            source.setPixelColor(x, y, QColor('black'))
    monkeypatch.setattr(controller, 'freeze_screens', lambda: [ScreenFrame(QRect(0, 0, 550, 420), source, screen)])
    owner = ScreenshotController()
    yield owner, source
    for widget in app.topLevelWidgets():
        if widget.property('capture_owned'):
            widget.close()
    app.processEvents()


def button(overlay, text):
    return next(item for item in overlay.findChildren(QPushButton) if item.text() == text and item.isVisible())


def start(owner, app):
    owner.start()
    app.processEvents()
    return next(widget for widget in app.topLevelWidgets() if widget.objectName() == 'captureOverlay' and widget.isVisible())


def drag(widget, x1, y1, x2, y2):
    QTest.mousePress(widget, Qt.MouseButton.LeftButton, pos=QPoint(x1, y1))
    QTest.mouseMove(widget, QPoint(x2, y2))
    QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, pos=QPoint(x2, y2))


def select(overlay):
    drag(overlay, 100, 80, 380, 250)


def test_cancel_and_repeated_start_do_not_emit(capture, app):
    owner, _ = capture
    seen = []
    owner.image_ready.connect(seen.append)
    owner.recognize_requested.connect(lambda *args: seen.append(args))
    overlay = start(owner, app)
    assert start(owner, app) is overlay
    select(overlay)
    QTest.keyClick(overlay, Qt.Key.Key_Escape)
    assert not overlay.isVisible()
    assert not seen
    assert start(owner, app) is not overlay


def test_annotations_and_undo_feed_copy_once(capture, app):
    owner, original = capture
    images = []
    owner.image_ready.connect(images.append)
    overlay = start(owner, app)
    select(overlay)
    for tool, coordinates in {
        '矩形': (120, 140, 160, 160),
        '箭头': (180, 135, 215, 155),
        '画笔': (230, 150, 260, 160),
        '马赛克': (140, 100, 160, 120),
    }.items():
        button(overlay, tool).click()
        drag(overlay, *coordinates)
    button(overlay, '文字').click()
    QTest.mouseClick(overlay, Qt.MouseButton.LeftButton, pos=QPoint(250, 200))
    editor = overlay.findChild(QLineEdit)
    QTest.keyClicks(editor, 'Hello')
    QTest.keyClick(editor, Qt.Key.Key_Return)
    button(overlay, '撤销').click()
    button(overlay, '复制').click()
    assert len(images) == 1
    image = images[0]
    assert (image.width(), image.height()) == (280, 170)
    assert image.pixelColor(20, 60) != QColor('white')
    assert image.pixelColor(115, 75) != QColor('white')
    assert image.pixelColor(145, 75) != QColor('white')
    assert image.pixelColor(40, 20) == image.pixelColor(41, 20)
    assert original.pixelColor(140, 100) != original.pixelColor(141, 100)
    assert image.copy(QRect(145, 118, 60, 32)) == original.copy(QRect(245, 198, 60, 32))


@pytest.mark.parametrize(('action', 'translate'), [('识别', False), ('翻译', True)])
def test_recognize_uses_masked_pixels_after_overlay_closes(capture, app, action, translate):
    owner, _ = capture
    overlay = start(owner, app)
    received = []
    copies = []
    owner.image_ready.connect(copies.append)
    owner.recognize_requested.connect(lambda image, flag: received.append((image, flag, overlay.isVisible())))
    select(overlay)
    button(overlay, '马赛克').click()
    drag(overlay, 140, 100, 160, 120)
    button(overlay, action).click()
    assert len(received) == 1
    image, flag, overlay_visible = received[0]
    assert flag is translate
    assert not overlay_visible
    assert not copies
    assert image.pixelColor(40, 20) == image.pixelColor(41, 20)


def test_save_dialog_cancel_preserves_selection_and_success_emits_once(capture, app, tmp_path, monkeypatch):
    owner, _ = capture
    copies = []
    owner.image_ready.connect(copies.append)
    overlay = start(owner, app)
    select(overlay)
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: ('', ''))
    button(overlay, '保存').click()
    assert overlay.isVisible() and not copies
    output = tmp_path / '合成图'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(output), ''))
    button(overlay, '保存').click()
    assert not overlay.isVisible() and len(copies) == 1
    saved = QImage(str(output.with_suffix('.png')))
    assert saved.convertToFormat(copies[0].format()) == copies[0]


def test_pin_survives_session_and_can_be_dragged_and_closed(capture, app):
    owner, _ = capture
    images = []
    owner.image_ready.connect(images.append)
    overlay = start(owner, app)
    select(overlay)
    button(overlay, '钉图').click()
    assert not overlay.isVisible() and len(images) == 1
    pin = next(widget for widget in app.topLevelWidgets() if widget.objectName() == 'capturePin')
    assert pin.isVisible() and pin.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert pin.pos() == QPoint(100, 80)
    drag(pin, 15, 15, 35, 35)
    assert pin.pos() == QPoint(120, 100)
    QTest.keyClick(pin, Qt.Key.Key_Escape)
    assert not pin.isVisible()


def test_resize_and_move_selection_prior_to_annotation(capture, app):
    owner, _ = capture
    images = []
    owner.image_ready.connect(images.append)
    overlay = start(owner, app)
    select(overlay)
    drag(overlay, 200, 190, 220, 200)
    drag(overlay, 399, 259, 419, 269)
    QTest.keyClick(overlay, Qt.Key.Key_Return)
    assert (images[0].width(), images[0].height()) == (300, 180)


def test_text_is_present_after_entry_and_confirmation(capture, app):
    owner, original = capture
    images = []
    owner.image_ready.connect(images.append)
    overlay = start(owner, app)
    select(overlay)
    button(overlay, '文字').click()
    QTest.mouseClick(overlay, Qt.MouseButton.LeftButton, pos=QPoint(200, 180))
    editor = overlay.findChild(QLineEdit)
    QTest.keyClicks(editor, 'Sample')
    QTest.keyClick(editor, Qt.Key.Key_Return)
    assert not editor.isVisible()
    button(overlay, '复制').click()
    assert len(images) == 1
    assert images[0].copy(QRect(98, 98, 90, 30)) != original.copy(QRect(198, 178, 90, 30))


def test_failed_save_keeps_overlay_and_does_not_emit(capture, app, tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QMessageBox

    owner, _ = capture
    images = []
    warnings = []
    owner.image_ready.connect(images.append)
    overlay = start(owner, app)
    select(overlay)
    filename = tmp_path / 'missing' / 'output.png'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(filename), ''))
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: warnings.append(args[-1]))
    button(overlay, '保存').click()
    assert warnings and overlay.isVisible()
    assert not images and not filename.exists()
    button(overlay, '复制').click()
    assert len(images) == 1


def test_cancel_closes_session_and_emits_session_closed(capture, app):
    owner, _ = capture
    closed = []
    owner.session_closed.connect(lambda: closed.append(True))
    overlay = start(owner, app)
    assert owner._session is not None
    select(overlay)
    QTest.keyClick(overlay, Qt.Key.Key_Escape)
    app.processEvents()
    assert closed == [True]
    assert owner._session is None


def test_cross_screen_drag_closes_all_overlays_before_confirmation(capture, app, monkeypatch):
    from capture import controller
    from capture.canvas import ScreenFrame

    owner, _ = capture
    frames = [
        ScreenFrame(QRect(20, 20, 300, 270), solid(450, 405, 'red', 1.5)),
        ScreenFrame(QRect(340, 40, 300, 270), solid(600, 540, 'blue', 2)),
    ]
    monkeypatch.setattr(controller, 'freeze_screens', lambda: frames)
    owner.start()
    app.processEvents()
    overlays = sorted((widget for widget in app.topLevelWidgets() if widget.objectName() == 'captureOverlay' and widget.isVisible()), key=lambda widget: widget.x())
    assert len(overlays) == 2
    left, right = overlays
    seen = []
    owner.image_ready.connect(lambda image: seen.append((image, [item.isVisible() for item in overlays])))
    QTest.mousePress(left, Qt.MouseButton.LeftButton, pos=QPoint(100, 100))
    QTest.mouseMove(left, QPoint(420, 180))
    QTest.mouseRelease(left, Qt.MouseButton.LeftButton, pos=QPoint(420, 180))
    button(right, '复制').click()
    assert len(seen) == 1
    image, visible = seen[0]
    assert visible == [False, False]
    assert (image.width(), image.height()) == (640, 160)
    assert [image.pixelColor(x, 30) for x in (10, 410, 450)] == [QColor('red'), QColor('black'), QColor('blue')]


def test_adjacent_physical_screens_do_not_export_qt_logical_gap():
    from capture.canvas import ScreenFrame, render_selection

    left = ScreenFrame(QRect(-450, -40, 300, 270), solid(450, 405, 'red', 1.5), physical=True)
    right = ScreenFrame(QRect(0, 0, 300, 270), solid(600, 540, 'blue', 2), physical=True)
    image = render_selection([left, right], QRect(-30, 5, 65, 30), [])
    assert (image.width(), image.height()) == (65, 30)
    assert [image.pixelColor(x, 0) for x in (0, 29, 30, 64)] == [QColor('red')] * 2 + [QColor('blue')] * 2
    assert left.local_rect(QRect(-30, 5, 65, 30)) == QRect(280, 30, 43, 20)


def test_physical_selection_crosses_mixed_dpi_windows(capture, app, monkeypatch):
    from capture import controller, overlay
    from capture.canvas import ScreenFrame

    owner, _ = capture
    frames = [
        ScreenFrame(QRect(20, 20, 300, 270), solid(450, 405, 'red', 1.5), physical=True),
        ScreenFrame(QRect(470, 20, 300, 270), solid(600, 540, 'blue', 2), physical=True),
    ]
    monkeypatch.setattr(controller, 'freeze_screens', lambda: frames)
    point = QPoint(430, 155)
    monkeypatch.setattr(overlay, 'screen_position', lambda *args: point)
    images = []
    owner.image_ready.connect(images.append)
    owner.start()
    app.processEvents()
    left, right = sorted((widget for widget in app.topLevelWidgets() if widget.objectName() == 'captureOverlay' and widget.isVisible()), key=lambda widget: widget.x())
    QTest.mousePress(left, Qt.MouseButton.LeftButton, pos=QPoint(273, 90))
    point = QPoint(500, 220)
    QTest.mouseMove(left, QPoint(465, 100))
    QTest.mouseRelease(left, Qt.MouseButton.LeftButton, pos=QPoint(465, 100))
    button(right, '复制').click()
    image, = images
    assert (image.width(), image.height()) == (70, 65)
    assert image.pixelColor(39, 20) == QColor('red')
    assert image.pixelColor(40, 20) == QColor('blue')
