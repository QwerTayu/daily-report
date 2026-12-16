"""日報のカードを HTML にする。画像にするのは render.py。

カードの形（2026-12-10 に決めた）:
- 見出し「日報」と日付
- 数字のタイル 5 つ（上の段: Agent作業時間・こなしたAgentタスク、下の段: 金額の目安・作業した場所・コミット）
- タスクの区分の帯（件数）
- 使ったモデルの帯（時間）。会社ごとに色の系統を分ける（2026-12-15）
- したことの欄（分野ごとの 1 行の要約と、外から足した行）
- 右の縦書きの欄に一句（数字のタイルの右から、カードのいちばん下まで）
- 背景の画像があれば、透明度 50% で敷く
- 挿絵があれば、右下に重ねる。透明のある PNG はそのまま、白地の JPEG は白い所が透けるように掛け合わせる
"""

from __future__ import annotations

import base64
import html
import mimetypes
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .extras import Extra
from .stats import Stats, format_duration

WEEKDAYS = "月火水木金土日"
KIND_COLORS = ["#3f9a7a", "#2f6fb3", "#c4584f", "#8a6bbf", "#c58a2b", "#4d8fa8", "#a0607a"]
NO_KIND_COLOR = "#7f8a94"
MODEL_COLORS = {"claude": ["#c2410c", "#ea7a3c", "#f2a66f", "#f6c9a3"],
                "gemini": ["#2f6fb3", "#5b93cf", "#8fb6e0"],
                "gpt": ["#2d7a57", "#5aa383", "#8cc4a8"]}


@dataclass
class Summary:
    label: str  # 分野のラベル（例: サークル・個人）
    text: str   # 1 行の要約（隠す分野は「2 案件」のような数だけ）


@dataclass
class Card:
    day: date
    stats: Stats
    summaries: list[Summary] = field(default_factory=list)
    extras: list[Extra] = field(default_factory=list)
    haiku: str = ""
    background: Path | None = None
    doodle: Path | None = None


def _e(s: object) -> str:
    return html.escape(str(s), quote=True)


def _tile(label: str, value: str, unit: str = "") -> str:
    u = f"<em>{_e(unit)}</em>" if unit else ""
    return f'<div class="tile"><small>{_e(label)}</small><b>{value}{u}</b></div>'


def _duration_html(minutes: int | None) -> str:
    if minutes is None:
        return "—"
    s = format_duration(minutes)
    h, _, rest = s.partition("h")
    if not rest:  # 1 時間未満（例: 45min）
        return f"{_e(s[:-3])}<em>min</em>"
    return f"{_e(h)}<em>h</em>{_e(rest[:-3])}<em>min</em>"


def _band(title: str, items: list[tuple[str, int, str, str]]) -> str:
    """件数や時間の割合の帯と凡例。items は（名前, 量, 色, 凡例の数字）。"""
    if not items:
        return ""
    bar = "".join(f'<div style="flex:{n};background:{c}"></div>' for _, n, c, _ in items)
    legend = "".join(f'<span><i style="background:{c}"></i>{_e(k)} {_e(v)}</span>' for k, _, c, v in items)
    return (f'<div class="kinds"><small>{_e(title)}</small><div class="stack">{bar}</div>'
            f'<div class="legend">{legend}</div></div>')


def _short_duration(minutes: int) -> str:
    """凡例の時間の書き方。例: 1111 → 18h31m、44 → 44m。"""
    h, m = divmod(minutes, 60)
    return f"{h}h{m:02d}m" if h else f"{m}m"


def _model_colors(models) -> list[str]:
    """会社ごとに色の系統を分け（Claude は橙、Gemini は青、GPT は緑）、同じ会社の中は時間の長い順に濃い色から使う。"""
    used: dict[str, int] = {}
    out = []
    for u in models:
        pal = MODEL_COLORS.get(u.vendor, [NO_KIND_COLOR])
        out.append(pal[min(used.get(u.vendor, 0), len(pal) - 1)])
        used[u.vendor] = used.get(u.vendor, 0) + 1
    return out


