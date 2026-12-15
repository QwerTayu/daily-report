"""カードに載せる数字を、1 日分の工数のログから出す。"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from .worklog import DayLog

KIND_ORDER = ["仕様", "調査", "設計", "実装", "テスト", "運用", "打ち合わせ"]
NO_KIND = "区分なし"


@dataclass
class ModelUse:
    name: str     # 短い名前（opus・neon・astra）
    vendor: str   # 色を分ける会社（claude・gemini・gpt・other）
    minutes: int  # 行の「Claude」列の時間の合計。並行した行も重ねて足すので、作業時間より長くなる


CLAUDE_FAMILIES = {"opus", "sonnet", "haiku", "fable"}
EFFORT_WORDS = {"low", "medium", "high", "xhigh", "max", "tiered"}


def short_model(model: str) -> tuple[str, str]:
    """ログのモデル名から、カードに出す短い名前と会社。
    例: opus-5-5 → opus、gemini-4-neon → neon、gpt-6.3-astra → astra、gemini-4-hydrogen-tiered-high → hydrogen。"""
    words = model.strip().removeprefix("claude-").split("-")
    if words[0] in ("gemini", "gpt"):
        vendor, words = words[0], words[1:]
    else:
        vendor = "claude" if words[0] in CLAUDE_FAMILIES else "other"
    name = "-".join(w for w in words if w.isalpha() and w not in EFFORT_WORDS)
    return name or model.strip(), vendor


def _hm(v: str) -> int:
    m = re.fullmatch(r"(\d+):(\d{2})", (v or "").strip())
    return int(m.group(1)) * 60 + int(m.group(2)) if m else 0


def model_uses(rows) -> list[ModelUse]:
    """モデルごとの時間（多い順）。1 行で 2 つ以上使ったときは、金額があれば金額の割合で、なければ等分で分ける。"""
    minutes: dict[str, float] = {}
    vendors: dict[str, str] = {}
    for r in rows:
        parts = [p.strip() for p in r.cells.get("モデル", "").split("・") if p.strip()]
        mins = _hm(r.cells.get("Claude", ""))
        if not parts or not mins:
            continue
        named = [(re.sub(r"\s+\$[\d.,]+$", "", p), _usd(p) or 0.0) for p in parts]
        total = sum(c for _, c in named)
        for model, cost in named:
            name, vendor = short_model(model)
            share = cost / total if total else 1 / len(named)
            minutes[name] = minutes.get(name, 0.0) + mins * share
            vendors[name] = vendor
    out = [ModelUse(n, vendors[n], round(m)) for n, m in minutes.items() if round(m) > 0]
    return sorted(out, key=lambda u: (-u.minutes, u.name))


@dataclass
class Stats:
    active_minutes: int | None  # 重複を除いた作業時間。ログに書かれていなければ None
    tasks: int                  # こなした Agent タスク（依頼・サブエージェント・agy の行）
    cost_usd: float | None      # 金額の目安（合計の行）
    repos: int                  # 作業した場所（リポジトリの数）
    commits: int | None         # コミット数。ログに書かれていなければ None
    kinds: list[tuple[str, int]]  # タスクの区分ごとの件数（多い順。区分なしは最後）
    models: list[ModelUse] = field(default_factory=list)  # 使ったモデルごとの時間（多い順）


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
        models=model_uses(log.rows),
    )


def format_duration(minutes: int) -> str:
    """作業時間の書き方。例: 517 → 8h37min、45 → 45min。"""
    h, m = divmod(minutes, 60)
    return f"{h}h{m:02d}min" if h else f"{m}min"
