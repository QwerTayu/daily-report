"""夜のうちに、日報の材料（一句・背景・挿絵・外の行）を作って、材料のリポジトリに push する。

常に動いているサーバーで、毎朝（例: 4:30）前の日の分を作る。朝の投稿は、ここで置いた材料を読む。

    python -m daily_report.nightly --env ~/.config/daily-report/nightly.env [--day 2030-01-15] [--no-push]

設定（env ファイル。git に入れない）:
    DATA_REPO      材料のリポジトリ（工数のログ logs/ がある。ここに daily-report/<日付>/ を書いて push する）
    DIARY_DIR      その日の気分を拾う日記のフォルダ（<日付>.md）。なくてもよい
    DIARY_REPO     日記のリポジトリ（毎回 pull する）。なくてもよい
    INCLUDE        ほかの env ファイルも読む（, で区切る。秘密の値を分けて置くため）
    CLAUDE_BIN     claude コマンド（既定 claude）。トークンは CLAUDE_CODE_OAUTH_TOKEN
    AGY_BIN        agy コマンド（既定 agy）。画像を作る
    EXTRA_<名前>_LABEL / EXTRA_<名前>_URL / EXTRA_<名前>_HEADERS
                   外から行を取る口。URL の {day} は日付に替える。HEADERS は「ヘッダー名=環境変数名」を , で区切る。
                   答えは {"lines": [...]} の JSON。lines だけを保存し、ほかの欄は保存しない

置くもの（DATA_REPO/daily-report/<日付>/）:
    haiku.json        {"text", "reading", "motif", "mood"}
    background.jpg    淡い抽象画（作れなかった日はない）
    doodle.png        クレヨンのステッカー風の挿絵。まわりは透明（作れなかった日はない）
    extras/<名前>.json {"label", "lines"}

外に出すものの決まり:
- 日記の中身は、一句を作るモデル（Claude）にだけ渡す。画像を作るモデルには、一句と、描くもの・色の言葉だけを渡す
- 画像には文字を入れない。日記から人の名前や出来事をそのまま描かない
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import haiku as haiku_check
from . import worklog

JST = timezone(timedelta(hours=9))
DIARY_CHARS = 20000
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
材料は、前の日（{day}）の作業の記録と、その日の日記です。

決まり:
- 季語を 1 つ入れ、その日の作業の様子や気分がにじむ句にする。作業の中身をそのまま説明しない
- 人の名前、団体や取引先の名前、仕事の具体的な中身は入れない（誰が読んでも困らない言葉にする）
- 句は漢字かな交じり。読みは、ひらがなだけで、句ごとに半角の空白で区切る（5 音・7 音・5 音。字余りにしない）
- motif: 句から、カードの右下に小さく描く「もの」を 1〜2 個選び、日本語で短く書く（例: 「ほどけかけた毛糸の玉と三日月」）。人の顔や文字は選ばない
- mood: 背景の抽象画の色と気分を、日本語で短く書く（例: 「冬の朝のうすい水色と、ほのかな橙」）

答えは、次の形の JSON だけを書く（ほかの文は書かない）:
{{"text": "霜の夜　止まる送信　ほどく指", "reading": "しものよる とまるそうしん ほどくゆび", "motif": "...", "mood": "..."}}
{retry}
--- 作業の記録（1 行 1 件） ---
{work}

--- 日記（抜粋） ---
{diary}
"""


def work_lines(log_path: Path) -> str:
    if not log_path.is_file():
        return "（記録なし）"
    rows = [r for r in worklog.load(log_path).rows if not r.is_missing and not r.is_subagent]
    return "\n".join(f"- [{r.cells.get('区分') or '-'}] {r.content}" for r in rows) or "（記録なし）"


def ask_claude(env: dict[str, str], prompt: str) -> str:
    cmd = [env.get("CLAUDE_BIN", "claude"), "-p", "--model", "haiku", "--output-format", "text"]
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


def make_haiku(env: dict[str, str], day: date, data: Path) -> dict:
    diary = ""
    if env.get("DIARY_DIR"):
        f = Path(env["DIARY_DIR"]).expanduser() / f"{day}.md"
        if f.is_file():
            diary = f.read_text(encoding="utf-8")[:DIARY_CHARS]
    retry = ""
    for i in range(HAIKU_TRIES):
        prompt = HAIKU_PROMPT.format(day=day, work=work_lines(data / "logs" / f"{day}.md"),
                                     diary=diary or "（なし）", retry=retry)
        try:
            h = parse_json(ask_claude(env, prompt))
            ok, counts = haiku_check.check(h.get("reading", ""))
        except (ValueError, json.JSONDecodeError) as e:
            retry = f"\n前の答えは JSON として読めなかった（{e}）。JSON だけを書く。\n"
            continue
        if ok and all(h.get(k) for k in ("text", "motif", "mood")):
            log(f"一句: {h['text']}（{i + 1} 回目）")
            return {k: h[k] for k in ("text", "reading", "motif", "mood")}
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

    for name, ex_data in fetch_extras(env, day).items():
        (out / "extras" / f"{name}.json").write_text(json.dumps(ex_data, ensure_ascii=False, indent=2) + "\n",
                                                    encoding="utf-8")
        log(f"外の行 {name}: {len(ex_data['lines'])} 行")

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
