"""夜のうちに、日報の材料（一句・背景・挿絵・外の行・したことの要約）とカードの画像を作って、材料のリポジトリに push する。

常に動いているサーバーで、毎朝（例: 4:30）前の日の分を作る。朝の投稿は、ここで置いた材料を読む。

    python -m daily_report.nightly --env ~/.config/daily-report/nightly.env [--day 2030-01-15] [--no-push]

設定（env ファイル。git に入れない）:
    DATA_REPO      材料のリポジトリ（工数のログ logs/ がある。ここに daily-report/<日付>/ を書いて push する）
    DIARY_DIR      その日の気分を拾う日記のフォルダ（<日付>.md）。なくてもよい
    DIARY_REPO     日記のリポジトリ（毎回 pull する）。なくてもよい
                   一句には、DATA_REPO/dreams/<日付>.md（Claude のその日の振り返り）も、あれば渡す
    INCLUDE        ほかの env ファイルも読む（, で区切る。秘密の値を分けて置くため）
    CLAUDE_BIN     claude コマンド（既定 claude）。トークンは CLAUDE_CODE_OAUTH_TOKEN
    HAIKU_MODEL    一句を詠むモデル（既定 sonnet）
    HAIKU_RULES_FILE  一句で書いてよいこと・書かないことの決まり（テキスト。git に入れない）。
                   なければ、名前も仕事の中身も入れない控えめな決まりにする
    AREAS_FILE     分野の設定（JSON。git に入れない。形は summaries.py）。なければ、したことの欄は件数だけになる
    AGY_BIN        agy コマンド（既定 agy）。画像を作る
    EXTRA_<名前>_LABEL / EXTRA_<名前>_URL / EXTRA_<名前>_HEADERS
                   外から行を取る口。URL の {day} は日付に替える。HEADERS は「ヘッダー名=環境変数名」を , で区切る。
                   答えは {"lines": [...]} の JSON。lines だけを保存し、ほかの欄は保存しない
    TALLY_LABEL    会議と発言の数を、末尾に付ける行のラベル（例: 分野のラベル）。なければ数えない
    SLACK_TOKEN_FILE  Slack のユーザートークンを書いたファイル。あれば、前の日の自分の発言を数える（slack.py）
    NOTION_TOKEN / NOTION_MEETINGS / NOTION_USER_ID
                   Notion の連携のトークンと、会議の記録のデータソース（「ID:日付のプロパティ名:出席者のプロパティ名」を
                   , で区切る）と、自分のユーザー ID。あれば、前の日に自分が出た会議を数える（notion.py）

置くもの（DATA_REPO/daily-report/<日付>/）:
    haiku.json        {"text", "reading", "motif", "mood", "moment"}（moment は句の元にした一瞬。カードには出さない）
    background.jpg    淡い抽象画（作れなかった日は、前の日までの分から選んで写す。1 つもなければ置かない）
    doodle.png        クレヨンのステッカー風の挿絵。まわりは透明（作れなかった日は、背景と同じく前の分から選ぶ）
    extras/<名前>.json {"label", "lines"}
    summaries.json    [{"label", "text"}]。したことの欄の、分野ごとの 1 行
    card.png          朝に投稿するカード（Playwright が入っていないときは作らない）

外に出すものの決まり:
- 日記と振り返り（dreams）の中身は、一句を作るモデル（Claude）にだけ渡す。画像を作るモデルには、一句と、描くもの・色の言葉だけを渡す
- 画像には文字を入れない。日記から人の名前や出来事をそのまま描かない
- 隠す分野と、分野のわからない行は、要約・一句のモデルにも渡さず、したことの欄は件数だけにする（summaries.py）
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import extras as extras_mod
from . import haiku as haiku_check
from . import notion, slack, stats, summaries, worklog

JST = timezone(timedelta(hours=9))
DIARY_CHARS = 20000
DREAM_CHARS = 12000
HAIKU_TRIES = 3


def load_env(path: Path) -> dict[str, str]:
    env = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        env[k.strip()] = v.strip()
    return env


def expand(env: dict[str, str]) -> dict[str, str]:
    """値の中の ${名前} を、設定と環境変数の値に替える。"""
    look = {**os.environ, **env}
    return {k: re.sub(r"\$\{([A-Za-z0-9_]+)\}", lambda m: look.get(m.group(1), ""), v) for k, v in env.items()}


def log(msg: str) -> None:
    print(f"[{datetime.now(JST):%H:%M:%S}] {msg}", flush=True)


# ---------- 一句 ----------

HAIKU_PROMPT = """あなたは、毎朝の日報のカードに載せる一句（五七五）を詠みます。
材料は、前の日（{day}）の作業の記録と、その日の日記と、Claude がその日の作業を振り返った文です。

