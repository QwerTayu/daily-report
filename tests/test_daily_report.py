"""daily_report のテスト。`python3 -m unittest discover -s tests` で走らせる。データはすべて架空のもの。"""

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from daily_report import extras, haiku, stats, worklog
from daily_report.card import Card, Summary, render_html

LOG = """---
date: 2030-01-15
projects: [alpha, beta]
areas: ["[[areas/personal]]"]
active_minutes: 517
commits: 42
---
# 2030-01-15

## 工数

| 開始 | 終了 | リポジトリ | Claude | ユーザー | 出力 | 入力 | キャッシュ | 金額 | モデル | 区分 | 内容 | 成果物 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 09:00 | 09:30 | alpha | 0:20 | 未記入 | 10k | 100k | 1.0M | $3.00 | opus | 実装 | ログインの画面を作った | PR #1 |
| 09:05 | 09:25 | alpha | 0:18 | | 8k | 80k | 0.8M | $2.00 | opus | 実装 | └ サブ（general-purpose）: テストを書く | |
| 10:00 | 10:10 | alpha・beta | 0:05 | 未記入 | 1k | 10k | 0.1M | $0.50 | opus | 運用 | 2 つのリポジトリの設定をそろえた | |
| 11:00 | 11:20 | beta | 0:02 | 未記入 | 1k | 5k | 0.1M | $0.10 | opus |  | （記録漏れ。セッション 1234abcd） |  |
| 12:00 | 12:30 | gamma | 0:25 | 未記入 | | | | | agy | | （agy）会話 abcd1234 | |
| 合計 | | | 1:10 | 未記入 | 20k | 195k | 2.0M | $1,005.60 | opus $5.60 | | | |

## 個人

### したこと

- ログインの画面を作った。
"""


class Worklog(unittest.TestCase):
    def test_parse_rows_total_and_sections(self):
        log = worklog.parse(LOG)
        self.assertEqual(log.frontmatter["active_minutes"], "517")
        self.assertEqual(len(log.rows), 5)
        self.assertTrue(log.rows[1].is_subagent)
        self.assertTrue(log.rows[3].is_missing)
        self.assertEqual(log.rows[2].repos, ["alpha", "beta"])
        self.assertEqual(log.total.cells["金額"], "$1,005.60")
        self.assertIn("ログインの画面", log.sections["個人"])


class Stats(unittest.TestCase):
    def test_compute(self):
        s = stats.compute(worklog.parse(LOG))
        self.assertEqual(s.active_minutes, 517)
        self.assertEqual(s.tasks, 4)  # 依頼 2・サブ 1・agy 1。記録漏れと合計は数えない
        self.assertEqual(s.cost_usd, 1005.60)
        self.assertEqual(s.repos, 3)  # alpha・beta・gamma（記録漏れの行のリポジトリも場所には入る）
        self.assertEqual(s.commits, 42)
        self.assertEqual(s.kinds, [("実装", 2), ("運用", 1), ("区分なし", 1)])

    def test_missing_frontmatter_values(self):
        s = stats.compute(worklog.parse(LOG.replace("active_minutes: 517\n", "").replace("commits: 42\n", "")))
        self.assertIsNone(s.active_minutes)
        self.assertIsNone(s.commits)

    def test_format_duration(self):
        self.assertEqual(stats.format_duration(517), "8h37min")
        self.assertEqual(stats.format_duration(60), "1h00min")
        self.assertEqual(stats.format_duration(45), "45min")


