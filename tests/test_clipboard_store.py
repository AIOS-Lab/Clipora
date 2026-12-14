import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtGui import QColor, QImage


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from core.clipboard_store import ClipboardStore  # noqa: E402
from core import runtime_paths  # noqa: E402


class ClipboardStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.data_root = Path(self.temp_dir.name)
        self.store = ClipboardStore(self.data_root / "clipboard.db")

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def test_category_filters_only_inside_recent_window(self):
        old = self.store.save_text_item('https://old.example', created_at=100)
        fresh = self.store.save_text_item('https://fresh.example', created_at=101)
        self.store.save_text_item('ordinary', created_at=102)
        self.store.save_text_item('more', created_at=103)
        actual = self.store.list_recent_summaries(3, category_id=old['category_id'])
        self.assertEqual([row['id'] for row in actual], [fresh['id']])

    def test_history_sort_uses_covering_index_with_stable_same_second_order(self):
        with (
            patch("core.clipboard_store._now_ts", return_value=100),
            patch("core.clipboard_store.uuid.uuid4", side_effect=["a", "b", "c"]),
        ):
            ids = [self.store.save_text_item(f"同秒条目 {index}")["id"] for index in range(3)]
        self.assertEqual([item["id"] for item in self.store.list_items()], sorted(ids, reverse=True))
        plan = self.store._conn.execute(
            "EXPLAIN QUERY PLAN SELECT id FROM items "
            "ORDER BY is_pinned DESC, is_favorite DESC, created_at DESC, id DESC LIMIT 11"
        ).fetchall()
        self.assertIn("COVERING INDEX idx_items_display_order", plan[0]["detail"])

    def test_text_item_persists_note_category_and_search(self):
        item = self.store.save_text_item("https://example.com/docs")
        self.assertEqual(item["category_name"], "链接")

        updated = self.store.update_item_note(item["id"], "项目文档入口")
        self.assertEqual(updated["note"], "项目文档入口")

        moved = self.store.update_item_category(item["id"], "资料")
        self.assertEqual(moved["category_name"], "资料")

        matches = self.store.list_items(query="项目文档")
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["id"], item["id"])

        duplicate = self.store.save_text_item("https://example.com/docs")
        self.assertEqual(duplicate["id"], item["id"])
        self.assertEqual(duplicate["category_name"], "资料")

    def test_email_item_classifies_as_account_config(self):
        item = self.store.save_text_item("user.name+work@example.co.uk")

        self.assertEqual(item["category_name"], "配置/账号")

    def test_existing_email_text_item_reclassifies_on_repeat_capture(self):
        with patch.object(ClipboardStore, "_looks_like_account_or_config", return_value=False):
            old_item = self.store.save_text_item("legacy@example.com")

        self.assertEqual(old_item["category_name"], "文本")

        updated = self.store.save_text_item("legacy@example.com")

        self.assertEqual(updated["id"], old_item["id"])
        self.assertEqual(updated["category_name"], "配置/账号")

    def test_image_item_writes_asset_and_thumbnail_once(self):
        image = QImage(32, 16, QImage.Format.Format_RGB32)
        image.fill(QColor("#336699"))

        item = self.store.save_image_item(image)
        self.assertEqual(item["type"], "image")
        self.assertEqual(item["category_name"], "图片")
        self.assertTrue(Path(item["asset_path"]).exists())
        self.assertTrue(Path(item["thumb_path"]).exists())
        self.assertEqual(item["width"], 32)
        self.assertEqual(item["height"], 16)

        duplicate = self.store.save_image_item(image)
        self.assertEqual(duplicate["id"], item["id"])
        self.assertEqual(len(self.store.list_items(item_type="image")), 1)

    def test_clear_history_keeps_user_category_correction(self):
        item = self.store.save_text_item("alpha beta gamma")
        self.store.update_item_category(item["id"], "Prompt")
        self.store.clear_all_items()

        recreated = self.store.save_text_item("alpha beta gamma")
        self.assertEqual(recreated["category_name"], "Prompt")
        self.assertEqual(len(self.store.list_items()), 1)

    def test_data_summary_backup_and_scoped_cleanup_preserve_common_items(self):
        old = self.store.save_text_item("old item", created_at=1)
        favorite = self.store.save_text_item("favorite item", created_at=1)
        image = QImage(12, 12, QImage.Format.Format_RGB32)
        image.fill(QColor("#112233"))
        image_item = self.store.save_image_item(image, created_at=1)
        self.store.set_item_favorite(favorite["id"], True)

        summary = self.store.data_summary()

        self.assertEqual(summary["total"], 3)
        self.assertEqual(summary["text"], 2)
        self.assertEqual(summary["image"], 1)
        self.assertEqual(summary["favorite"], 1)
        self.assertTrue(Path(summary["db_path"]).exists())

        backup = self.store.create_backup(self.data_root / "backup.zip")
        self.assertTrue(backup.exists())

        deleted = self.store.clear_items_by_scope("old", older_than_days=1)

        self.assertEqual(deleted, 2)
        remaining_ids = {item["id"] for item in self.store.list_items(limit=10)}
        self.assertIn(favorite["id"], remaining_ids)
        self.assertNotIn(old["id"], remaining_ids)
        self.assertNotIn(image_item["id"], remaining_ids)

    def test_analysis_result_extends_search_without_replacing_original_text(self):
        item = self.store.save_text_item("原始内容里有发票和报销说明")
        updated = self.store.save_analysis_result(
            item["id"],
            analysis_type="memory_text",
            provider="local_openai_compatible",
            requested_model="gpt-5.4-mini",
            actual_model="gpt-5.4-mini-2026-03-17",
            tool_calls_supported=True,
            status="ok",
            duration_ms=123,
            result_text="标题：报销发票说明\n摘要：记录报销材料和发票处理方式",
            result_json={
                "title": "报销发票说明",
                "summary": "记录报销材料和发票处理方式",
                "tags": ["报销", "发票"],
                "suggested_category": "财务",
                "searchable_keywords": ["费用", "票据"],
            },
        )

        self.assertEqual(updated["analysis_actual_model"], "gpt-5.4-mini-2026-03-17")
        self.assertEqual(updated["analysis_title"], "报销发票说明")
        self.assertTrue(updated["analysis_tool_calls_supported"])
        self.assertEqual(self.store.list_items(query="费用")[0]["id"], item["id"])
        self.assertEqual(self.store.list_items(query="原始内容")[0]["id"], item["id"])

    def test_portable_paths_share_same_data_root(self):
        with tempfile.TemporaryDirectory() as temp_root:
            root = Path(temp_root)
            with patch.dict("os.environ", {"WIN_CLIPBOARD_AI_PORTABLE": "1"}):
                with patch.object(runtime_paths, "get_app_root", return_value=root):
                    self.assertEqual(runtime_paths.get_database_path(), root / "data" / "clipboard.db")
                    self.assertEqual(runtime_paths.get_assets_dir(), root / "data" / "assets")
                    self.assertEqual(runtime_paths.get_thumbs_dir(), root / "data" / "thumbs")
                    self.assertTrue((root / "data" / "assets").exists())
                    self.assertTrue((root / "data" / "thumbs").exists())

    def test_python_source_run_reuses_existing_pythonw_data_root(self):
        with tempfile.TemporaryDirectory() as temp_root:
            root = Path(temp_root)
            python_root = root / "python" / runtime_paths.APP_FOLDER_NAME
            pythonw_root = root / "pythonw" / runtime_paths.APP_FOLDER_NAME
            python_root.mkdir(parents=True)
            pythonw_root.mkdir(parents=True)
            (python_root / "clipboard.db").write_bytes(b"0" * 8192)
            (pythonw_root / "clipboard.db").write_bytes(b"0" * 8192)

            resolved = runtime_paths._resolve_non_portable_data_root(python_root)

            self.assertEqual(resolved, python_root)

            (pythonw_root / "clipboard.db").write_bytes(b"0" * 65536)

            self.assertEqual(runtime_paths._resolve_non_portable_data_root(python_root), pythonw_root)


