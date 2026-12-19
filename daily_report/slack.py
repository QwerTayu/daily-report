"""Slack で前の日に話したことを、したことの欄の行（extras/slack.json）にする。

読むのは、自分が公開チャンネルに書いたメッセージと、それが入っているスレッドの流れだけ。
DM・グループ DM・プライベートチャンネルは読まない（見られる人が限られた話を、日報で広げないため）。

トークンは Slack のユーザートークン（xoxp-）。要るスコープは search:read と channels:history。

外に出すものの決まり（モデルへの頼み方。prompt()）:
- 人の名前・チャンネルの名前・発言の引用は書かない。何について話したか・何を決めたかだけを書く
"""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Callable

JST = timezone(timedelta(hours=9))
API = "https://slack.com/api/"
MAX_PAGES = 5
THREAD_REPLIES = 30
TEXT_CHARS = 15000
MAX_LINES = 3
LINE_CHARS = 45

Call = Callable[[str, dict], dict]


@dataclass
class Talk:
    channel_id: str
    ts: str
    text: str
    thread_ts: str | None = None             # スレッドの中の発言なら、スレッドの親の ts
    thread: list[str] = field(default_factory=list)  # スレッドの流れ（ほかの人の発言も入る。モデルにだけ渡す）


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


def is_public(ch: dict) -> bool:
    return not (ch.get("is_private") or ch.get("is_im") or ch.get("is_mpim") or ch.get("is_group"))


def jst_day(ts: str) -> date:
    return datetime.fromtimestamp(float(ts), JST).date()


def thread_of(permalink: str) -> str | None:
    q = urllib.parse.parse_qs(urllib.parse.urlparse(permalink).query)
    return q.get("thread_ts", [None])[0]


def clean(text: str) -> str:
    """メンション・リンクを、名前や URL の出ない形にする。"""
    text = re.sub(r"<@[A-Z0-9]+(\|[^>]*)?>", "（人）", text)
    text = re.sub(r"<!(here|channel|everyone)[^>]*>", "（全体への呼びかけ）", text)
    text = re.sub(r"<!subteam\^[^>]*>", "（グループ）", text)
    text = re.sub(r"<#[A-Z0-9]+(\|[^>]*)?>", "（チャンネル）", text)
    text = re.sub(r"<(https?://[^|>]+)\|([^>]+)>", r"\2", text)
    text = re.sub(r"<https?://[^>]+>", "（リンク）", text)
    return " ".join(text.split())


def my_talks(call: Call, day: date) -> list[Talk]:
    """その日（JST）に自分が公開チャンネルに書いたもの。古い順。"""
    # after・before は日付の境目がタイムゾーンでずれるので、前後 1 日ずつ広めに取って ts で絞る
    query = f"from:me after:{day - timedelta(days=2)} before:{day + timedelta(days=2)}"
    out: dict[tuple[str, str], Talk] = {}
    for page in range(1, MAX_PAGES + 1):
        res = call("search.messages", {"query": query, "count": 100, "page": page,
                                       "sort": "timestamp", "sort_dir": "asc"})
        msgs = res.get("messages", {})
        for m in msgs.get("matches", []):
            ch = m.get("channel") or {}
            if not ch.get("id") or not is_public(ch) or jst_day(m["ts"]) != day:
                continue
            out[(ch["id"], m["ts"])] = Talk(ch["id"], m["ts"], clean(m.get("text", "")),
                                            thread_of(m.get("permalink", "")))
        if page >= (msgs.get("paging") or {}).get("pages", 1):
            break
    return sorted(out.values(), key=lambda t: float(t.ts))


def add_threads(call: Call, talks: list[Talk]) -> None:
    """自分が書いたスレッド（親か返信）の流れを足す。自分が親で返信のないものは、空のまま。"""
    seen: dict[tuple[str, str], list[str]] = {}
    for t in talks:
        key = (t.channel_id, t.thread_ts or t.ts)
        if key not in seen:
            try:
                res = call("conversations.replies", {"channel": key[0], "ts": key[1], "limit": THREAD_REPLIES})
                msgs = res.get("messages", [])
            except RuntimeError:
                msgs = []
            seen[key] = [clean(m.get("text", "")) for m in msgs] if len(msgs) > 1 else []
        t.thread = seen[key]


def fetch(token: str, day: date, opener=urllib.request.urlopen) -> list[Talk]:
    call = caller(token, opener)
    talks = my_talks(call, day)
    add_threads(call, talks)
    return talks


def material(talks: list[Talk]) -> str:
    """モデルに渡す材料。チャンネルは番号にし、名前を渡さない。"""
    ids: dict[str, int] = {}
    done: set[tuple[str, str]] = set()
    parts = []
    for t in talks:
        n = ids.setdefault(t.channel_id, len(ids) + 1)
        key = (t.channel_id, t.thread_ts or t.ts)
        if t.thread:
            if key in done:
                continue
            done.add(key)
            parts.append(f"[チャンネル{n}・スレッド]\n" + "\n".join(f"  - {x}" for x in t.thread))
        else:
            parts.append(f"[チャンネル{n}] 自分: {t.text}")
    return "\n".join(parts)[:TEXT_CHARS]


PROMPT = """あなたは日報の「Slack で話したこと」の欄を書く。下は、{day} に自分が Slack の公開チャンネルに書いたことと、自分が入ったスレッドの流れ。

{material}

決まり:
- 何について話したか・何を決めたかを、{max_lines} 行までにまとめる。1 行 {line_chars} 文字まで。話題が少なければ行を減らす
- 「〜について話した」「〜を決めた」「〜を共有した」のように、自分のしたことを文末が「た」の文で書く
- 人の名前・あだ名・チャンネルの名前・URL は書かない。発言をそのまま引かない
- ほかの人の個人的な事情（体調・家庭・成績など）は書かない
- 雑談だけの日は、「雑談が中心だった」のように 1 行にする
{retry}
答えは JSON だけを書く: {{"lines": ["...", "..."]}}
"""


def prompt(day: date, talks: list[Talk], retry: str = "") -> str:
    return PROMPT.format(day=day.isoformat(), material=material(talks), max_lines=MAX_LINES,
                         line_chars=LINE_CHARS, retry=retry)


def check_lines(got: dict) -> tuple[list[str], str]:
    """モデルの答えを確かめる。（行, 直してほしいこと）を返す。直すことがなければ空。"""
    lines = [str(x).strip() for x in got.get("lines", []) if str(x).strip()] if isinstance(got, dict) else []
    if not lines:
        return [], "lines が空だった。"
    problems = []
    if len(lines) > MAX_LINES:
        problems.append(f"{len(lines)} 行あった（{MAX_LINES} 行まで）。")
    long = [x for x in lines if len(x) > LINE_CHARS]
    if long:
        problems.append(f"{LINE_CHARS} 文字を超えた行があった: {long[0]}")
    if any(re.search(r"https?://|[@＠#＃]", x) for x in lines):
        problems.append("URL・@・# の入った行があった。")
    return lines, " ".join(problems)