def _data_uri(path: Path) -> str:
    mime = mimetypes.guess_type(path.name)[0] or "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"


def _background_css(path: Path | None) -> str:
    if not path or not path.is_file():
        return ""
    return (f'.card::before {{ content: ""; position: absolute; inset: 0; border-radius: inherit; '
            f'background: url("{_data_uri(path)}") center / cover; opacity: .5; }}')


def render_html(card: Card) -> str:
    s = card.stats
    tiles = "".join([
        _tile("Agent作業時間", _duration_html(s.active_minutes)),
        _tile("こなしたAgentタスク", _e(s.tasks), "件"),
        _tile("金額の目安", _e(f"${s.cost_usd:,.0f}") if s.cost_usd is not None else "—"),
        _tile("作業した場所", _e(s.repos), "repos"),
        _tile("コミット", _e(s.commits) if s.commits is not None else "—", "件" if s.commits is not None else ""),
    ])
    colors = {}
    for i, (k, _) in enumerate(x for x in s.kinds if x[0] != "区分なし"):
        colors[k] = KIND_COLORS[i % len(KIND_COLORS)]
    colors["区分なし"] = NO_KIND_COLOR
    kinds = _band("タスクの区分（件数）", [(k, n, colors[k], f"{n} 件") for k, n in s.kinds])
    kinds += _band("使ったモデル（時間）", [(u.name, u.minutes, c, _short_duration(u.minutes))
                                      for u, c in zip(s.models, _model_colors(s.models))])
    done_rows = [f'<p><span class="chip">{_e(x.label)}</span><span>{_e(x.text)}</span></p>' for x in card.summaries]
    for ex in card.extras:
        ls = "".join(f"<span>{_e(line)}</span>" for line in ex.lines)
        done_rows.append(f'<p class="multi"><span class="chip chip-extra">{_e(ex.label)}</span>'
                         f'<span class="ls">{ls}</span></p>')
    done = f'<div class="done">{"".join(done_rows)}</div>' if done_rows else ""
    # 句は、全角の空白で区切った句ごとに span にする。1 列で入らない日は、句ごとに列を分ける（下の fitHaiku）
    phrases = "".join(f'<span class="ph">{_e(x)}</span>' for x in card.haiku.split("　") if x)
    haiku = (f'<div class="haiku-cell"><div class="haiku-v">{phrases}</div></div>'
             if card.haiku else "")
    doodle = ""
    if card.doodle and card.doodle.is_file():
        # 透明のある PNG（ステッカー風の切り抜き）はそのまま重ね、白地の画像は白が透けるように掛け合わせる
        cls = "doodle" if card.doodle.suffix.lower() == ".png" else "doodle doodle-white"
        doodle = f'<img class="{cls}" alt="" src="{_data_uri(card.doodle)}">'
    day = card.day
    title = f"{day.isoformat()}（{WEEKDAYS[day.weekday()]}）"
    return TEMPLATE.format(bg=_background_css(card.background), title=_e(title), tiles=tiles,
                           kinds=kinds, done=done, haiku=haiku, doodle=doodle,
                           card_class="card has-doodle" if doodle else "card",
                           cols="minmax(0, 1fr) auto" if haiku else "1fr")


