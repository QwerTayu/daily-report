"""Notion の会議の記録（データベース）から、前の日の会議の数を数える。中身は読まず、保存もしない。

トークンは Notion の連携（インテグレーション）のトークン。数えるデータベースを、連携に共有しておく。
数えるものは「データソースの ID:日付のプロパティ名:出席者のプロパティ名」を , で区切って渡す。
自分の Notion のユーザー ID を渡すと、出席者（people）に自分が入っている会議だけを数える。
"""

from __future__ import annotations

import json
import urllib.request
from datetime import date

API = "https://api.notion.com/v1/"
VERSION = "2025-09-03"
MAX_PAGES = 10


Source = tuple[str, str, str]  # データソースの ID・日付のプロパティ名・出席者のプロパティ名（なければ空）


def parse_sources(text: str) -> list[Source]:
    out = []
    for part in filter(None, (x.strip() for x in text.split(","))):
        sid, date_prop, people = ([x.strip() for x in part.split(":")] + [""])[:3]
        if not sid or not date_prop:
            raise ValueError(f"「データソースの ID:日付のプロパティ名:出席者のプロパティ名」の形でない: {part}")
        out.append((sid, date_prop, people))
    return out


def query(token: str, source_id: str, body: dict, opener=urllib.request.urlopen) -> dict:
    req = urllib.request.Request(API + f"data_sources/{source_id}/query", data=json.dumps(body).encode(),
                                 method="POST", headers={"Authorization": f"Bearer {token}",
                                                         "Notion-Version": VERSION,
                                                         "Content-Type": "application/json"})
    with opener(req, timeout=30) as res:
        return json.load(res)


def count_meetings(token: str, sources: list[Source], day: date, me: str = "",
                   opener=urllib.request.urlopen) -> int:
    """日付がその日で、出席者に自分（me）が入っているページの数（データソースをまたいで足す）。"""
    total = 0
    for sid, date_prop, people in sources:
        cond: dict = {"property": date_prop, "date": {"equals": day.isoformat()}}
        if me and people:
            cond = {"and": [cond, {"property": people, "people": {"contains": me}}]}
        body: dict = {"filter": cond, "page_size": 100}
        for _ in range(MAX_PAGES):
            res = query(token, sid, body, opener)
            total += len(res.get("results", []))
            if not res.get("has_more"):
                break
            body["start_cursor"] = res["next_cursor"]
    return total