if __name__ == "__main__":
    unittest.main()


def test_search_filters_before_loading_full_rows(tmp_path):
    store = ClipboardStore(tmp_path / 'search.db')
    queries = []
    try:
        first = store.save_text_item('early needle', created_at=1)
        second = store.save_text_item('middle', created_at=2)
        store.update_item_note(second['id'], 'needle note')
        store.set_item_pinned(first['id'], True)
        third = store.save_text_item('late needle', created_at=3)
        with store._conn:
            store._conn.execute('DELETE FROM fts_items WHERE item_id=?', (second['id'],))
        store._conn.set_trace_callback(queries.append)
        assert [r['id'] for r in store.list_items(query='NEEDLE')] == [first['id'], third['id'], second['id']]
        assert [r['id'] for r in store.list_items(query='needle', limit=1, offset=1)] == [third['id']]
        assert [r['id'] for r in store.list_items(query='needle', common_only=True)] == [first['id']]
        assert len(store.list_items(query='文本', category_id=first['category_id'])) == 3
        queries.clear()
        assert not store.list_items(query='not present')
        assert not any('JOIN analysis_results' in sql for sql in queries)
    finally:
        store.close()


def test_search_many_older_matches_keep_order_and_filters(tmp_path):
    store = ClipboardStore(tmp_path / 'many.db')
    try:
        for index in range(190):
            store.save_text_item(f'earlier {index}', created_at=10 + index)
        store.save_text_item('recent', created_at=999)
        store.set_item_favorite(store.list_items(query='earlier 50')[0]['id'], True)
        assert [r['text_content'] for r in store.list_items(query='earlier', limit=2)] == ['earlier 50', 'earlier 189']
        assert [r['text_content'] for r in store.list_items(query='earlier', offset=188)] == ['earlier 1', 'earlier 0']
        assert store.list_items(query='earlier', item_type='image') == []
    finally:
        store.close()