TEMPLATE = """<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Zen+Old+Mincho:wght@500&family=IBM+Plex+Sans+JP:wght@400;500;700&display=swap">
<style>
:root {{
  --base: #f4f6f8; --surf: #ffffff; --ink: #18212a; --sub: #66727e; --hair: #e1e6eb;
  --chip-bg: #e8eef5; --chip-fg: #2b4f75; --extra-bg: #eaf3ee; --extra-fg: #2d6b4f;
}}
html, body {{ margin: 0; background: #f4f6f8; }}
body {{ width: 600px; font-family: "IBM Plex Sans JP", "Hiragino Sans", "Noto Sans CJK JP", sans-serif; color: var(--ink); }}
.card {{ position: relative; background: var(--base); padding: 22px; display: grid; gap: 14px; }}  /* 角は四角。透明の角は Slack で黒く出る */
{bg}
.card > * {{ position: relative; }}
.head {{ display: flex; justify-content: space-between; align-items: baseline; }}
.head h1 {{ margin: 0; font-size: 20px; font-weight: 700; }}
.head span {{ color: var(--sub); font-size: 13px; font-variant-numeric: tabular-nums; }}
.layout {{ display: grid; grid-template-columns: {cols}; gap: 10px; }}
.main {{ display: grid; gap: 14px; min-width: 0; align-content: start; }}
.tiles {{ display: grid; grid-template-columns: repeat(6, 1fr); gap: 8px; }}
.tile {{ grid-column: span 2; background: var(--surf); border-radius: 10px; padding: 10px 12px; }}
.tile:nth-child(-n+2) {{ grid-column: span 3; }}
.tile small {{ display: block; color: var(--sub); font-size: 11px; letter-spacing: .04em; }}
.tile b {{ font-size: 22px; font-variant-numeric: tabular-nums; line-height: 1.3; white-space: nowrap; }}
.tile b em {{ font-style: normal; font-size: 12px; font-weight: 500; color: var(--sub); margin-left: 2px; }}
.kinds {{ background: var(--surf); border-radius: 10px; padding: 10px 12px; }}
.kinds small {{ color: var(--sub); font-size: 11px; }}
.stack {{ display: flex; height: 12px; border-radius: 6px; overflow: hidden; margin: 6px 0 8px; gap: 2px; }}
.legend {{ display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: 12px; color: var(--sub); }}
.legend i {{ display: inline-block; width: 8px; height: 8px; border-radius: 2px; margin-right: 4px; }}
.done {{ background: var(--surf); border-radius: 10px; padding: 4px 12px; min-width: 0; }}
.done p {{ margin: 0; padding: 8px 0; font-size: 13.5px; border-bottom: 1px solid var(--hair); display: flex; gap: 10px; word-break: auto-phrase; }}
.done p:last-child {{ border-bottom: 0; }}
.done p.multi {{ align-items: flex-start; }}
.chip {{ flex: none; font-size: 11px; padding: 1px 8px; border-radius: 999px; height: fit-content; background: var(--chip-bg); color: var(--chip-fg); font-weight: 500; }}
.chip-extra {{ background: var(--extra-bg); color: var(--extra-fg); }}
/* ラベルの幅をそろえ、本文の始まる位置を行ごとにそろえる */
.done .chip {{ width: 76px; box-sizing: border-box; text-align: center; white-space: nowrap; }}
.ls {{ display: grid; gap: 4px; min-width: 0; }}
.haiku-cell {{ position: relative; width: 58px; }}
.haiku-v {{ position: absolute; inset: 0; box-sizing: border-box; overflow: hidden; writing-mode: vertical-rl;
  font-family: "Zen Old Mincho", "Hiragino Mincho ProN", "Noto Serif CJK JP", serif; font-size: 22px; letter-spacing: .3em;
  background: var(--surf); border-radius: 10px; padding: 18px 0; display: flex; align-items: center; line-height: 1; white-space: nowrap; }}
.has-doodle .haiku-v {{ bottom: 112px; }}
.haiku-v .ph + .ph {{ margin-inline-start: 1em; }}  /* 1 列のとき、句の間を全角 1 字ぶん空ける */
/* 句ごとに列を分けるとき（右の列から上の句・中の句・下の句）。上の句は上、中の句は真ん中、下の句は下にそろえる */
.haiku-cell.multi .haiku-v {{ display: block; padding: 18px 12px; line-height: 1.7; white-space: normal; }}
.haiku-cell.multi .ph {{ display: block; margin: 0 0 0 0; margin-inline-end: -.3em; white-space: nowrap; }}  /* 句の途中では折り返さない。最後の字のあとの字間を打ち消して、下にそろえたとき下の余白を上とそろえる */
.haiku-cell.multi .ph:nth-child(2) {{ text-align: center; }}
.haiku-cell.multi .ph:last-child:not(:first-child) {{ text-align: end; }}
.has-doodle .done {{ padding-right: 56px; }}  /* 挿絵が文字に重ならないように、右を空ける */
.card > .doodle {{ position: absolute; right: 10px; bottom: 8px; width: 124px; height: 124px; object-fit: contain; }}
.card > .doodle-white {{ mix-blend-mode: multiply; }}
</style>
</head>
<body>
<div class="{card_class}">
  <div class="head"><h1>日報</h1><span>{title}</span></div>
  <div class="layout">
    <div class="main">
      <div class="tiles">{tiles}</div>
      {kinds}
      {done}
    </div>
    {haiku}
  </div>
  {doodle}
</div>
<script>
// 一句が欄の高さに収まるまで、文字を 1px ずつ小さくする。1 列で 16px まで縮めても入らなければ、
// 句ごとに列を分け（欄の幅を広げ）、もう一度 22px から縮める。16px でも入らなければ、欄を縦に伸ばす
// （カードが伸びる）。2026-12-12・12-13: 短いカードで、句が途中で切れた
// 列に分けたら、欄の幅を列の幅に詰める（左に余白が残らないように。2026-12-14）
// 横のはみ出しは、列に分けたときだけ見る（1 列のときは、字の幅で欄の幅をわずかに超えることがある）
// 列に分けたときは、句ごとの字の下端が、下の余白（padding）に入っていないかも見る。scrollHeight は
// 余白の中へのはみ出しを数えないので、いちばん長い句が余白まで伸び、下にそろえた句より下に出た（2026-12-14）
function over(el) {{
  if (el.scrollHeight > el.clientHeight) return true;
  if (!el.parentElement.classList.contains('multi')) return false;
  if (el.scrollWidth > el.clientWidth) return true;
  // 下にそろえた句は、最後の字間を打ち消したぶん（0.3 字）だけ余白に入るので、そこまでは許す
  var cs = getComputedStyle(el);
  var limit = el.getBoundingClientRect().bottom - parseFloat(cs.paddingBottom) + 0.3 * parseFloat(cs.fontSize) + 0.5;
  return Array.prototype.some.call(el.querySelectorAll('.ph'), function (ph) {{
    var r = document.createRange();
    r.selectNodeContents(ph);
    return r.getBoundingClientRect().bottom > limit;
  }});
}}
function shrink(el, min) {{
  var size = 22;
  el.style.fontSize = size + 'px';
  while (over(el) && size > min) {{ size -= 1; el.style.fontSize = size + 'px'; }}
  return !over(el);
}}
function fitHaiku() {{
  document.querySelectorAll('.haiku-v').forEach(function (el) {{
    if (shrink(el, 16)) return;
    var cell = el.parentElement;
    cell.classList.add('multi');
    var phs = el.querySelectorAll('.ph');
    cell.style.width = (phs.length * 40 + 24) + 'px';
    shrink(el, 16);
    var w = 0;
    phs.forEach(function (ph) {{ w += ph.getBoundingClientRect().width; }});
    cell.style.width = Math.ceil(w + 24) + 'px';  // 24 は左右の padding
    // 幅を詰めると左の欄が広がってカードが低くなることがあるので、入らなければ欄を縦に伸ばす
    for (var i = 0; i < 100 && over(el); i++) cell.style.minHeight = (cell.offsetHeight + 8) + 'px';
  }});
  document.body.dataset.ready = '1';
}}
(document.fonts ? document.fonts.ready : Promise.resolve()).then(fitHaiku);
</script>
</body>
</html>
"""