class Models(unittest.TestCase):
    """使ったモデルの帯。2026-12-15 に足した。"""

    def test_short_model(self):
        self.assertEqual(stats.short_model("opus-5-5"), ("opus", "claude"))
        self.assertEqual(stats.short_model("opus-5-5-medium"), ("opus", "claude"))  # agy の中の Claude
        self.assertEqual(stats.short_model("gemini-4-neon"), ("neon", "gemini"))
        self.assertEqual(stats.short_model("gemini-4-hydrogen-tiered-high"), ("hydrogen", "gemini"))
        self.assertEqual(stats.short_model("gemini-3.5-flash-lite"), ("flash-lite", "gemini"))
        self.assertEqual(stats.short_model("gpt-6.3-astra"), ("astra", "gpt"))
        self.assertEqual(stats.short_model("agy"), ("agy", "other"))  # 名前の分からない agy の行

    def test_minutes_by_model(self):
        rows = [worklog.Row({"Claude": c, "モデル": m}) for c, m in [
            ("1:00", "opus-5-5"),
            ("0:40", "opus-5-5 $3.00・sonnet-5-5 $1.00"),  # 金額の割合で分ける（30 分と 10 分）
            ("0:30", "gemini-4-neon・gemini-4-carbon"),    # 金額がなければ等分（15 分ずつ）
            ("0:20", "gpt-6.3-astra"),
            ("0:00", "haiku-5-5"),                          # 0 分の行は出さない
            ("", "fable-5-2"),
            ("0:10", ""),
        ]]
        got = [(u.name, u.vendor, u.minutes) for u in stats.model_uses(rows)]
        self.assertEqual(got, [("opus", "claude", 90), ("astra", "gpt", 20), ("carbon", "gemini", 15),
                               ("neon", "gemini", 15), ("sonnet", "claude", 10)])

    def test_compute_includes_all_rows(self):
        # 記録漏れの行も、モデルの時間には入れる（20 + 18 + 5 + 2 分が opus、agy の行が 25 分）
        s = stats.compute(worklog.parse(LOG))
        self.assertEqual([(u.name, u.minutes) for u in s.models], [("opus", 45), ("agy", 25)])

    def test_card_band(self):
        s = stats.compute(worklog.parse(LOG))
        out = render_html(Card(day=date(2030, 1, 15), stats=s))
        self.assertIn("使ったモデル（時間）", out)
        self.assertIn("opus 45m", out)
        self.assertIn('style="flex:45;background:#c2410c"', out)  # Claude の 1 番目は濃い橙
        s.models = []
        self.assertNotIn("使ったモデル", render_html(Card(day=date(2030, 1, 15), stats=s)))


class Haiku(unittest.TestCase):
    def test_morae(self):
        self.assertEqual(haiku.morae("きょう"), 2)       # 小さい「ょ」は前と合わせて 1 音
        self.assertEqual(haiku.morae("がっこう"), 4)     # 「っ」は 1 音
        self.assertEqual(haiku.morae("らーめん"), 4)     # 「ー」「ん」は 1 音

    def test_check(self):
        self.assertEqual(haiku.check("ふるいけや かわずとびこむ みずのおと"), (True, [5, 7, 5]))
        self.assertEqual(haiku.check("ふるいけや/かわずとびこむ/みずのおと"), (True, [5, 7, 5]))
        self.assertFalse(haiku.check("ふるいけや かわずがとびこむ みずのおと")[0])  # 字余り
        self.assertFalse(haiku.check("ふるいけや")[0])


class Extras(unittest.TestCase):
    def test_load_dir(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "b.json").write_text(json.dumps({"label": "読書", "lines": ["本を30ページ読んだ"]}), encoding="utf-8")
            (d / "a.json").write_text(json.dumps({"label": "運動", "lines": ["走った"] * 7 + ["x" * 100]}), encoding="utf-8")
            (d / "broken.json").write_text("{", encoding="utf-8")
            (d / "empty.json").write_text(json.dumps({"label": "空", "lines": []}), encoding="utf-8")
            got = extras.load_dir(d)
        self.assertEqual([e.label for e in got], ["運動", "読書"])  # ファイル名の順。壊れたもの・空のものは飛ばす
        self.assertEqual(len(got[0].lines), extras.MAX_LINES)

    def test_clip(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "a.json").write_text(json.dumps({"label": "x", "lines": ["あ" * 100]}), encoding="utf-8")
            line = extras.load_dir(Path(td))[0].lines[0]
        self.assertEqual(len(line), extras.MAX_CHARS)
        self.assertTrue(line.endswith("…"))

    def test_missing_dir(self):
        self.assertEqual(extras.load_dir(Path("/nonexistent/extras")), [])


