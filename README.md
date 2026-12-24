# 100均ポチ（100kin.netaful.jp）

ダイソー公式サイト（株式会社大創産業の企業サイト）の「話題の新商品」https://www.daiso-sangyo.co.jp/item に掲載された商品を、
**掲載日・税込価格・JANコード**で記録する静的サイト。GitHub Pages で配信し、読者の表示時にダイソーへは問い合わせない。

- 出どころ: WordPress REST `https://www.daiso-sangyo.co.jp/wp-json/wp/v2/item`（公開。robots.txt は全許可）
- 記録するのは事実だけ（タイトル・掲載日・価格・JAN・商品名・公式リンク）。公式の説明文と画像は保存も表示もしない。
- 日付は「掲載日」（公式の投稿日時。発売日ではない）。価格は税込を主表示。

## 構成

| パス | 役割 |
|---|---|
| `scripts/crawl.py` | 日次の巡回と `data/items/<投稿ID>.json` の更新。歯止めつき |
| `scripts/daiso_parse.py` | 本文から JAN・商品名・税抜/税込価格を取り出すパーサー |
| `scripts/generate_site.py` | `data/` から `docs/` 一式を生成 |
| `scripts/category.py` | アイコン用のカテゴリー推定（独自の目安。データには保存しない） |
| `scripts/make_icons.py` | カテゴリーアイコン（ドット絵SVG）を `static/icons/cat/` に作る |
| `scripts/backfill.py` | 過去分の一括取得（初期データ用。生JSONはリポジトリの外へ） |
| `scripts/notify.py` | 更新が失敗したときの通知（ntfy。`NTFY_TOPIC` 未設定なら送らない） |
| `scripts/fetch.py` / `fileio.py` | HTTP取得（正直なUA・ブロック時は停止）／一時ファイル経由の書き込み |
| `config.json` | サイト名・URL・GA4/AdSense（空なら出さない）・価格帯・巡回設定・関連サイト |
| `.github/workflows/update.yml` | 取得→テスト→生成→コミット＆push（Cloud Scheduler から workflow_dispatch） |
| `.github/workflows/test.yml` | PR・main push で単体テストと生成確認 |

### ページ

| URL | 中身 |
|---|---|
| `/` | 新着（掲載日順、最新60件）と検索ボックス |
| `/archive/`・`/archive/YYYY-MM/` | 掲載月別の一覧（過去分を辿れるように） |
| `/items/<投稿ID>/` | 1投稿＝1ページ。掲載日・価格・商品とJANの表・公式リンク・記録の更新履歴 |
| `/jan/`・`/jan/YYYY/` | JANコード一覧（商品名・JAN・税込価格・掲載日）。トップは最新200件、年ごとに全件 |
| `/price/`・`/price/<帯>/` | 価格帯別（110円以下／111～220円／221～330円／331～549円／550円以上）。1投稿に複数価格があれば各帯に出る。幅表記・誤記は振り分けない |
| `/search/` | `search-index.json` をブラウザで絞り込む検索（商品名・タイトル・JAN、スペース区切りでAND） |
| `/about/` | 出典・非公式である旨・掲載している情報 |
| `/feed.json` | ポチフル連携（feed 仕様 v1、`source: hyakkin`、掲載日が3日以内・最大20件、icon にカテゴリーアイコン） |
| `/sitemap.xml`・`/robots.txt` | 姉妹サイトと同じ形（AI学習ボットは Disallow） |

### データ（`data/items/<投稿ID>.json`）

`id`・`title`・`date`（掲載日時）・`modified`・`link`・`has_detail`・`products`（`jan`・`name`・`group`・`price`）・
`prices`（投稿内の価格表記）・`jan_check_ng`（チェックデジット不一致のJAN。表記どおり残す）・`first_seen`・
`facts_changed_on`・`history`（事実が変わった日と種類）。本文（説明文）は入れない。

## 日次の巡回と歯止め

通常は REST を掲載日の新しい順に `per_page=20` で **1リクエスト**。新規と、最近の投稿の修正（`modified`）を検知する。