詠み方:
- まず日記から、その日にしかない具体的な一瞬を 1 つ選ぶ（食べたもの、見たもの、聞いたこと、言ったこと、体の感じなど）。
  日記がなければ、振り返りの文や作業の記録から選ぶ
- 日記は書き留めた日ごとに分かれているので、前の日の夜の話が {day} の日記に入っていることがある。
  {day} 以外の日の出来事だと書いてある項目（「on 前の日の日付」など）は選ばない
- 下の「前の日の句」が詠んだ場面と同じ場面は選ばない。旅行のように同じ出来事が何日か続くときは、
  その出来事の中の、{day} にあった別の場面を選んでよい
- その一瞬を、そのまま句の中心にする。気分や季節の情景でぼかさず、選んだものの名前や動きを言葉に残す
- 季語は 1 つ入れる。選んだ一瞬に合うものにし、季語のための情景を足さない
{rules}
- 句は漢字かな交じりで、上五・中七・下五を全角の空白で区切る。読みは、ひらがなだけで、句ごとに半角の空白で区切る（5 音・7 音・5 音。字余りにしない）
- moment: 選んだ一瞬を、日本語で短く書く（確かめるための欄で、カードには出さない）
- motif: 句から、カードの右下に小さく描く「もの」を 1〜2 個選び、日本語で短く書く。人の顔や文字は選ばない
- mood: 背景の抽象画の色と気分を、日本語で短く書く

答えは、次の形の JSON だけを書く（ほかの文は書かない）:
{{"moment": "...", "text": "...", "reading": "...", "motif": "...", "mood": "..."}}
{retry}
--- 作業の記録（1 行 1 件） ---
{work}

--- 日記（抜粋） ---
{diary}

--- その日の振り返り（Claude が書いたもの。抜粋） ---
{dream}

