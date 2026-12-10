# daily-report

前の日の作業を、毎朝 1 枚の「日報」カード（画像）にまとめて、Slack の自分のチャンネルに投稿する仕組みです。

カードに載るもの:

- 数字のタイル: 作業時間（重複を除いた時間）・こなした Agent タスク・金額の目安・作業した場所（リポジトリの数）・コミット数
- タスクの区分ごとの件数の帯
- したこと: 分野ごとの 1 行の要約と、ほかの仕組みから足した行
- 右の縦書きの欄に、その日の一句（五七五）
- 背景に、その日の画像を透明度 50% で敷く（ないときは敷かない）

## 流れ

```
工数のログ（logs/YYYY-MM-DD.md、別の private リポジトリ）
  │  作業時間・コミット数は、手元で工数を記録するときに数えて frontmatter に書いておく
  ▼
深夜: 常に動いているサーバーが、背景の画像を作り、外の行（extras/*.json）を集めて、材料として置く
  ▼
朝 7:00: クラウドの定期実行（Claude Code の scheduled tasks）
  1. python -m daily_report stats / materials   … 数字と、要約の材料を出す（モデルを使わない）
  2. 分野ごとの要約を書く                         … Sonnet
  3. 一句を書く                                   … Haiku（読みを python -m daily_report check-haiku で数え、五七五でなければ作り直す）
  4. python -m daily_report card --png           … カードを画像にする（Chromium）
  5. Slack に投稿する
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

## テスト

```sh
python3 -m unittest discover -s tests
```

## ライセンス

MIT
