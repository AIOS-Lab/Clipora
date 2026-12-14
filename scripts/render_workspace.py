import os
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

os.environ['QT_QPA_PLATFORM'] = 'windows'
from PyQt6.QtCore import Qt
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from PyQt6.QtCore import QSettings
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication
from core.app_settings import AppSettings
from core.clipboard_mgr import ClipboardManager
from core.clipboard_store import ClipboardStore
from ui.quick_paste_popup import QuickPastePopup
from ui.tray import TrayController
from ui.workspace import Workspace


def render(root, app):
    settings = QSettings(str(root / 'demo.ini'), QSettings.Format.IniFormat)
    with patch.object(AppSettings, 'settings', return_value=settings):
        store = ClipboardStore(root / 'demo.db')
        manager = ClipboardManager(app.clipboard(), store, Mock(), enable_native_polling=False)
        tray = TrayController(app)
        tray.bind_capture(manager, settings, ['voiceinput.exe'])
        tray.bind_screenshot(manager)
        tray.bind_recording(root)
        tray.bind_media_keys(settings, Mock())
        try:
            now = int(time.time())
            for i in range(30):
                title = ('设计评审：统一深色模式下的图标与文字对比度', 'https://prismor.org', '周末出行 · 沿湖路线与补给点', '整理本周会议纪要和下一轮开发计划', 'def format_title(text): return text.strip()')[i % 5]
                store.save_text_item(f'{title}  {i + 1:02}', created_at=now-11000-i*850)
            store.save_text_item('周五下午三点提交报告', created_at=now-8400)
            store.save_text_item('https://github.com/AIOS-Lab/Clipora', created_at=now-6000)
            store.save_text_item('git status --short', created_at=now-4000)
            image = store.save_image_item(QImage(str(ROOT / 'assets/clipora.png')), created_at=now-2500)
            store.update_item_note(image['id'], '拾光 · 应用图标')
            item = store.save_text_item('周末骑行计划\n\n09:00   北门集合，检查装备\n09:30   沿湖边绿道出发\n11:00   在观景台休息，拍照留念\n\n记得带水、头盔和防晒霜。', created_at=now-180)
            store.set_item_favorite(item['id'], True)
            store.update_item_note(item['id'], '周六出发前发到群里')
            settings.setValue('capture/sync_startup', False)
            window = Workspace(manager)
            popup = QuickPastePopup(manager)
            window.bind_tools(tray, popup)
            window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
            window.show()
            for name, theme, width, height in [('history','light',1040,690), ('night','dark',1108,658), ('settings','light',1040,690)]:
                if name == 'settings':
                    window.open_settings()
                window.apply_theme(theme)
                window.resize(width, height)
                app.processEvents()
                if not window.grab().save(str(ROOT / f'assets/screenshots/workspace-{name}.png')):
                    raise RuntimeError(name)
            settings.setValue('quick_paste/adaptive', True)
            popup.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
            popup._load_categories()
            popup._load_items()
            popup.show()
            popup._focus_quick_keys()
            app.processEvents()
            assert popup._row_checkboxes[0].geometry().right() < popup.list_widget.viewport().width()
            if not popup.grab().save(str(ROOT / 'assets/screenshots/workspace-popup.png')):
                raise RuntimeError('快捷粘贴截图保存失败')
            window.close()
            popup.close()
        finally:
            tray.media_keys.close()
            manager.close()


if __name__ == '__main__':
    with TemporaryDirectory() as directory:
        render(Path(directory), QApplication([]))