- 日曜（`modified_check_weekday: 6`）だけ、修正日時順にも20件取り、古い投稿の修正を拾う（+1リクエスト）。
  掲載日順だけでは古い投稿の修正を、修正日時順だけでは「予約投稿（修正日時が掲載日時より前）」の新規を取り逃しうるため。
- 1ページ目の20件がすべて未知なら、既知が出るまで次のページを最大4ページ取る（取り逃しの穴埋め）。
- 間隔 7秒、1回の実行の上限 7リクエスト。401・403・429・チャレンジ画面は即停止（回避しない）。

| 歯止め | しきい値（`config.json` の `crawl`） | 当たったら |
|---|---|---|
| 取得0件・リストでない・必須項目欠け | — | データを変えずに失敗 |
| 件数が少なすぎる | `min_items` 10件未満（総数が10以上なのに） | 同上 |
| 公式の総数が急減 | 記録済み件数の `total_drop_ratio` 0.9 未満 | 同上 |
| 価格もJANも取れない投稿の割合 | `parse_fail_min_posts` 10件以上のとき `max_parse_fail_ratio` 0.5 超 | 同上 |
| 修正で事実が全部消えた投稿 | — | 前の事実を残して警告（翌日も再判定） |

初期取り込み（2,340件）での「価格もJANも取れない投稿」は60件（2.6%）。ほぼ全てが価格の記載自体が無い特集投稿。

## パーサーの対応範囲（`scripts/daiso_parse.py`）

- 現行の書式: 「＜商品詳細＞」〜「———-」の欄。`〇見出し` → `JAN 名前` → `各種300円（税込330円）`。価格行は直前の価格行より後の未決JANすべてに掛かる。
- JAN行の末尾に価格（`〇4946763094848 味源 … 17g 100円（税込108円）`）、重さだけの前置き（`20g 100円（税込108円）`）。
- 古い書式（2022〜2023年）: `〇商品名 100円(税込110円)` の次の行に JAN／`〈JANコード:…〉`／`(JAN:…)`。「〇」の無い `三角屋水産 鰹だし塩 17g 100円(税込108円)` も同じ扱い。
- 「＜商品詳細＞」が無い投稿: 価格だけの行（`※各種100円(税込110円)`、`※` で1行につながった形も）を拾う。JANがあれば最初のJANから読む。
- 価格の揺れ: 全角/半角カッコ・閉じカッコ欠落・`税込 220円` の空白・カンマ・幅表記（`100～500円(税込110～550円)`・`100円～(税込110円～)`・`100～(税込110～)`）・個数つき（`2個100円（税込108円）`）・行の途中の改行（`100円(` + `税込110円)`）。
- 「No.1 100円」の数字を幅表記と読まない。JANの途中の数字を価格と読まない。1行に複数JANは同じ名前で1件ずつ。
- 税抜と税込が10%・8%で説明できない表記は `tax_mismatch`（公式の誤記。例 `300円(税込33円)`）。表示は表記どおり、価格帯からは除外。
- 取りこぼし（初期データ時点）: 価格が付かないJANは114件（24投稿）。うち22投稿は本文に価格の記載自体が無い。残りは価格行がJANより前にある書式など。

## 手元での確認

```sh
python3 -m unittest discover -s tests          # テスト（ネットワークなし）
python3 scripts/generate_site.py               # docs/ を生成
python3 -m http.server 8000 -d docs            # http://localhost:8000/ で表示
python3 scripts/crawl.py --offline resp.json   # 保存した REST 応答で取り込みを試す（ネットワークなし）
```

## 運用で後から入れる値

- `config.json` の `ga_measurement_id`・`adsense_client_id`・`adsense_ad_slot`（空の間はタグも開示文も出ない。GA4だけ入れると「Googleアナリティクス（Cookie）を利用しています。」、両方で広告あり版の統一文）。
- ロゴ・favicon・OGP は `docs/assets/` に `logo.png`・`favicon.png`・`apple-touch-icon.png`・`ogp.jpg` を置く（2026-12-24 作成。アイコンは #EC5F8F、サイトの文字と線は読みやすさのため濃いめの #C2306A）。
- 失敗通知は GitHub Secrets の `NTFY_TOPIC`（コードに書かない・未設定なら通知なし）。リポジトリ変数 `NTFY_PAUSED` を `true` にすると止まる。
