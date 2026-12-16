import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


class LucideIconAssetTests(unittest.TestCase):
    def test_every_committed_svg_renders(self):
        from PyQt6.QtWidgets import QApplication
        from ui.icon import pixmap

        app = QApplication.instance() or QApplication([])
        icon_dir = SRC_DIR / "ui" / "assets" / "icons"
        svgs = sorted(icon_dir.glob("*.svg"))
        self.assertGreaterEqual(len(svgs), 10, "导航与分类图标素材缺失")
        for svg in svgs:
            pm = pixmap(svg.stem, 16, "#5c6166")
            self.assertFalse(pm.isNull(), f"图标渲染失败: {svg.name}")

    def test_nav_icon_names_have_matching_asset(self):
        icon_dir = SRC_DIR / "ui" / "assets" / "icons"
        nav_keys = ["history", "favorites", "capture", "record", "videos",
                    "assistant", "organization", "translate", "data", "settings"]
        for key in nav_keys:
            self.assertTrue((icon_dir / f"{key}.svg").exists(), f"缺少导航图标 {key}.svg")


if __name__ == "__main__":
    unittest.main()