class CardHtml(unittest.TestCase):
    def test_render(self):
        card = Card(day=date(2030, 1, 15), stats=stats.compute(worklog.parse(LOG)),
                    summaries=[Summary("個人", "<script>画面を作った</script>")],
                    extras=[extras.Extra("読書", ["本を30ページ読んだ"])],
                    haiku="ふるいけや　かわずとびこむ　みずのおと")
        out = render_html(card)
        self.assertIn("2030-01-15（火）", out)
        self.assertIn("8<em>h</em>37<em>min</em>", out)
        self.assertIn("$1,006", out)
        self.assertIn("&lt;script&gt;画面を作った", out)  # 文は HTML として読まない
        self.assertIn("本を30ページ読んだ", out)
        self.assertIn('class="haiku-v"', out)

    def test_no_transparent_corners(self):
        # 2026-12-10: 角丸の外側を透明にしていたら、Slack で角が黒く出た。カードは四角にし、地を塗る
        import re
        out = render_html(Card(day=date(2030, 1, 15), stats=stats.compute(worklog.parse(LOG))))
        card_rule = re.search(r"\n\.card \{[^}]*\}", out).group(0)
        self.assertNotIn("border-radius", card_rule)
        self.assertNotIn("background: transparent", out)

    def test_chip_width_is_fixed(self):
        # 2026-12-10: ラベルの幅が違い、本文の始まる位置が行ごとにずれた
        import re
        out = render_html(Card(day=date(2030, 1, 15), stats=stats.compute(worklog.parse(LOG))))
        rule = re.search(r"\n\.done \.chip \{[^}]*\}", out)
        self.assertIsNotNone(rule)
        self.assertRegex(rule.group(0), r"[^-]width: \d+px")

    def test_haiku_phrases_can_become_columns(self):
        # 2026-12-12・12-13: 短いカードで、縦書きの句が途中で切れた。句ごとに span にし、
        # 入らない日は句ごとに列を分けて、それでも入らなければ欄を伸ばす（fitHaiku）
        out = render_html(Card(day=date(2030, 1, 15), stats=stats.compute(worklog.parse(LOG)),
                               haiku="冬の朝　白い息して　駅へ行く"))
        self.assertIn('<span class="ph">冬の朝</span><span class="ph">白い息して</span>'
                      '<span class="ph">駅へ行く</span>', out)
        self.assertIn(".haiku-cell.multi .ph", out)
        self.assertIn("minHeight", out)

    def test_haiku_fits_in_browser(self):
        # 欄の大きさはブラウザでしか決まらないので、描いて測る。短いカード（12/13 の形）と高いカードで、
        # 句がはみ出さないこと・句の途中で列が割れないこと・高いカードは 1 列のままであること
        import tempfile
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright がない")
        empty = stats.Stats(active_minutes=0, tasks=0, cost_usd=0.0, repos=0, commits=0, kinds=[])
        cases = [(empty, "けやき坂　冬の灯めざす　夕餉かな", True),
                 (empty, "しゅうでんの　しゃりょうのなかで　ちょっとねる", True),
                 (stats.compute(worklog.parse(LOG)), "持ち帰り　御苑のベンチ　冬ぬくし", None)]
        with sync_playwright() as p, tempfile.TemporaryDirectory() as td:
            try:
                browser = p.chromium.launch()
            except Exception as e:  # noqa: BLE001
                self.skipTest(f"Chromium がない: {e}")
            page = browser.new_page(viewport={"width": 600, "height": 800})
            for st, text, multi in cases:
                f = Path(td) / "c.html"
                f.write_text(render_html(Card(day=date(2030, 1, 15), stats=st, haiku=text)), encoding="utf-8")
                page.goto(f.as_uri())
                page.wait_for_selector("body[data-ready='1']")
                got = page.evaluate("""() => { const el = document.querySelector('.haiku-v');
                  return {sh: el.scrollHeight, ch: el.clientHeight, sw: el.scrollWidth, cw: el.clientWidth,
                          multi: el.parentElement.classList.contains('multi'),
                          cols: [...el.querySelectorAll('.ph')].map(x => x.getClientRects().length),
                          inner: [...el.querySelectorAll('.ph')].reduce((w, x) => w + x.getBoundingClientRect().width, 0),
                          tops: [...el.querySelectorAll('.ph')].map(x => {  // 箱ではなく、字の位置
                            const r = document.createRange(); r.selectNodeContents(x);
                            return r.getBoundingClientRect().top; }),
                          bottoms: [...el.querySelectorAll('.ph')].map(x => {
                            const r = document.createRange(); r.selectNodeContents(x);
                            return r.getBoundingClientRect().bottom; })}; }""")
                self.assertLessEqual(got["sh"], got["ch"], text)
                self.assertLessEqual(got["sw"], got["cw"], text)
                if got["multi"]:
                    self.assertEqual(got["cols"], [1, 1, 1], text)  # 句の途中で列が割れない
                    # 2026-12-14: 欄の幅が列より広く、左に余白が残った。幅は列＋左右の padding に詰める
                    self.assertLessEqual(got["cw"] - got["inner"], 26, text)
                    # 上の句は上、中の句は真ん中、下の句は下にそろえる
                    self.assertLess(got["tops"][0], got["tops"][2], text)
                    # 2026-12-14: いちばん長い中の句が下の余白まで伸び、下の句より下に出た
                    self.assertGreaterEqual(got["bottoms"][2] + 0.5, max(got["bottoms"]), text)
                if multi:
                    self.assertTrue(got["multi"], text)
            browser.close()

    def test_render_without_optional_parts(self):
        s = stats.compute(worklog.parse(LOG.replace("commits: 42\n", "")))
        out = render_html(Card(day=date(2030, 1, 15), stats=s))
        self.assertNotIn('class="haiku-v"', out)
        self.assertNotIn('class="done"', out)
        self.assertIn("<small>コミット</small><b>—</b>", out)


if __name__ == "__main__":
    unittest.main()
