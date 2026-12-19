# daily-report

前の日の作業を、毎朝 1 枚の「日報」カード（画像）にまとめて、Slack の自分のチャンネルに投稿する仕組みです。

カードに載るもの:

- 数字のタイル: Agent作業時間（重複を除いた時間）・こなした Agent タスク・金額の目安・作業した場所（リポジトリの数）・コミット数
- タスクの区分ごとの件数の帯
- 使ったモデルごとの時間の帯（opus・neon・astra など。工数のログのモデル列と「Claude」列から数える。並行して動いた分も重ねて足すので、合計は作業時間より長くなる）
- したこと: 分野ごとの 1 行の要約と、ほかの仕組みから足した行
- 右の縦書きの欄に、その日の一句（五七五）
- 背景に、その日の画像を透明度 50% で敷く（ないときは敷かない）

## 流れ

```
工数のログ（logs/YYYY-MM-DD.md、別の private リポジトリ）
  │  作業時間・コミット数は、手元で工数を記録するときに数えて frontmatter に書いておく
  ▼
深夜 4:30: 常に動いているサーバー（daily_report.nightly）
  1. 一句を詠む                                   … Haiku（読みを数え、五七五でなければ詠み直す）
  2. 一句から、背景と挿絵を作る                   … 画像生成のエージェント（agy）
  3. 外の行（extras/*.json）を集める
  4. 分野ごとの要約を書く                         … Sonnet（隠す分野は渡さず、案件の数だけにする）
  5. カードを画像にして（Chromium）、材料と一緒に push する
  ▼
朝 7:00: クラウドの定期実行（Claude Code の routines）
  - card.png を Slack に投稿する。ない日は、数字だけの文を投稿する
```

モデルは作業ごとに分けます。数えるだけの作業はスクリプトにし、判断が要る要約だけに大きいモデルを使います。

## 使い方

```sh
# カードの数字
python3 -m daily_report stats --log path/to/logs/2030-01-15.md

# 要約を書くモデルに渡す材料
python3 -m daily_report materials --log path/to/logs/2030-01-15.md

# 一句の読みが五七五か（外れていたら終了コード 3）
python3 -m daily_report check-haiku --reading "ふるいけや かわずとびこむ みずのおと"

# カードを HTML と PNG にする
uv run --with playwright python -m playwright install chromium   # 初めてのときだけ
uv run --with playwright python -m daily_report card \
  --log path/to/logs/2030-01-15.md \
  --summaries summaries.json --haiku haiku.json --extras path/to/extras \
  --background bg.jpg --html card.html --png card.png
```

- `summaries.json`: `[{"label": "個人", "text": "ログインの画面を作った"}]`
- `haiku.json`: `{"text": "古池や　蛙飛び込む　水の音", "reading": "ふるいけや かわずとびこむ みずのおと"}`

## ほかの仕組みから行を足す

その日の材料のフォルダの `extras/` に、行を返すものごとに JSON を 1 つ置くと、したことの欄にラベル付きで並びます。

```json
{"label": "読書", "lines": ["本を30ページ読んだ", "3日つづいた"]}
```

- 行は、置く側が短く整えておきます（1 つにつき 5 行まで。長い行は 60 字で切ります）。
- 読めないファイルや、行が空のものは飛ばします。その日は、その行を出さずに投稿します。

## 公開しないもの

このリポジトリには、コードと架空の例だけを置きます。次のものは置きません。

- 工数のログ・背景の画像・外から足した行（private のリポジトリに置く）
- Slack のチャンネル・トークン・外のサービスのホスト名などの設定と秘密の値（実行する環境の設定に置く）

## 夜のうちに材料を作る（daily_report.nightly）

常に動いているサーバーで、毎朝（例: 4:30）前の日の材料を作り、材料のリポジトリに push します。

1. 工数のログと日記から、一句を Haiku で詠む（読みを数え、五七五でなければ詠み直す）
2. 一句から、背景（淡い抽象画）と挿絵（クレヨンのステッカー風）を画像生成のエージェント（agy）で作る
3. 外の口（JSON の lines を返す URL）から行を取り、`extras/<名前>.json` にする
4. 分野ごとの「したこと」を Sonnet で 1 行にまとめ、`summaries.json` にする。設定した分野の行の末尾には、前の日の会議の数（Notion）と自分の発言の数（Slack）を「（会議 2 件・発言 34 件）」の形で付ける
5. カードを `card.png` にする
6. `daily-report/<日付>/` に置いて push する。背景と挿絵を作れなかった日は、前の日までの分から 1 つ選んで使う。ほかの作れなかったものは置かない（カードは、ないものを省いて作る）

```sh
uv run --with pillow --with playwright python -m daily_report.nightly --env ~/.config/daily-report/nightly.env
```

設定は env ファイルに書きます（git に入れない）。項目は `daily_report/nightly.py` の先頭にあります。

- 日記の中身は、一句を詠むモデルにだけ渡します。画像を作るモデルには、一句から選んだ「描くもの」と「色の言葉」だけを渡します。
- 画像には文字を入れません。
- 会議と発言は数だけを数え、中身は読みません。Slack はユーザートークンをファイルで渡し、`assistant.search.context` で数えます（`search:read` は要りません。呼べる回数が少なく、混んでいると数十分待つことがあります）、Notion は連携のトークンで、会議の記録のデータベースを連携に共有しておきます（`daily_report/slack.py`・`notion.py`）。
- 分野は、ログの frontmatter の `repo_areas` と、分野の設定ファイル（`AREAS_FILE`。git に入れない）で決めます。隠す分野と、分野のわからない行は、要約や一句のモデルにも渡さず、数だけを載せます。隠す分野は案件の数、分野のわからない行は依頼の件数です（`daily_report/summaries.py`）。
- 一句で書いてよいこと・書かないことは、決まりのファイル（`HAIKU_RULES_FILE`。git に入れない）に書きます。なければ、名前も仕事の中身も入れない控えめな決まりになります。

## テスト

```sh
uv run --with pillow python -m unittest discover -s tests -t .
```

## ライセンス

MIT