--- 前の日の句（同じ場面を選ばないため） ---
{previous}
"""


def previous_haiku(data: Path, day: date) -> str:
    """前の日の haiku.json から、句と選んだ一瞬を 1 行で返す。なければ「（なし）」。"""
    f = data / "daily-report" / (day - timedelta(days=1)).isoformat() / "haiku.json"
    try:
        h = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return "（なし）"
    if not h.get("text"):
        return "（なし）"
    return f"{h['text']}（選んだ一瞬: {h.get('moment') or '不明'}）"


DEFAULT_RULES = "- 人の名前、団体や取引先の名前、仕事の具体的な中身は入れない（誰が読んでも困らない言葉にする）"


def rules(env: dict[str, str]) -> str:
    f = Path(env["HAIKU_RULES_FILE"]).expanduser() if env.get("HAIKU_RULES_FILE") else None
    text = f.read_text(encoding="utf-8").strip() if f and f.is_file() else ""
    return text or DEFAULT_RULES


def areas(env: dict[str, str]) -> summaries.Areas:
    return summaries.Areas.load(Path(env["AREAS_FILE"]).expanduser() if env.get("AREAS_FILE") else None)


def work_lines(log_path: Path, area_conf: summaries.Areas) -> str:
    if not log_path.is_file():
        return "（記録なし）"
    # 隠す分野と分野のわからない行は、モデルに渡さない（したことの要約と同じ決まり）
    rows = [r for _, r in summaries.shown_rows(worklog.load(log_path), area_conf)]
    return "\n".join(f"- [{r.cells.get('区分') or '-'}] {r.content}" for r in rows) or "（記録なし）"


def ask_claude(env: dict[str, str], prompt: str, model: str = "haiku") -> str:
    cmd = [env.get("CLAUDE_BIN", "claude"), "-p", "--model", model, "--output-format", "text"]
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=300,
                       env={**os.environ, **{k: v for k, v in env.items() if k == "CLAUDE_CODE_OAUTH_TOKEN"}})
    if r.returncode != 0:
        raise RuntimeError(f"claude が失敗した（{r.returncode}）: {r.stderr.strip()[:300]}")
    return r.stdout


def parse_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("JSON がない")
    return json.loads(m.group(0))


def norm_text(text: str) -> str:
    """句の区切りを全角の空白にそろえる（カードの縦書きで、句の間を空けるため）。"""
    return "\u3000".join(x for x in re.split(r"[\s/／]+", text.strip()) if x)


def make_haiku(env: dict[str, str], day: date, data: Path) -> dict:
    diary = ""
    if env.get("DIARY_DIR"):
        f = Path(env["DIARY_DIR"]).expanduser() / f"{day}.md"
        if f.is_file():
            diary = f.read_text(encoding="utf-8")[:DIARY_CHARS]
    dream_file = data / "dreams" / f"{day}.md"
    dream = dream_file.read_text(encoding="utf-8")[:DREAM_CHARS] if dream_file.is_file() else ""
    retry = ""
    for i in range(HAIKU_TRIES):
        prompt = HAIKU_PROMPT.format(day=day, work=work_lines(data / "logs" / f"{day}.md", areas(env)), rules=rules(env),
                                     diary=diary or "（なし）", dream=dream or "（なし）", retry=retry,
                                     previous=previous_haiku(data, day))
        try:
            h = parse_json(ask_claude(env, prompt, model=env.get("HAIKU_MODEL", "sonnet")))
            ok, counts = haiku_check.check(h.get("reading", ""))
        except (ValueError, json.JSONDecodeError) as e:
            retry = f"\n前の答えは JSON として読めなかった（{e}）。JSON だけを書く。\n"
            continue
        if ok and all(h.get(k) for k in ("text", "motif", "mood")):
            h["text"] = norm_text(h["text"])
            log(f"一句: {h['text']}（{i + 1} 回目。一瞬: {h.get('moment', '')}）")
            return {k: h[k] for k in ("text", "reading", "motif", "mood") if k in h} | {"moment": h.get("moment", "")}
        retry = (f"\n前の句「{h.get('text')}」は、読みが {'-'.join(map(str, counts))} 音で五七五でなかった"
                 "（または欄が足りない）。詠み直す。\n")
    raise RuntimeError(f"{HAIKU_TRIES} 回詠んでも五七五にならなかった")


# ---------- 画像 ----------

BG_PROMPT = ("コマンドやファイルの操作はせず、画像を作るだけにして。日報のカードの背景にする画像を 1 枚作って。"
             "文字は入れない。人や物は描かない抽象画。{mood}。水彩のにじみで、全体に淡く明るい。縦横比は 1:1。")
DOODLE_PROMPT = ("コマンドやファイルの操作はせず、画像を作るだけにして。白い背景に、クレヨンで描いた可愛い落書きの"
                 "ステッカーを 1 つ作って。モチーフは「{motif}」。太くてざらついたクレヨンの線と、ムラのある 3〜4 色の塗り。"
                 "絵のまわりに、ステッカーのような太い白い縁取りと、ごく薄い影を付ける。写実的にせず、丸く簡略化する。"
                 "文字や人の顔は入れない。まわりは真っ白の余白。縦横比は 1:1。")


def agy_image(env: dict[str, str], prompt: str, wait_s: int = 300) -> Path:
    """agy に画像を作らせ、会話のフォルダにできた画像の場所を返す。
    agy は画像づくりを別のエージェントに任せ、完了を待たずに答えを終えることがあるので、会話のフォルダを待って拾う。"""
    cmd = [env.get("AGY_BIN", "agy"), "-p", prompt, "--output-format", "json", "--print-timeout", "10m"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    try:
        conv = json.loads(r.stdout)["conversation_id"]
    except (ValueError, KeyError) as e:
        raise RuntimeError(f"agy の答えが読めない（{r.returncode}）: {r.stderr.strip()[:300]}") from e
    folder = Path.home() / ".gemini" / "antigravity-cli" / "brain" / conv
    end = time.time() + wait_s
    while time.time() < end:
        imgs = sorted([*folder.glob("*.jpg"), *folder.glob("*.png"), *folder.glob("*.webp")],
                      key=lambda p: p.stat().st_mtime)
        if imgs:
            time.sleep(2)  # 書き終わるのを待つ
            return imgs[-1]
        time.sleep(5)
    raise RuntimeError(f"agy が画像を作らなかった: {r.stderr.strip()[:300]}")


def save_background(src: Path, dst: Path) -> None:
    from PIL import Image
    Image.open(src).convert("RGB").resize((800, 800)).save(dst, quality=72)


def save_sticker(src: Path, dst: Path) -> None:
    """白地のステッカーの絵から、外側の白だけを透明にして切り抜く（白い縁取りは残す）。"""
    from PIL import Image, ImageDraw
    im = Image.open(src).convert("RGB")
    key = (255, 0, 255)
    filled = im.copy()
    for xy in [(0, 0), (im.width - 1, 0), (0, im.height - 1), (im.width - 1, im.height - 1)]:
        ImageDraw.floodfill(filled, xy, key, thresh=40)
    rgba = im.convert("RGBA")
    px, fp = rgba.load(), filled.load()
    for y in range(im.height):
        for x in range(im.width):
            if fp[x, y] == key:
                px[x, y] = (255, 255, 255, 0)
    box = rgba.getbbox()
    if not box:
        raise RuntimeError("挿絵が真っ白だった")
    out = rgba.crop(box)
    out.thumbnail((400, 400))
    out.save(dst)


def pick_stock(root: Path, day: date, fname: str) -> Path | None:
    """前の日までに作った画像（root/<日付>/fname）から 1 つ選ぶ。同じ日なら、何度やっても同じものを選ぶ。"""
    past = sorted(f for f in root.glob(f"*/{fname}")
                  if re.fullmatch(r"\d{4}-\d{2}-\d{2}", f.parent.name) and f.parent.name < day.isoformat())
    return past[day.toordinal() % len(past)] if past else None


# ---------- 外の行 ----------

def fetch_extras(env: dict[str, str], day: date) -> dict[str, dict]:
    out = {}
    names = sorted({m.group(1) for k in env if (m := re.match(r"EXTRA_([A-Z0-9]+)_URL$", k))})
    for name in names:
        url = env[f"EXTRA_{name}_URL"].replace("{day}", day.isoformat())
        # Python の既定の User-Agent は、Cloudflare などに機械と見なされて断られることがある
        headers = {"User-Agent": "daily-report/0.1"}
        for pair in filter(None, env.get(f"EXTRA_{name}_HEADERS", "").split(",")):
            h, _, var = pair.partition("=")
            headers[h.strip()] = env.get(var.strip(), "")
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=30) as res:
                if "json" not in res.headers.get("Content-Type", ""):
                    raise ValueError("JSON でない答え")
                lines = [str(x) for x in json.load(res).get("lines", []) if str(x).strip()]
        except Exception as e:  # noqa: BLE001  取れない日は、その行を出さない
            log(f"外の行 {name} を取れなかったので飛ばす: {e}")
            continue
        if lines:
            out[name.lower()] = {"label": env.get(f"EXTRA_{name}_LABEL", name), "lines": lines}
    return out


# ---------- したこと・カード ----------

SUMMARY_TRIES = 2


def make_summaries(env: dict[str, str], day: date, log_path: Path) -> list[dict]:
    """分野ごとの要約を Sonnet に書かせる。書けなかった分野は件数にする。"""
    if not log_path.is_file():
        return []
    p = summaries.plan(worklog.load(log_path), areas(env))
    written: dict[str, str] = {}
    want = {p.areas.label(a) for a in p.shown}
    retry = ""
    for _ in range(SUMMARY_TRIES if want else 0):
        try:
            got = parse_json(ask_claude(env, summaries.prompt(day.isoformat(), p, retry), model="sonnet"))
        except (ValueError, json.JSONDecodeError, RuntimeError) as e:
            retry = f"\n前の答えは JSON として読めなかった（{e}）。JSON だけを書く。\n"
            continue
        written = {k: str(v).strip() for k, v in got.items() if k in want and str(v).strip()}
        long = sorted(k for k, v in written.items() if len(v) > summaries.MAX_CHARS)
        if set(written) == want and not long:
            break
        retry = "".join([
            f"\n前の答えには、{'・'.join(sorted(want - set(written)))} のキーがなかった。全部の分野を書く。"
            if want - set(written) else "",
            f"\n前の答えの {'・'.join(long)} は長すぎた（{summaries.MAX_CHARS} 文字を超えた）。"
            f"大きな作業 2〜3 個に絞って短く書く。" if long else "",
        ]) + "\n"
    if want - set(written):
        log(f"要約を書けなかった分野は件数にする: {'・'.join(sorted(want - set(written)))}")
    return [{"label": s.label, "text": s.text} for s in summaries.build(p, written)]


NBSP = "\u00a0"  # 数と「件」の間で折り返さないよう、詰めない空白でつなぐ


def tally(env: dict[str, str], day: date, count_slack=slack.count, count_notion=notion.count_meetings
          ) -> tuple[str, list[str]]:
    """会議と発言の数を「会議 2 件・発言 34 件」の形にする。（文, 数えられなかったもの）を返す。0 件のものは書かない。"""
    parts, problems = [], []
    if env.get("NOTION_TOKEN") and env.get("NOTION_MEETINGS"):
        try:
            n = count_notion(env["NOTION_TOKEN"], notion.parse_sources(env["NOTION_MEETINGS"]), day,
                             env.get("NOTION_USER_ID", ""))
            if n:
                parts.append(f"会議{NBSP}{n}{NBSP}件")
        except Exception as e:  # noqa: BLE001
            problems.append(f"会議の数: {e}")
    if env.get("SLACK_TOKEN_FILE"):
        try:
            n = count_slack(env["SLACK_TOKEN_FILE"], day)
            if n:
                parts.append(f"発言{NBSP}{n}{NBSP}件")
        except Exception as e:  # noqa: BLE001
            problems.append(f"発言の数: {e}")
    return "・".join(parts), problems


def attach_tally(sums: list[dict], label: str, text: str) -> list[dict]:
    """その行の文の末尾に（数）を付ける。その行がなければ、数だけの行を足す。"""
    if not text:
        return sums
    for s in sums:
        if s["label"] == label:
            return [dict(x, text=f"{x['text']}（{text}）") if x is s else x for x in sums]
    return [*sums, {"label": label, "text": text}]


def day_stats(log_path: Path) -> stats.Stats:
    """カードの数字。その日のログがない日（作業をしなかった日）は、すべて 0 にする。"""
    if not log_path.is_file():
        return stats.Stats(active_minutes=0, tasks=0, cost_usd=0.0, repos=0, commits=0, kinds=[])
    return stats.compute(worklog.load(log_path))


def make_card(day: date, log_path: Path, out: Path) -> Path:
    from .card import Card, Summary, render_html
    from .render import to_png

    def opt(name: str) -> Path | None:
        return out / name if (out / name).is_file() else None

    sums = []
    if (out / "summaries.json").is_file():
        sums = [Summary(x["label"], x["text"]) for x in json.loads((out / "summaries.json").read_text(encoding="utf-8"))]
    text = ""
    if (out / "haiku.json").is_file():
        h = json.loads((out / "haiku.json").read_text(encoding="utf-8"))
        if haiku_check.check(h.get("reading", ""))[0]:
            text = h["text"]
    card = Card(day=day, stats=day_stats(log_path), summaries=sums,
                extras=extras_mod.load_dir(out / "extras"), haiku=text,
                background=opt("background.jpg"), doodle=opt("doodle.png"))
    html = out / ".card.html"  # 画像は HTML に埋め込む。この HTML は消して、コミットしない
    html.write_text(render_html(card), encoding="utf-8")
    try:
        to_png(html, out / "card.png")
    finally:
        html.unlink(missing_ok=True)
    return out / "card.png"


# ---------- 全体 ----------

def git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)


def run(env: dict[str, str], day: date, push: bool) -> int:
    data = Path(env["DATA_REPO"]).expanduser()
    for repo in filter(None, [data, Path(env["DIARY_REPO"]).expanduser() if env.get("DIARY_REPO") else None]):
        r = git(repo, "pull", "-q", "--rebase", "--autostash")
        if r.returncode != 0:
            log(f"{repo.name} を pull できなかった（古いまま続ける）: {r.stderr.strip()[:200]}")
    out = data / "daily-report" / day.isoformat()
    (out / "extras").mkdir(parents=True, exist_ok=True)
    problems = []

    try:
        h = make_haiku(env, day, data)
        (out / "haiku.json").write_text(json.dumps(h, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        h = None
        problems.append(f"一句: {e}")

    if h:
        jobs = {"background": (BG_PROMPT.format(mood=h["mood"]), save_background, out / "background.jpg"),
                "doodle": (DOODLE_PROMPT.format(motif=h["motif"]), save_sticker, out / "doodle.png")}
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
            futs = {ex.submit(agy_image, env, prompt): (name, save, dst) for name, (prompt, save, dst) in jobs.items()}
            for fut in concurrent.futures.as_completed(futs):
                name, save, dst = futs[fut]
                try:
                    save(fut.result(), dst)
                    log(f"{name}: {dst.name}")
                except Exception as e:  # noqa: BLE001
                    problems.append(f"{name}: {e}")

    # 作れなかった画像は、前の日までに作った画像から選んで使う（予備）
    for fname in ("background.jpg", "doodle.png"):
        if not (out / fname).is_file():
            src = pick_stock(data / "daily-report", day, fname)
            if src:
                shutil.copyfile(src, out / fname)
                log(f"{fname}: 作れなかったので、{src.parent.name} の分を使う")

    for name, ex_data in fetch_extras(env, day).items():
        (out / "extras" / f"{name}.json").write_text(json.dumps(ex_data, ensure_ascii=False, indent=2) + "\n",
                                                    encoding="utf-8")
        log(f"外の行 {name}: {len(ex_data['lines'])} 行")

    log_path = data / "logs" / f"{day}.md"
    try:
        sums = make_summaries(env, day, log_path)
        if env.get("TALLY_LABEL"):
            text, bad = tally(env, day)
            problems += bad
            sums = attach_tally(sums, env["TALLY_LABEL"], text)
            log(f"会議と発言: {text or 'なし'}")
        (out / "summaries.json").write_text(json.dumps(sums, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        log(f"したこと: {len(sums)} 行")
    except Exception as e:  # noqa: BLE001
        problems.append(f"したこと: {e}")

    if not log_path.is_file():
        log("その日のログがないので、数字を 0 にしてカードを作る")
    try:
        log(f"カード: {make_card(day, log_path, out).name}")
    except Exception as e:  # noqa: BLE001
        problems.append(f"カード: {e}")

    for p in problems:
        log(f"作れなかった: {p}")
    rel = out.relative_to(data)
    if push and any(out.rglob("*.*")):
        git(data, "add", "--", str(rel))
        if git(data, "diff", "--cached", "--quiet").returncode != 0:
            git(data, "commit", "-q", "-m", f"日報の材料: {day}", "--", str(rel))
            for _ in range(3):
                if git(data, "push", "-q").returncode == 0:
                    log("push した")
                    break
                git(data, "pull", "-q", "--rebase")
            else:
                log("push できなかった")
                return 1
    return 2 if problems else 0


def main() -> None:
    p = argparse.ArgumentParser(prog="daily_report.nightly")
    p.add_argument("--env", required=True, help="設定ファイル（git に入れない）")
    p.add_argument("--day", help="作る日（既定はきのう、JST）")
    p.add_argument("--no-push", action="store_true", help="材料を書くだけで、コミット・push しない")
    a = p.parse_args()
    env = load_env(Path(a.env).expanduser())
    for extra in env.get("INCLUDE", "").split(","):
        if extra.strip():
            env.update(load_env(Path(extra.strip()).expanduser()))
    env = expand(env)
    day = date.fromisoformat(a.day) if a.day else datetime.now(JST).date() - timedelta(days=1)
    sys.exit(run(env, day, push=not a.no_push))


if __name__ == "__main__":
    main()
