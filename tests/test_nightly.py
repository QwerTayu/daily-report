"""daily_report.nightly のうち、外に出ない部分のテスト。データはすべて架空のもの。"""

import tempfile
import unittest
from pathlib import Path

from daily_report import nightly
from tests.test_daily_report import LOG


class Env(unittest.TestCase):
    def test_load_and_expand(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "a.env"
            f.write_text("# コメント\nHOST=example.invalid\nURL=https://${HOST}/r?day={day}\n\nEMPTY=\n", encoding="utf-8")
            env = nightly.expand(nightly.load_env(f))
        self.assertEqual(env["URL"], "https://example.invalid/r?day={day}")
        self.assertEqual(env["EMPTY"], "")


class Parse(unittest.TestCase):
    def test_parse_json_in_text(self):
        self.assertEqual(nightly.parse_json('はい。\n{"text": "a", "n": 1}\n以上'), {"text": "a", "n": 1})
        with self.assertRaises(ValueError):
            nightly.parse_json("JSON なし")

    def test_work_lines_skips_subagents_and_missing(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "2030-01-15.md"
            f.write_text(LOG, encoding="utf-8")
            got = nightly.work_lines(f).splitlines()
        self.assertEqual(got[0], "- [実装] ログインの画面を作った")
        self.assertEqual(len(got), 3)  # 依頼 2・agy 1。サブエージェントと記録漏れは入れない
        self.assertEqual(nightly.work_lines(Path("/nonexistent.md")), "（記録なし）")


class Sticker(unittest.TestCase):
    def test_outside_white_becomes_transparent(self):
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            self.skipTest("Pillow がない")
        with tempfile.TemporaryDirectory() as td:
            src, dst = Path(td) / "s.png", Path(td) / "d.png"
            im = Image.new("RGB", (100, 100), "white")
            d = ImageDraw.Draw(im)
            d.ellipse((20, 20, 80, 80), fill="black")       # 白い縁取りの外側の線
            d.ellipse((25, 25, 75, 75), fill="white")       # 縁取りの内側の白は残す
            d.ellipse((35, 35, 65, 65), fill="red")
            im.save(src)
            nightly.save_sticker(src, dst)
            out = Image.open(dst)
            self.assertEqual(out.mode, "RGBA")
            self.assertEqual(out.size, (61, 61))                # 外側の白を切り落とした
            self.assertEqual(out.getpixel((0, 0))[3], 0)        # 角は透明
            self.assertEqual(out.getpixel((10, 30))[3], 255)    # 縁取りの内側の白は残る


if __name__ == "__main__":
    unittest.main()
