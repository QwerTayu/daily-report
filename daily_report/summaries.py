"""「したこと」の欄に載せる、分野ごとの 1 行の要約を作る。

分野は、ログの frontmatter の `repo_areas`（{リポジトリ: 分野}）で決める。リポジトリでない作業のフォルダ
（`<分野のフォルダ>/xxx` のようなパス）は、パスの最初のフォルダで決める。

分野の名前・ラベル・並び・隠す分野は、設定ファイル（JSON。git に入れない）に書く:

    {
      "order":  ["club", "work", "home"],                 # カードに並べる順
      "labels": {"club": "サークル", "work": "仕事", "home": "個人"},
      "hidden": ["work"],                                 # 中身を出さず、案件の数だけにする分野
      "dirs":   {"club-folder": "club", "home": "home"}   # 分野のフォルダの名前 → 分野
    }

外に出すものの決まり:
- 隠す分野と、分野のわからない行（設定にない分野を含む）は、要約を書くモデルにも渡さず、数だけにする。
  隠す分野は案件の数（リポジトリごと。リポジトリでないフォルダは、分野のフォルダの 1 つ下まで）、
  分野のわからない行は依頼の件数で数える。
  これはモデルに任せず、ここで決める。設定がなければ、すべての行が分野のわからない行になる
- 1 つの行が出せる分野と出さない分野にまたがったら、出さない方に数える
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .card import Summary
from .worklog import DayLog, Row

UNKNOWN = "unknown"
UNKNOWN_LABEL = "そのほか"
MAX_CHARS = 60


@dataclass
class Areas:
    order: list[str] = field(default_factory=list)
    labels: dict[str, str] = field(default_factory=dict)
    hidden: set[str] = field(default_factory=set)
    dirs: dict[str, str] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path | None) -> "Areas":
        if not path or not path.is_file():
            return cls()
        d = json.loads(path.read_text(encoding="utf-8"))
        return cls(order=list(d.get("order", [])), labels=dict(d.get("labels", {})),
                   hidden=set(d.get("hidden", [])), dirs=dict(d.get("dirs", {})))

    def known(self, area: str) -> bool:
        return area in self.labels

    def rank(self, area: str) -> int:
        return self.order.index(area) if area in self.order else len(self.order)

    def label(self, area: str) -> str:
        return self.labels.get(area, UNKNOWN_LABEL)


def parse_map(text: str) -> dict[str, str]:
    """`{a: home, b: club}` を辞書にする。"""
    body = text.strip().removeprefix("{").removesuffix("}")
    out = {}
    for pair in body.split(","):
        k, sep, v = pair.partition(":")
        if sep and k.strip() and v.strip():
            out[k.strip().strip('"')] = v.strip().strip('"')
    return out


def area_of(repo: str, repo_areas: dict[str, str], areas: Areas) -> str:
    if repo in repo_areas:
        return repo_areas[repo] if areas.known(repo_areas[repo]) else UNKNOWN
    first = repo.split("/")[0]
    if first in areas.dirs and areas.known(areas.dirs[first]):
        return areas.dirs[first]
    return UNKNOWN


def row_area(row: Row, repo_areas: dict[str, str], areas: Areas) -> str:
    found = {area_of(r, repo_areas, areas) for r in row.repos} or {UNKNOWN}
    if UNKNOWN in found:
        return UNKNOWN
    if found & areas.hidden:
        return sorted(found & areas.hidden, key=areas.rank)[0]
    return sorted(found, key=areas.rank)[0]


def project_of(repo: str) -> str:
    """案件の名前。リポジトリはその名前、分野のフォルダのパスは 2 つ目のフォルダまで。"""
    return "/".join(repo.split("/")[:2])


def is_request(row: Row) -> bool:
    """要約の材料にする行（依頼の行）。サブエージェント・記録漏れ・agy の会話の行は除く。"""
    return not (row.is_subagent or row.is_missing or row.content.startswith("（agy）"))


def shown_rows(log: DayLog, areas: Areas) -> list[tuple[str, Row]]:
    """モデルに渡してよい依頼の行と、その分野。隠す分野と、分野のわからない行は入れない。"""
    repo_areas = parse_map(log.frontmatter.get("repo_areas", ""))
    out = []
    for row in filter(is_request, log.rows):
        area = row_area(row, repo_areas, areas)
        if area != UNKNOWN and area not in areas.hidden:
            out.append((area, row))
    return out


@dataclass
class Plan:
    areas: Areas
    shown: dict[str, list[str]]   # 分野 → 行の内容（モデルに渡す）
    counts: dict[str, int]        # 数だけを出す分野 → 数（隠す分野は案件の数、分野のわからない行は件数）


def plan(log: DayLog, areas: Areas) -> Plan:
    repo_areas = parse_map(log.frontmatter.get("repo_areas", ""))
    shown: dict[str, list[str]] = {}
    counts: dict[str, int] = {}
    projects: dict[str, set[str]] = {}
    for row in filter(is_request, log.rows):
        area = row_area(row, repo_areas, areas)
        if area in areas.hidden:
            projects.setdefault(area, set()).update(
                project_of(r) for r in row.repos if area_of(r, repo_areas, areas) == area)
        elif area == UNKNOWN:
            counts[area] = counts.get(area, 0) + 1
        else:
            shown.setdefault(area, []).append(row.content)
    counts.update({a: len(ps) for a, ps in projects.items()})
    return Plan(areas, shown, counts)


def clip(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= MAX_CHARS else text[: MAX_CHARS - 1] + "…"


def build(p: Plan, written: dict[str, str] | None) -> list[Summary]:
    """モデルが書いた要約（ラベル → 文）と数から、カードの行を作る。要約がない分野は依頼の件数にする。"""
    written = written or {}
    out = []
    for area in sorted({*p.shown, *p.counts}, key=p.areas.rank):
        name = p.areas.label(area)
        if area in p.shown:
            text = written.get(name, "").strip()
            out.append(Summary(name, clip(text) if text else f"{len(p.shown[area])} 件"))
        else:
            unit = "案件" if area in p.areas.hidden else "件"
            out.append(Summary(name, f"{p.counts[area]} {unit}"))
    return out


PROMPT = """毎朝の日報のカードの「したこと」の欄に、分野ごとに 1 行の要約を書きます。
材料は、前の日（{day}）の作業の記録です（1 行が依頼 1 件）。

決まり:
- 分野ごとに、その日の作業を 1 文（{max_chars} 文字以内、句点なし）にまとめる。作業が多い日は、大きなもの 2〜3 個に絞る。件数は書かない
- 何を作った・直した・決めたかがわかる言葉にする。ファイル名・コマンド・ID は書かない
- 人の名前、団体や取引先の名前、秘密にしたほうがよい中身（URL・アドレス・値）は書かない
- 下の分野のラベルを、そのまま JSON のキーにする。ほかのキーは作らない

答えは、次の形の JSON だけを書く（ほかの文は書かない）:
{{{example}}}
{retry}
{materials}
"""


def prompt(day: str, p: Plan, retry: str = "") -> str:
    blocks = []
    for area in sorted(p.shown, key=p.areas.rank):
        lines = "\n".join(f"- {c}" for c in p.shown[area])
        blocks.append(f"--- {p.areas.label(area)} ---\n{lines}")
    example = ", ".join(f'"{p.areas.label(a)}": "..."' for a in sorted(p.shown, key=p.areas.rank))
    return PROMPT.format(day=day, max_chars=MAX_CHARS - 10, example=example, retry=retry,
                         materials="\n\n".join(blocks))
