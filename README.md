# SA・PAポチ（sapa.netaful.jp）

NEXCO東日本・中日本・西日本の高速道路のサービスエリア（SA）・パーキングエリア（PA）について、
**駐車台数・トイレの数・設備の有無・EV急速充電の口数・ガソリンスタンド・店舗の営業時間**を、路線別・都道府県別にまとめる静的サイト。
GitHub Pages で配信し、読者の表示時に各社のサイトへは問い合わせない。NEXCO各社とは関係のない非公式サイト。

- 出どころ: 各社の公式サイトだけ（東日本＝ドラぷら、中日本＝SAPA INFO、西日本＝西日本高速道路サービス・ホールディングス）。会社ごとに1本のパーサー（`scripts/companies/<会社>.py`）。
- 記録するのは事実だけ。公式の説明文・写真・メニューは保存も表示もしない。数字は公式の値のまま（上下を足さない）。
- 個別ページは1施設＝1ページ（上り・下りを1ページに2列で）。出典は上り・下りそれぞれの公式ページへリンクし、確認日を出す。

## 構成

| パス | 役割 |
|---|---|
| `scripts/crawl.py` | 巡回エンジン。会社ごとに一覧→差分→個別ページ。歯止め・取得の決まり（間隔・robots.txt・ブロック時停止・禁止ホスト）・重複起動対策・URLの割り当て |
| `scripts/companies/east.py` | NEXCO東日本（ドラぷら）。全国一括検索の一覧＋各SA・PAの「施設・サービス」ページ（404のときはSA・PAのトップページ） |
| `scripts/companies/central.py` | NEXCO中日本（SAPA INFO）。路線検索ページの路線図（`<area>`）＋名称検索（路線図に ID の無い施設）＋「施設・サービス案内」ページ |
| `scripts/companies/west.py` | NEXCO西日本（w-holdings.co.jp）。地図検索用 JSON＋各SA・PAの「サービス・営業時間」ページ |
| `scripts/common.py` | テキスト化・営業時間の行の取り出し・住所・名前・かな→ローマ字 |
| `scripts/roads.py` | 路線名 → slug・並び順の表 |
| `scripts/generate_site.py` | `data/` から `docs/` 一式を生成 |
| `scripts/notify.py` | ntfy 通知（新しいページ・消えたページ・止まった会社の要約／全体失敗） |
| `scripts/fetch.py` / `fileio.py` | HTTP取得（正直なUA・ブロック時は停止。curl 版あり）／一時ファイル経由の書き込み |
| `config.json` | サイト名・URL・GA4/AdSense（空なら出さない）・巡回設定・関連サイト・about 文 |
| `.github/workflows/update.yml` | 取得→テスト→生成→コミット＆push→通知（Cloud Scheduler から workflow_dispatch。`mode` は list / detail） |
| `.github/workflows/test.yml` | PR・main push で単体テストと生成確認 |

### ページ

| URL | 中身 |
|---|---|
| `/` | 検索ボックス、会社ごとの路線一覧（施設数つき）、都道府県一覧 |
| `/<路線>/` | 路線のSA・PA一覧（おおむね起点側から。上り・下りの駐車台数、主な設備） |
| `/<路線>/<施設>/` | 1施設＝1ページ。上り・下りそれぞれの方面・駐車台数・住所・トイレ・GS・EV・一般道から・店舗の時間・設備・出典と確認日 |
| `/pref/`・`/pref/<都道府県>/` | 都道府県別（住所の都道府県。上下で県が違う施設は両方に出る） |
| `/search/` | `search-index.json` をブラウザで絞り込む検索（名前・路線・都道府県のキーワード、都道府県・設備の絞り込み） |
| `/about/` | 出典・掲載している情報・非公式である旨 |
| `/feed.json` | ポチフル連携（feed 仕様 v1、`source: sapa`。新しく載った施設を7日以内・最大20件。初期取り込み分は出さない。画像なし） |
| `/sitemap.xml`・`/robots.txt` | 姉妹サイトと同じ形（AI学習ボットは Disallow） |

