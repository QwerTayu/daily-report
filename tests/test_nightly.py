"""daily_report.nightly のうち、外に出ない部分のテスト。データはすべて架空のもの。"""

import json
import tempfile
import unittest
from pathlib import Path

from daily_report import nightly
from daily_report import summaries
from tests.test_daily_report import LOG

HOME = summaries.Areas(order=["home"], labels={"home": "個人"})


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
            f.write_text(LOG.replace("commits: 42\n", "commits: 42\nrepo_areas: {alpha: home, beta: home, gamma: home}\n"),
                         encoding="utf-8")
            got = nightly.work_lines(f, HOME).splitlines()
        self.assertEqual(got[0], "- [実装] ログインの画面を作った")
        self.assertEqual(len(got), 2)  # 依頼 2。サブエージェント・記録漏れ・agy の会話の行は入れない
        self.assertEqual(nightly.work_lines(Path("/nonexistent.md"), HOME), "（記録なし）")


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



class HaikuText(unittest.TestCase):
    def test_norm_text(self):
        # 2026-12-10: 見本の句を消したら、区切りが「／」や空白なしで返ってきた
        self.assertEqual(nightly.norm_text("木枯らしや／コーヒーの湯気／傘を閉じ"), "木枯らしや　コーヒーの湯気　傘を閉じ")
        self.assertEqual(nightly.norm_text("冬の夜半 消えてたボタン  また灯る"), "冬の夜半　消えてたボタン　また灯る")
        self.assertEqual(nightly.norm_text("冬日和　ベンチに包み　箸を割る"), "冬日和　ベンチに包み　箸を割る")



class WorkLinesHidden(unittest.TestCase):
    def test_hidden_rows_are_not_passed(self):
        from tests.test_summaries import AREAS
        from tests.test_summaries import LOG as SLOG
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "2030-01-15.md"
            f.write_text(SLOG, encoding="utf-8")
            got = nightly.work_lines(f, AREAS)
        self.assertIn("画面を作った", got)
        for secret in ("取引先の機能", "またがった作業", "別の取引先", "知らないリポジトリ", "知らない分野"):
            self.assertNotIn(secret, got)



class Rules(unittest.TestCase):
    def test_default_and_file(self):
        self.assertEqual(nightly.rules({}), nightly.DEFAULT_RULES)
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "rules.txt"
            f.write_text("- 名前を入れてよい\n", encoding="utf-8")
            self.assertEqual(nightly.rules({"HAIKU_RULES_FILE": str(f)}), "- 名前を入れてよい")
            self.assertIn("- 名前を入れてよい", nightly.HAIKU_PROMPT.format(
                day="x", work="", diary="", dream="", retry="", previous="",
                rules=nightly.rules({"HAIKU_RULES_FILE": str(f)})))


class PreviousHaiku(unittest.TestCase):
    """12-19 の忘年会が、12-20 の日記にも入っていて 2 日続けて詠まれた（2026-12-21）。
    前の日の句と一瞬を頼みに渡し、同じ場面を選ばせないようにする。"""

    def test_reads_previous_day(self):
        from datetime import date
        with tempfile.TemporaryDirectory() as td:
            data = Path(td)
            d = data / "daily-report" / "2030-01-14"
            d.mkdir(parents=True)
            (d / "haiku.json").write_text(json.dumps(
                {"text": "年忘れ　二十八人　笑い声", "moment": "忘年会に 28 人が集まった夜"}, ensure_ascii=False),
                encoding="utf-8")
            got = nightly.previous_haiku(data, date(2030, 1, 15))
            self.assertIn("年忘れ　二十八人　笑い声", got)
            self.assertIn("忘年会に 28 人が集まった夜", got)
            prompt = nightly.HAIKU_PROMPT.format(day="2030-01-15", work="", diary="", dream="", retry="",
                                                 rules="", previous=got)
            self.assertIn("前の日の句", prompt)
            self.assertIn("忘年会に 28 人が集まった夜", prompt)

    def test_missing_or_broken(self):
        from datetime import date
        with tempfile.TemporaryDirectory() as td:
            data = Path(td)
            self.assertEqual(nightly.previous_haiku(data, date(2030, 1, 15)), "（なし）")
            d = data / "daily-report" / "2030-01-14"
            d.mkdir(parents=True)
            (d / "haiku.json").write_text("{", encoding="utf-8")
            self.assertEqual(nightly.previous_haiku(data, date(2030, 1, 15)), "（なし）")



class Stock(unittest.TestCase):
    def test_pick_stock(self):
        from datetime import date
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for d in ("2030-01-10", "2030-01-12", "2030-01-15", "2030-01-20"):
                (root / d).mkdir()
                (root / d / "doodle.png").write_bytes(b"x")
            (root / "2030-01-11").mkdir()  # 画像のない日は選ばない
            (root / "notes").mkdir()
            (root / "notes" / "doodle.png").write_bytes(b"x")  # 日付でないフォルダは選ばない
            day = date(2030, 1, 15)
            got = nightly.pick_stock(root, day, "doodle.png")
            self.assertIn(got.parent.name, ("2030-01-10", "2030-01-12"))  # その日とあとの日は選ばない
            self.assertEqual(got, nightly.pick_stock(root, day, "doodle.png"))
            self.assertIsNone(nightly.pick_stock(root, date(2030, 1, 10), "doodle.png"))


class DayStats(unittest.TestCase):
    def test_no_log_is_all_zero(self):
        # 2026-12-13: 作業をしなかった日にログがなく、カードを作らずに投稿もされなかった
        st = nightly.day_stats(Path("/nonexistent/2030-01-15.md"))
        self.assertEqual((st.active_minutes, st.tasks, st.cost_usd, st.repos, st.commits, st.kinds),
                         (0, 0, 0.0, 0, 0, []))

    def test_card_html_without_log(self):
        from datetime import date
        from daily_report.card import Card, render_html
        html = render_html(Card(day=date(2030, 1, 15), stats=nightly.day_stats(Path("/nonexistent.md")),
                                haiku="冬の朝"))
        self.assertIn("$0", html)
        self.assertIn("冬の朝", html)


if __name__ == "__main__":
    unittest.main()
