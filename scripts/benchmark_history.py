import math
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'windows')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from PyQt6.QtCore import QSettings, Qt
from PyQt6.QtWidgets import QApplication
from core.app_settings import AppSettings
from core.clipboard_store import ClipboardStore
from ui.quick_paste_popup import QuickPastePopup


def measure(label, operation, count=30):
    samples = []
    for i in range(count + 3):
        start = perf_counter()
        operation()
        if i >= 3:
            samples.append((perf_counter() - start) * 1000)
    samples.sort()
    print(f'{label}  n={count}  P50={samples[count // 2]:.2f} ms  P95={samples[math.ceil(count * .95)-1]:.2f} ms')


def benchmark(root, app):
    store = ClipboardStore(root / 'clipboard.db')
    try:
        db = store._conn
        with db:
            db.execute('''WITH RECURSIVE seq(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM seq WHERE n<100000)
                INSERT INTO items(id,item_hash,item_type,source_kind,category_id,content_preview,created_at,updated_at)
                SELECT lower(hex(randomblob(16))),lower(hex(randomblob(32))),'text','clipboard',
                       (SELECT id FROM categories WHERE name='文本'),
                       printf('项目记录 %06d 本周进度与会议安排，周五下午整理待办并提交报告',n),1700000000+n,1700000000+n FROM seq''')
            db.execute('INSERT INTO item_text(item_id,text_content,normalized_text) SELECT id,content_preview,content_preview FROM items')
            db.execute("INSERT INTO item_notes SELECT id,'',created_at FROM items")
            db.execute("INSERT INTO fts_items SELECT id,content_preview || char(10) || '文本',created_at FROM items")
        assert store.data_summary()['total'] == 100000
        settings = QSettings(str(root / 'bench.ini'), QSettings.Format.IniFormat)
        settings.setValue('quick_paste/adaptive', True)
        with patch.object(AppSettings, 'settings', return_value=settings):
            popup = QuickPastePopup(Mock(store=store, list_categories=store.list_categories))
            popup.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)

            def show():
                popup.show_near_caret()
                app.processEvents()
                assert popup.isVisible() and popup._items
                popup.hide()
                app.processEvents()

            measure('浮窗热启动与收起', show)
            popup.close()
        for query, expected in [('会议安排', 30), ('000012', 1), ('未匹配的词', 0), ('记录 001', 30)]:
            def search():
                assert len(store.list_items(query=query, limit=30)) == expected
            measure(query, search)
    finally:
        store.close()


if __name__ == '__main__':
    with TemporaryDirectory() as temp:
        benchmark(Path(temp), QApplication([]))