### データ

- `data/sapa/<会社>.json` … `{"company", "updated", "pages": {page_id: ページ}}`。ページ＝上り・下り別の1件。
  - 一覧から: `facility_key`（上下をまとめるキー。e…/c…/w…）・`road`・`road_number`・`name`・`official_name`・`dir`・`dir_label`・`direction_to`・`detail_url`・`source_url`・`list`（一覧で読めた台数・設備フラグ）・`list_sig`・`list_order`
  - 個別ページから: `detail`（`address`・`pref`・`reading`・`parking`（large/small/shared/motorcycle/trailer/disabled_large/disabled_small）・`small_includes_shared`・`toilets`（men_stall/men_urinal/women/accessible）・`gs`（brand/hours）・`ev_ports`・`ev_hours`・`shops`（cat/name/hours[/count]）・`flags`）
  - 管理: `first_seen`・`list_seen`・`checked`（個別ページを読んだ日）・`missing_since`（一覧から消えた日）・`detail_source`（代わりのページを読んだとき）・`initial`（初期取り込み）
- `data/slugs.json` … `facility_key → "路線slug/施設slug"`。一度付けたら変えない。
- `data/status.json` … 会社ごとの件数・連続失敗回数、モードごとの前回成功時刻（重複起動の判定）。
- `data/run_summary.json` … 通知用。git に入れない。

## 巡回と歯止め

| モード | 想定 | 中身 | リクエスト数の目安 |
|---|---|---|---|
| `list` | 週1（月曜朝） | 各社の一覧を取り、新しいページ・一覧の数字が変わったページ・未取得のページだけ個別を読む（会社ごとに最大 `list_detail_cap`=40） | 各社 2〜50（中日本は名称検索の7前後を含む） |
| `detail` | 月1（2日の未明） | 一覧＋個別ページを読んでから `refresh_days`（25日）以上たったページを全部（最大 `detail_cap`=400） | 東日本約335・中日本約225・西日本約312 |

- 同じホストへの間隔は8秒以上（下限はコード）。3社は別ホストなので並行して進め、detail でも全体で約45分。
- 401・403・429・チャレンジ画面はその会社を即停止（回避しない）。それまでに読めた個別ページは保存し、要約で知らせる。robots.txt 自体が401・403・429でも止める。
- `www.w-nexco.co.jp` へはアクセスしない（コードで拒否）。
- 1社が止まっても他社は続ける。全社が失敗したときだけワークフローを失敗にする。
- 重複起動: 同じモードの前回成功から `min_hours_between_runs`（list 20時間・detail 240時間）以内なら何もしない（`--force` で無視）。さらに workflow の concurrency と、push 競合時に「同じ日の同じ更新」だけなら正常終了。

| 歯止め（会社ごと） | しきい値 | 当たったら |
|---|---|---|
| 一覧が0件・パースできない | — | その会社のデータを1件も変えずに失敗 |
| 一覧の件数が少なすぎる | 会社ごとの `min_entries`（東日本250・中日本150・西日本230） | 同上 |
| 一覧の件数の急減 | 前回10件以上のとき、前回の `drop_ratio`（0.8）未満 | 同上 |
| ページIDの形が不正・重複 | `^[0-9A-Za-z][0-9A-Za-z_-]{0,40}$` | 同上 |
| 個別ページが読めない割合 | 10件以上読んだとき `max_unreadable_ratio`（0.3）超 | 同上 |
| 個別ページの404・読み取り失敗 | — | そのページだけ前回の値のまま（次回再試行） |
| 前回あった駐車台数が読めなくなった | — | そのページだけ前回の値を残す |

## 取れている項目（会社ごと）

