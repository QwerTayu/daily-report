"""Slack で前の日に自分が書いた発言の数を数える。中身は読まず、保存もしない。

トークンは Slack のユーザートークン（xoxp-）をファイルで渡す。search:read がなくても使える
assistant.search.context で数える（search.messages は search:read がないと missing_scope になる）。
この API は呼べる回数が少なく、429 が返ると数分待たされる。待つのは合わせて MAX_WAIT_S 秒まで。
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

JST = timezone(timedelta(hours=9))
API = "https://slack.com/api/"
PAGE = 20          # assistant.search.context が 1 回に返す数（2026-12-19 に 20 で確かめた）
MAX_PAGES = 30
MAX_WAIT_S = 45 * 60

Call = Callable[[str, dict], dict]


class Slow(RuntimeError):
    """429 で待つ時間が、決めた上限を超えた。"""


def caller(token: str, opener=urllib.request.urlopen, sleep=time.sleep, max_wait_s: int = MAX_WAIT_S) -> Call:
    waited = 0

    def call(method: str, params: dict) -> dict:
        nonlocal waited
        while True:
            req = urllib.request.Request(API + method, data=urllib.parse.urlencode(params).encode(),
                                         headers={"Authorization": f"Bearer {token}"})
            try:
                with opener(req, timeout=30) as res:
                    data = json.load(res)
            except urllib.error.HTTPError as e:
                if e.code != 429:
                    raise
                wait = int(e.headers.get("Retry-After", "30"))
                if waited + wait > max_wait_s:
                    raise Slow(f"Slack の {method} が混んでいて、{waited} 秒待っても終わらなかった") from e
                waited += wait
                sleep(wait)
                continue
            if not data.get("ok"):
                raise RuntimeError(f"Slack の {method} が失敗した: {data.get('error')}")
            return data
    return call


def jst_day(ts: str) -> date:
    return datetime.fromtimestamp(float(ts), JST).date()


def count_messages(call: Call, day: date) -> int:
    """その日（JST）に自分が書いた発言の数。DM・プライベートチャンネルも数に入れる。"""
    me = call("auth.test", {})["user_id"]
    params = {"query": f"from:<@{me}> on:{day.isoformat()}", "content_types": "messages",
              "channel_types": "public_channel,private_channel,mpim,im", "limit": PAGE}
    seen = set()
    for _ in range(MAX_PAGES):
        res = call("assistant.search.context", params)
        for m in res.get("results", {}).get("messages", []):
            if m.get("author_user_id") == me and jst_day(m["message_ts"]) == day:
                seen.add((m.get("channel_id"), m["message_ts"]))
        cursor = (res.get("response_metadata") or {}).get("next_cursor")
        if not cursor:
            break
        params = {**params, "cursor": cursor}
    return len(seen)


def count(token_file: str, day: date, opener=urllib.request.urlopen) -> int:
    token = Path(token_file).expanduser().read_text(encoding="utf-8").strip()
    return count_messages(caller(token, opener), day)
