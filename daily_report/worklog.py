"""工数のログ（logs/YYYY-MM-DD.md）を読む。

ログの形:
- frontmatter（--- で囲んだ YAML の 1 行ずつの値）。`active_minutes`・`commits` は、
  工数を記録するスクリプトが手元で数えて書いたもの（重複を除いた作業時間の分、コミット数）。
- 「## 工数」の表。列は `開始 | 終了 | リポジトリ | Claude | ユーザー | 出力 | 入力 | キャッシュ | 金額 | モデル | 区分 | 内容 | 成果物`。
  サブエージェントの行は内容が「└ サブ」で始まり、記録漏れの行は内容が「（記録漏れ。」で始まる。最後に「合計」の行がある。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

COLUMNS = ["開始", "終了", "リポジトリ", "Claude", "ユーザー", "出力", "入力", "キャッシュ",
           "金額", "モデル", "区分", "内容", "成果物"]


@dataclass
class Row:
    cells: dict[str, str]

    @property
    def content(self) -> str:
        return self.cells.get("内容", "")

    @property
    def is_subagent(self) -> bool:
        return self.content.startswith("└")

    @property
    def is_missing(self) -> bool:
        """記録漏れの行（内容のないターンを、あとから足したもの）。"""
        return self.content.startswith("（記録漏れ")

    @property
    def repos(self) -> list[str]:
        return [r.strip() for r in re.split(r"[・,、]", self.cells.get("リポジトリ", "")) if r.strip()]


@dataclass
class DayLog:
    frontmatter: dict[str, str]
    rows: list[Row]
    total: Row | None
    sections: dict[str, str] = field(default_factory=dict)  # 「## 工数」より後の「## <分野>」の本文


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        return {}, text
    fm = {}
    for line in m.group(1).split("\n"):
        key, sep, value = line.partition(":")
        if sep and key and not key.startswith((" ", "-")):
            fm[key.strip()] = value.strip()
    return fm, text[m.end():]


def _split_row(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse(text: str) -> DayLog:
    fm, body = parse_frontmatter(text)
    rows: list[Row] = []
    total = None
    sections: dict[str, str] = {}
    current = None
    buf: list[str] = []
    for line in body.split("\n"):
        h = re.match(r"## (.+)$", line)
        if h:
            if current and current != "工数":
                sections[current] = "\n".join(buf).strip()
            current, buf = h.group(1).strip(), []
            continue
        if current == "工数" and line.startswith("|"):
            cells = _split_row(line)
            if len(cells) != len(COLUMNS) or cells[0] == "開始" or set(cells[0]) <= {"-"}:
                continue
            row = Row(dict(zip(COLUMNS, cells)))
            if cells[0] == "合計":
                total = row
            else:
                rows.append(row)
        elif current:
            buf.append(line)
    if current and current != "工数":
        sections[current] = "\n".join(buf).strip()
    return DayLog(fm, rows, total, sections)


def load(path: Path) -> DayLog:
    return parse(path.read_text(encoding="utf-8"))
