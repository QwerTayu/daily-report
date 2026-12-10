"""カードに載せる数字を、1 日分の工数のログから出す。"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from .worklog import DayLog

KIND_ORDER = ["仕様", "調査", "設計", "実装", "テスト", "運用", "打ち合わせ"]
NO_KIND = "区分なし"


@dataclass
class Stats:
    active_minutes: int | None  # 重複を除いた作業時間。ログに書かれていなければ None
    tasks: int                  # こなした Agent タスク（依頼・サブエージェント・agy の行）
    cost_usd: float | None      # 金額の目安（合計の行）
    repos: int                  # 作業した場所（リポジトリの数）
    commits: int | None         # コミット数。ログに書かれていなければ None
    kinds: list[tuple[str, int]]  # タスクの区分ごとの件数（多い順。区分なしは最後）


def _int(v: str | None) -> int | None:
    return int(v) if v is not None and v.isdigit() else None


def _usd(v: str) -> float | None:
    m = re.search(r"\$([0-9][0-9,]*(?:\.[0-9]+)?)", v or "")
    return float(m.group(1).replace(",", "")) if m else None


def compute(log: DayLog) -> Stats:
    counted = [r for r in log.rows if not r.is_missing]
    kinds = Counter((r.cells.get("区分") or NO_KIND) for r in counted)
    order = sorted((k for k in kinds if k != NO_KIND),
                   key=lambda k: (-kinds[k], KIND_ORDER.index(k) if k in KIND_ORDER else len(KIND_ORDER)))
    if NO_KIND in kinds:
        order.append(NO_KIND)
    repos = {name for r in log.rows for name in r.repos}
    return Stats(
        active_minutes=_int(log.frontmatter.get("active_minutes")),
        tasks=len(counted),
        cost_usd=_usd(log.total.cells.get("金額", "")) if log.total else None,
        repos=len(repos),
        commits=_int(log.frontmatter.get("commits")),
        kinds=[(k, kinds[k]) for k in order],
    )


def format_duration(minutes: int) -> str:
    """作業時間の書き方。例: 517 → 8h37min、45 → 45min。"""
    h, m = divmod(minutes, 60)
    return f"{h}h{m:02d}min" if h else f"{m}min"
