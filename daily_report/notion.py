"""Notion の会議の記録（データベース）から、前の日の会議の数を数える。中身は読まず、保存もしない。

トークンは Notion の連携（インテグレーション）のトークン。数えるデータベースを、連携に共有しておく。
数えるものは「データソースの ID:日付のプロパティ名」を , で区切って渡す。
"""

from __future__ import annotations

import json
import urllib.request
from datetime import date

API = "https://api.notion.com/v1/"
VERSION = "2025-09-03"
MAX_PAGES = 10


def parse_sources(text: str) -> list[tuple[str, str]]:
    out = []
    for part in filter(None, (x.strip() for x in text.split(","))):
        sid, _, prop = part.partition(":")
        if not sid.strip() or not prop.strip():
            raise ValueError(f"「データソースの ID:プロパティ名」の形でない: {part}")
        out.append((sid.strip(), prop.strip()))
    return out


def query(token: str, source_id: str, body: dict, opener=urllib.request.urlopen) -> dict:
    req = urllib.request.Request(API + f"data_sources/{source_id}/query", data=json.dumps(body).encode(),
                                 method="POST", headers={"Authorization": f"Bearer {token}",
                                                         "Notion-Version": VERSION,
                                                         "Content-Type": "application/json"})
    with opener(req, timeout=30) as res:
        return json.load(res)


def count_meetings(token: str, sources: list[tuple[str, str]], day: date, opener=urllib.request.urlopen) -> int:
    """日付のプロパティがその日のページの数（データソースをまたいで足す）。"""
    total = 0
    for sid, prop in sources:
        body: dict = {"filter": {"property": prop, "date": {"equals": day.isoformat()}}, "page_size": 100}
        for _ in range(MAX_PAGES):
            res = query(token, sid, body, opener)
            total += len(res.get("results", []))
            if not res.get("has_more"):
                break
            body["start_cursor"] = res["next_cursor"]
    return total
