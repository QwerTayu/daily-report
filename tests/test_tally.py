"""会議と発言の数（daily_report.slack・notion と、nightly の tally）のテスト。通信はせず、答えを差し替える。データはすべて架空のもの。"""

import io
import json
import unittest
from datetime import date, datetime

from daily_report import nightly, notion, slack

DAY = date(2030, 1, 15)


def ts(hour: int, day: int = 15) -> str:
    return f"{datetime(2030, 1, day, hour, 0, tzinfo=slack.JST).timestamp():.6f}"


class SlackCount(unittest.TestCase):
    def test_counts_only_that_day_in_jst(self):
        pages = {1: [{"ts": ts(0), "channel": {"id": "C1"}}, {"ts": ts(23), "channel": {"id": "D1"}},
                     {"ts": ts(23, day=14), "channel": {"id": "C1"}}],
                 2: [{"ts": ts(1, day=16), "channel": {"id": "C1"}}, {"ts": ts(12), "channel": {"id": "C2"}}]}
        calls = []

        def call(method, params):
            calls.append(params)
            return {"ok": True, "messages": {"matches": pages[params["page"]], "paging": {"pages": 2}}}
        self.assertEqual(slack.count_messages(call, DAY), 3)  # 0 時・12 時・23 時。DM も数に入れる
        self.assertEqual(len(calls), 2)

    def test_error_is_raised(self):
        def opener(req, timeout):
            return io.BytesIO(json.dumps({"ok": False, "error": "invalid_auth"}).encode())
        with self.assertRaisesRegex(RuntimeError, "invalid_auth"):
            slack.count("x", DAY, opener=opener)


class NotionCount(unittest.TestCase):
    def test_parse_sources(self):
        self.assertEqual(notion.parse_sources("a:日付, b:Date"), [("a", "日付"), ("b", "Date")])
        with self.assertRaises(ValueError):
            notion.parse_sources("a")

    def test_counts_across_pages_and_sources(self):
        bodies = []

        def opener(req, timeout):
            body = json.loads(req.data)
            bodies.append((req.full_url, body))
            if "start_cursor" not in body and req.full_url.endswith("a/query"):
                return io.BytesIO(json.dumps({"results": [{}, {}], "has_more": True, "next_cursor": "n"}).encode())
            return io.BytesIO(json.dumps({"results": [{}], "has_more": False}).encode())
        got = notion.count_meetings("x", [("a", "日付"), ("b", "Date")], DAY, opener=opener)
        self.assertEqual(got, 4)
        self.assertEqual(bodies[0][1]["filter"], {"property": "日付", "date": {"equals": "2030-01-15"}})
        self.assertEqual(bodies[1][1]["start_cursor"], "n")


class Tally(unittest.TestCase):
    ENV = {"SLACK_USER_TOKEN": "s", "NOTION_TOKEN": "n", "NOTION_MEETINGS": "a:日付"}

    def test_text(self):
        got = nightly.tally(self.ENV, DAY, count_slack=lambda t, d: 34, count_notion=lambda t, s, d: 2)
        self.assertEqual(got, ("会議 2 件・発言 34 件", []))

    def test_zero_and_missing_are_left_out(self):
        got = nightly.tally({"SLACK_USER_TOKEN": "s"}, DAY, count_slack=lambda t, d: 0,
                            count_notion=lambda *a: self.fail("呼ばない"))
        self.assertEqual(got, ("", []))

    def test_failure_is_reported_and_rest_is_kept(self):
        def boom(*a):
            raise RuntimeError("だめ")
        text, problems = nightly.tally(self.ENV, DAY, count_slack=lambda t, d: 5, count_notion=boom)
        self.assertEqual(text, "発言 5 件")
        self.assertEqual(problems, ["会議の数: だめ"])

    def test_attach(self):
        sums = [{"label": "A", "text": "町を作った"}, {"label": "B", "text": "1 案件"}]
        self.assertEqual(nightly.attach_tally(sums, "A", "発言 3 件")[0]["text"], "町を作った（発言 3 件）")
        self.assertEqual(sums[0]["text"], "町を作った")  # 元の並びは書き換えない
        self.assertEqual(nightly.attach_tally(sums, "C", "発言 3 件")[-1], {"label": "C", "text": "発言 3 件"})
        self.assertIs(nightly.attach_tally(sums, "A", ""), sums)


if __name__ == "__main__":
    unittest.main()
