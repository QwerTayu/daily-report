"""daily_report.slack のテスト。Slack には通信せず、答えを差し替える。データはすべて架空のもの。"""

import unittest
from datetime import date, datetime

from daily_report import nightly, slack

DAY = date(2030, 1, 15)


def ts(hour: int, day: int = 15) -> str:
    return f"{datetime(2030, 1, day, hour, 0, tzinfo=slack.JST).timestamp():.6f}"


PUBLIC = {"id": "C1", "name": "general", "is_channel": True, "is_private": False}
PRIVATE = {"id": "G1", "name": "secret", "is_private": True}
DM = {"id": "D1", "is_im": True}


def fake_call(matches, replies=None, pages=1):
    calls = []

    def call(method, params):
        calls.append((method, params))
        if method == "search.messages":
            return {"ok": True, "messages": {"matches": matches if params["page"] == 1 else [],
                                             "paging": {"pages": pages}}}
        if method == "conversations.replies":
            return {"ok": True, "messages": (replies or {}).get(params["ts"], [])}
        raise AssertionError(method)
    return call, calls


class MyTalks(unittest.TestCase):
    def test_only_public_and_that_day(self):
        call, _ = fake_call([
            {"ts": ts(10), "text": "会場の下見に行く", "channel": PUBLIC, "permalink": "https://x.invalid/p1"},
            {"ts": ts(11), "text": "ひみつの話", "channel": PRIVATE, "permalink": ""},
            {"ts": ts(12), "text": "DM の話", "channel": DM, "permalink": ""},
            {"ts": ts(23, day=14), "text": "前の日", "channel": PUBLIC, "permalink": ""},
            {"ts": ts(1, day=16), "text": "次の日", "channel": PUBLIC, "permalink": ""},
        ])
        got = slack.my_talks(call, DAY)
        self.assertEqual([t.text for t in got], ["会場の下見に行く"])

    def test_threads_are_read_once(self):
        parent = ts(9)
        call, calls = fake_call([
            {"ts": ts(10), "text": "返信1", "channel": PUBLIC, "permalink": f"https://x.invalid/p?thread_ts={parent}&cid=C1"},
            {"ts": ts(11), "text": "返信2", "channel": PUBLIC, "permalink": f"https://x.invalid/p?thread_ts={parent}&cid=C1"},
            {"ts": ts(12), "text": "ひとりごと", "channel": PUBLIC, "permalink": "https://x.invalid/p3"},
        ], replies={parent: [{"text": "親"}, {"text": "返信1"}, {"text": "返信2"}],
                    ts(12): [{"text": "ひとりごと"}]})
        talks = slack.my_talks(call, DAY)
        slack.add_threads(call, talks)
        self.assertEqual(talks[0].thread, ["親", "返信1", "返信2"])
        self.assertEqual(talks[2].thread, [])  # 返信のない自分の発言は、スレッドにしない
        self.assertEqual(sum(1 for m, _ in calls if m == "conversations.replies"), 2)
        text = slack.material(talks)
        self.assertEqual(text.count("スレッド"), 1)  # 同じスレッドは 1 回だけ渡す
        self.assertIn("[チャンネル1] 自分: ひとりごと", text)
        self.assertNotIn("general", text)  # チャンネルの名前は渡さない

    def test_paging_stops(self):
        call, calls = fake_call([], pages=1)
        self.assertEqual(slack.my_talks(call, DAY), [])
        self.assertEqual(len(calls), 1)


class Clean(unittest.TestCase):
    def test_hides_names_and_urls(self):
        got = slack.clean("<@U123|taro> さん <!here> <#C9|random> を見て <https://e.invalid/a|資料> <https://e.invalid/b>")
        self.assertEqual(got, "（人） さん （全体への呼びかけ） （チャンネル） を見て 資料 （リンク）")


class CheckLines(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(slack.check_lines({"lines": ["会場の動線について話した"]}), (["会場の動線について話した"], ""))

    def test_problems(self):
        self.assertIn("行あった", slack.check_lines({"lines": ["a", "b", "c", "d"]})[1])
        self.assertIn("文字を超えた", slack.check_lines({"lines": ["あ" * 50]})[1])
        self.assertIn("URL", slack.check_lines({"lines": ["@taro と話した"]})[1])
        self.assertTrue(slack.check_lines({"lines": []})[1])


class MakeSlack(unittest.TestCase):
    def setUp(self):
        self.orig = nightly.ask_claude

    def tearDown(self):
        nightly.ask_claude = self.orig

    def test_retry_then_ok(self):
        answers = iter(['{"lines": ["https://e.invalid を共有した"]}', '{"lines": ["資料を共有した"]}'])
        prompts = []
        nightly.ask_claude = lambda env, p, model="haiku": (prompts.append(p), next(answers))[1]
        fetch = lambda token, day: [slack.Talk("C1", ts(10), "資料です")]
        got = nightly.make_slack({"SLACK_USER_TOKEN": "x"}, DAY, fetch=fetch)
        self.assertEqual(got, {"label": "Slack", "lines": ["資料を共有した"]})
        self.assertIn("前の答えを直す", prompts[1])

    def test_no_talk(self):
        nightly.ask_claude = lambda *a, **k: self.fail("呼ばない")
        self.assertIsNone(nightly.make_slack({"SLACK_USER_TOKEN": "x"}, DAY, fetch=lambda t, d: []))


if __name__ == "__main__":
    unittest.main()
