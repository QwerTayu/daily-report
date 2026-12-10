"""ほかの仕組みから、カードに行を足す口。

1 日分の材料のフォルダ（例: <材料>/2026-12-09/extras/）に、行を返すものごとに JSON を 1 つ置く。

    {"label": "英語", "lines": ["英語の練習は34分（目標20分、1日つづいた）", "瞬間英作文は10枚言えた"]}

- label はカードのラベル（したことの欄の左の札）。lines は、そのまま 1 行ずつ並べる文。
- ファイル名の順に並べる。読めないファイル・lines が空のものは飛ばす（その日はその行を出さない）。
- 行の文は、置く側が短く整えておく。ここでは長さで切るだけにする。
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

MAX_LINES = 5
MAX_CHARS = 60


@dataclass
class Extra:
    label: str
    lines: list[str]


def _clip(s: str) -> str:
    s = " ".join(s.split())
    return s if len(s) <= MAX_CHARS else s[: MAX_CHARS - 1] + "…"


def load_dir(d: Path) -> list[Extra]:
    if not d.is_dir():
        return []
    out = []
    for f in sorted(d.glob("*.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            label = str(data["label"]).strip()
            lines = [_clip(str(x)) for x in data.get("lines", []) if str(x).strip()][:MAX_LINES]
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f"{f.name} を読めなかったので飛ばす: {e}", file=sys.stderr)
            continue
        if label and lines:
            out.append(Extra(label, lines))
    return out
