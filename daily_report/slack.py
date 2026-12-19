"""Slack で前の日に自分が書いた発言の数を数える。中身は読まず、保存もしない。

トークンは Slack のユーザートークン（xoxp-）。要るスコープは search:read だけ。
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from typing import Callable

JST = timezone(timedelta(hours=9))
API = "https://slack.com/api/"
MAX_PAGES = 10

Call = Callable[[str, dict], dict]


def caller(token: str, opener=urllib.request.urlopen) -> Call:
    def call(method: str, params: dict) -> dict:
        req = urllib.request.Request(API + method + "?" + urllib.parse.urlencode(params),
                                     headers={"Authorization": f"Bearer {token}"})
        with opener(req, timeout=30) as res:
            data = json.load(res)
        if not data.get("ok"):
            raise RuntimeError(f"Slack の {method} が失敗した: {data.get('error')}")
        return data
    return call


def jst_day(ts: str) -> date:
    return datetime.fromtimestamp(float(ts), JST).date()


def count_messages(call: Call, day: date) -> int:
    """その日（JST）に自分が書いた発言の数。"""
    # after・before は日付の境目がタイムゾーンでずれるので、前後に広めに取って ts で絞る
    query = f"from:me after:{day - timedelta(days=2)} before:{day + timedelta(days=2)}"
    seen = set()
    for page in range(1, MAX_PAGES + 1):
        res = call("search.messages", {"query": query, "count": 100, "page": page})
        msgs = res.get("messages", {})
        for m in msgs.get("matches", []):
            if jst_day(m["ts"]) == day:
                seen.add(((m.get("channel") or {}).get("id"), m["ts"]))
        if page >= (msgs.get("paging") or {}).get("pages", 1):
            break
    return len(seen)


def count(token: str, day: date, opener=urllib.request.urlopen) -> int:
    return count_messages(caller(token, opener), day)
