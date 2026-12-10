"""summaries のテスト。データはすべて架空のもの。"""

import unittest

from daily_report import summaries, worklog

LOG = """---
date: 2030-01-15
repo_areas: {alpha: home, beta: club, secret: work, secret2: work, odd: somewhere}
---
# 2030-01-15

## 工数

| 開始 | 終了 | リポジトリ | Claude | ユーザー | 出力 | 入力 | キャッシュ | 金額 | モデル | 区分 | 内容 | 成果物 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 09:00 | 09:30 | alpha | 0:20 | 未記入 | | | | $1 | opus | 実装 | 画面を作った | |
| 09:05 | 09:25 | alpha | 0:18 | | | | | $1 | opus | 実装 | └ サブ（general-purpose）: テスト | |
| 10:00 | 10:10 | beta | 0:05 | 未記入 | | | | $1 | opus | 運用 | 設定をそろえた | |
| 10:30 | 10:40 | secret | 0:05 | 未記入 | | | | $1 | opus | 実装 | 取引先の機能の中身 | |
| 10:50 | 11:00 | alpha・secret | 0:05 | 未記入 | | | | $1 | opus | 実装 | またがった作業の中身 | |
| 10:55 | 11:00 | secret2 | 0:05 | 未記入 | | | | $1 | opus | 実装 | 別の取引先の中身 | |
| 11:00 | 11:20 | gamma | 0:02 | 未記入 | | | | $1 | opus | 調査 | 知らないリポジトリの中身 | |
| 11:30 | 11:40 | odd | 0:02 | 未記入 | | | | $1 | opus | 調査 | 知らない分野の中身 | |
| 11:50 | 12:00 | home-dir/notes | 0:02 | 未記入 | | | | $1 | opus | 調査 | ノートを整えた | |
| 12:00 | 12:20 | beta | 0:02 | 未記入 | | | | $1 | opus |  | （記録漏れ。セッション 1234abcd） |  |
| 12:00 | 12:30 | alpha | 0:25 | 未記入 | | | | | agy | | （agy）会話 abcd1234 | |
| 合計 | | | 1:10 | 未記入 | | | | $9 | opus | | | |
"""


AREAS = summaries.Areas(order=["club", "work", "home"],
                        labels={"club": "サークル", "work": "仕事", "home": "個人"},
                        hidden={"work"}, dirs={"home-dir": "home"})


class Summaries(unittest.TestCase):
    def setUp(self):
        self.plan = summaries.plan(worklog.parse(LOG), AREAS)

    def test_hidden_rows_never_reach_the_model(self):
        prompt = summaries.prompt("2030-01-15", self.plan)
        for secret in ("取引先の機能", "またがった作業", "別の取引先", "知らないリポジトリ", "知らない分野"):
            self.assertNotIn(secret, prompt)
        self.assertIn("画面を作った", prompt)
        self.assertIn("ノートを整えた", prompt)  # 分野のフォルダのパスは、最初のフォルダで分野を決める
        self.assertNotIn("テスト", prompt)       # サブエージェント・記録漏れ・agy の行は渡さない
        self.assertNotIn("abcd", prompt)

    def test_counts(self):
        self.assertEqual(self.plan.shown, {"home": ["画面を作った", "ノートを整えた"], "club": ["設定をそろえた"]})
        # 隠す分野は案件の数（secret の 2 行と secret2 の 1 行で 2 案件）、分野のわからない行は件数
        self.assertEqual(self.plan.counts, {"work": 2, summaries.UNKNOWN: 2})

    def test_project_of(self):
        self.assertEqual(summaries.project_of("repo"), "repo")
        self.assertEqual(summaries.project_of("work-dir/case-a/notes"), "work-dir/case-a")

    def test_hidden_counts_projects_not_rows(self):
        one = LOG.replace("| 10:55 | 11:00 | secret2 |", "| 10:55 | 11:00 | secret |")
        self.assertEqual(summaries.plan(worklog.parse(one), AREAS).counts["work"], 1)

    def test_build(self):
        got = summaries.build(self.plan, {"サークル": "設定をそろえた", "個人": "画面を作った", "仕事": "漏れた中身"})
        self.assertEqual([(s.label, s.text) for s in got], [
            ("サークル", "設定をそろえた"), ("仕事", "2 案件"), ("個人", "画面を作った"), ("そのほか", "2 件")])

    def test_build_without_model(self):
        got = summaries.build(self.plan, None)
        self.assertEqual([s.text for s in got], ["1 件", "2 案件", "2 件", "2 件"])

    def test_without_config_everything_is_count_only(self):
        p = summaries.plan(worklog.parse(LOG), summaries.Areas())
        self.assertEqual(p.shown, {})
        self.assertNotIn("画面を作った", summaries.prompt("2030-01-15", p))

    def test_load_config(self):
        import json
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "areas.json"
            f.write_text(json.dumps({"order": ["club"], "labels": {"club": "サークル"}, "hidden": [], "dirs": {}}),
                         encoding="utf-8")
            a = summaries.Areas.load(f)
        self.assertEqual(a.label("club"), "サークル")
        self.assertEqual(summaries.Areas.load(Path("/nonexistent.json")).labels, {})

    def test_clip(self):
        self.assertEqual(len(summaries.clip("あ" * 100)), summaries.MAX_CHARS)

    def test_parse_map(self):
        self.assertEqual(summaries.parse_map("{a: home, b-c: club}"), {"a": "home", "b-c": "club"})
        self.assertEqual(summaries.parse_map(""), {})


if __name__ == "__main__":
    unittest.main()