| 項目 | 東日本 | 中日本 | 西日本 |
|---|---|---|---|
| 住所 | 番地まで（道央道などの小さなPA 9ページは公式ページに住所が無く空） | 市区町村まで（公式がそこまで） | 番地まで |
| 駐車台数 | 大型・小型・障がい者用（大型/小型） | 大型・小型（「大型との兼用を含む」注記）・障がい者用 | 大型・小型・兼用・二輪・トレーラー・障がい者用 |
| トイレ | 男（大・小）・女・障がい者用 | 男大・男小・女・障がい者用 | 男（個室・小のみ）・女・障がい者用 |
| GS | 銘柄・時間（見出しの末尾の「セルフサービス方式」は給油方式なので銘柄から外す） | 銘柄・時間 | 銘柄・時間（「給油・給電」欄の小見出し。給油方式の説明は載せない） |
| EV | 口数（書かれている場合）・時間 | 口数 | 口数・時間 |
| 店舗の営業時間 | 店舗ごと | **店舗数のみ**（時間は別ページ「店舗情報」で、リクエスト数を抑えるため未取得） | 店舗ごと |
| 一般道から | ウォークインゲート等 | ぷらっとパーク（開閉時間つき） | ウェルカムゲート（JSONのフラグ） |

- 東日本の大型SA・PA（Pasar蓮田・守谷・三芳・幕張など）は独自デザインのページで、住所と駐車場・トイレの欄の class が違う（`cont_information-*`）。両方の形を読む。
- 「施設・サービス」ページが404のSA・PA（東日本の約140ページ）は、SA・PAのトップページを読む（`detail_source` に記録）。
- 営業時間は時刻（7:00・7時〜22時）・24時間・休業などを含む行だけを公式の表記のまま残す。「。」を含む文章の行は、時刻が書かれた告知だけを残し、説明文は捨てる。
- 西日本の地図検索JSONの `mujin_flag` はデータに残すが、意味が未確認のため表示しない（有人店舗のあるページでも True のことがある）。

## 手元での確認

```sh
python3 -m unittest discover -s tests                                   # テスト（ネットワークなし）
python3 scripts/crawl.py --offline tests/fixtures --data-dir /tmp/x     # 保存ページで巡回を試す（ネットワークなし）
python3 scripts/generate_site.py                                        # docs/ を生成
python3 -m http.server 8000 -d docs                                     # http://localhost:8000/ で表示
```

本番の巡回（公式サイトに問い合わせる）は `python3 scripts/crawl.py --mode list`（または `--mode detail`）。`--only east` で会社を絞れる。
マルのVM（プロキシ経由）では `SAPA_FETCHER=curl` を付けると curl で取る（urllib が途中で切られることがあるため。取得の決まりは同じ）。
`--save-raw DIR` で応答を保存すると、`--offline DIR` で同じ応答からパースし直せる（パーサーを直すときに公式を叩き直さない）。
取り込みが途中で止まったときは `--resume-from DIR`（保存済みの応答を使う）と `--resume-404-log FILE`（`--access-log` の記録で404だったURLを再取得しない）を付けて再開する。保存済みでも404でもないURLだけを、通常の決まり（間隔・robots.txt・ブロック時停止）で取りに行く。

## 運用で後から入れる値

- `config.json` の `ga_measurement_id`・`adsense_client_id`・`adsense_ad_slot`（空の間はタグも開示文も出ない。2026-12-27 に3つとも設定）。
- ロゴ・favicon・OGP は `docs/assets/` に `logo.png`・`favicon.png`・`apple-touch-icon.png`・`ogp.jpg` を置く（2026-12-27 作成。アイコンは #66727F、サイトの文字と線は、リンクだと分かるように青みを足した濃いめの #3F5873）。
- 通知は GitHub Secrets の `NTFY_TOPIC`（未設定なら何もしない）。一時停止はリポジトリ変数 `NTFY_PAUSED=true`。
- Cloud Scheduler（`sapa-pochi-list` 週1・`sapa-pochi-detail` 月1）・DNS（`sapa.netaful.jp` → `netafull.github.io`）・Pages・GSC・ポチフル連携（sites.json・各サイトのフッター・ローテーター）は所有者側の作業。
