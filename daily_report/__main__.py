"""日報を作るコマンド。

    python -m daily_report stats --log logs/2026-12-09.md
        カードの数字を JSON で出す。
    python -m daily_report materials --log logs/2026-12-09.md
        要約を書くモデルに渡す材料（行の内容・リポジトリ・区分と、分野ごとの作業ログ）を JSON で出す。
    python -m daily_report check-haiku --reading "しものよる とまるそうしん ほどくゆび"
        読みが五七五かを見る。外れていたら終了コード 3。
    python -m daily_report card --log ... [--summaries s.json] [--haiku h.json] [--extras DIR]
                                [--background IMG] [--doodle IMG] --html out.html [--png out.png]
        カードを作る。summaries は [{"label": "...", "text": "..."}]、haiku は {"text": "...", "reading": "..."}。
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from datetime import date
from pathlib import Path

from . import extras, haiku, stats, worklog
from .card import Card, Summary, render_html


def _day_of(log_path: Path) -> date:
    return date.fromisoformat(log_path.stem)


def cmd_stats(a):
    print(json.dumps(asdict(stats.compute(worklog.load(Path(a.log)))), ensure_ascii=False, indent=2))


def cmd_materials(a):
    log = worklog.load(Path(a.log))
    rows = [{"repos": r.repos, "kind": r.cells.get("区分", ""), "content": r.content,
             "subagent": r.is_subagent}
            for r in log.rows if not r.is_missing]
    print(json.dumps({"day": _day_of(Path(a.log)).isoformat(), "rows": rows, "sections": log.sections},
                     ensure_ascii=False, indent=2))


def cmd_check_haiku(a):
    ok, counts = haiku.check(a.reading)
    print(f"{'-'.join(map(str, counts))}: {'五七五' if ok else '五七五でない'}")
    if not ok:
        sys.exit(3)


def cmd_card(a):
    log_path = Path(a.log)
    st = stats.compute(worklog.load(log_path))
    summaries = []
    if a.summaries:
        summaries = [Summary(x["label"], x["text"]) for x in json.loads(Path(a.summaries).read_text(encoding="utf-8"))]
    text = ""
    if a.haiku:
        h = json.loads(Path(a.haiku).read_text(encoding="utf-8"))
        ok, counts = haiku.check(h.get("reading", ""))
        if not ok:
            sys.exit(f"一句が五七五でない（{'-'.join(map(str, counts))}）。作り直す: {h.get('text', '')}")
        text = h["text"]
    card = Card(day=_day_of(log_path), stats=st, summaries=summaries,
                extras=extras.load_dir(Path(a.extras)) if a.extras else [],
                haiku=text, background=Path(a.background) if a.background else None,
                doodle=Path(a.doodle) if a.doodle else None)
    out = Path(a.html)
    out.write_text(render_html(card), encoding="utf-8")
    print(f"HTML: {out}")
    if a.png:
        from .render import to_png
        to_png(out, Path(a.png))
        print(f"PNG: {a.png}")


def main():
    p = argparse.ArgumentParser(prog="daily_report")
    sp = p.add_subparsers(dest="cmd", required=True)
    for name in ("stats", "materials"):
        x = sp.add_parser(name)
        x.add_argument("--log", required=True)
    x = sp.add_parser("check-haiku")
    x.add_argument("--reading", required=True)
    x = sp.add_parser("card")
    x.add_argument("--log", required=True)
    x.add_argument("--summaries")
    x.add_argument("--haiku")
    x.add_argument("--extras")
    x.add_argument("--background")
    x.add_argument("--doodle", help="右下に重ねる挿絵（白地の画像）")
    x.add_argument("--html", required=True)
    x.add_argument("--png")
    a = p.parse_args()
    {"stats": cmd_stats, "materials": cmd_materials, "check-haiku": cmd_check_haiku, "card": cmd_card}[a.cmd](a)


if __name__ == "__main__":
    main()
