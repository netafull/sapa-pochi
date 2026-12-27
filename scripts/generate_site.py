#!/usr/bin/env python3
"""data/sapa/*.json から docs/ 一式を生成する静的サイトジェネレータ(SA・PAポチ sapa.netaful.jp)。

展覧会ポチ・100均ポチの骨格(ページ外枠・CSS・広告枠・検索・パンくず・sitemap・robots・feed.json)を踏襲。
ページ: トップ(路線一覧＋検索)・路線(/<路線>/)・施設(/<路線>/<施設>/、上り・下りを1ページに)・都道府県(/pref/…)・検索・about。

表示するのは事実(台数・トイレ数・設備の有無・EVの口数・GSの銘柄と時間・店舗の営業時間・住所・一般道からの出入口)だけ。
公式の説明文・写真・メニューは載せない。読者の表示時に公式サイトへは問い合わせない(すべて生成時に書き出す)。
未確認(null)の項目は出さない。ただし駐車台数だけは「未確認」と出す(道の駅ポチと同じ考え方)。false(なし)も出さない。
"""

from __future__ import annotations

import argparse
import datetime
import html
import json
import re
import shutil
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from common import PREF_SLUGS, PREFS, facility_kind  # noqa: E402
from crawl import COMPANY_SLUGS, load_all, load_companies, load_json  # noqa: E402
from fileio import atomic_write_text  # noqa: E402
from roads import normalize as road_normalize, road_order, road_slug  # noqa: E402

CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
JST = datetime.timezone(datetime.timedelta(hours=9))
DOCS = ROOT / "docs"

SERIES_INDEX_HTML = (
    '<nav class="sites"><span class="lbl">ポチシリーズ一覧：</span>\n'
    '<a href="https://pochi.netaful.jp/">ポチフル</a>\n</nav>'
)

AI_TRAINING_BOTS = ["GPTBot", "CCBot", "Google-Extended", "Applebot-Extended", "anthropic-ai", "ClaudeBot",
                    "Bytespider", "meta-externalagent", "cohere-training-data-crawler", "Diffbot", "Omgilibot"]

COMPANIES: dict[str, dict] = {}
RESERVED = {"pref", "search", "about", "assets", "static"}


def esc(s) -> str:
    return html.escape("" if s is None else str(s), quote=True)


def safe_http_url(url) -> str:
    if not isinstance(url, str):
        return ""
    u = url.strip()
    return u if re.match(r"https?://", u, re.I) and not re.search(r"[\x00-\x20]", u) else ""


def site_url() -> str:
    return CONFIG.get("site_url", "")


def has_asset(name: str) -> bool:
    return (DOCS / "assets" / name).is_file()


# ---------------------------------------------------------------------------
# CSS・広告・外枠(展覧会ポチと同じ骨格)
# ---------------------------------------------------------------------------

CSS = """
:root { --bg: #f8f7f6; --card: #ffffff; --text: #1f1d1d; --muted: #66605f; --accent: __ACCENT__; --line: #e6e1df; }
@media (prefers-color-scheme: dark) {
  :root { --bg: #151313; --card: #1f1c1c; --text: #ece8e7; --muted: #a39b99; --line: #393433; --accent: __ACCENT_DARK__; }
}
* { box-sizing: border-box; margin: 0; padding: 0; }
body { background: var(--bg); color: var(--text); font-family: "Hiragino Sans", "Noto Sans JP", sans-serif; line-height: 1.6; }
a { color: inherit; }
header { padding: 24px 16px 12px; max-width: 980px; margin: 0 auto; }
header h1 a, header .site-title a { text-decoration: none; font-size: 22px; display: inline-flex; align-items: center; gap: 8px; }
header h1 img, header .site-title img { width: 44px; height: 44px; }
header .site-title { font-size: 2em; font-weight: 700; }
header p { color: var(--muted); font-size: 13px; margin-top: 4px; }
nav.gnav { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 10px; }
nav.gnav a { text-decoration: none; padding: 5px 12px; border-radius: 999px; border: 1px solid var(--line);
  background: var(--card); font-size: 13px; }
nav.gnav a:hover { border-color: var(--accent); }
nav.crumbs { font-size: 12px; color: var(--muted); margin-top: 8px; }
nav.crumbs a { text-decoration: none; color: var(--accent); }
.sites { margin-top: 10px; display: flex; gap: 8px; flex-wrap: wrap; align-items: baseline; }
.sites .lbl { font-size: 12px; color: var(--muted); }
.sites a { font-size: 12px; padding: 3px 10px; border-radius: 999px; border: 1px solid var(--line);
  background: var(--card); text-decoration: none; }
main { max-width: 980px; margin: 0 auto; padding: 8px 16px 48px; }
h2, h1.pt { font-size: 18px; padding-left: 10px; border-left: 4px solid var(--accent); margin: 24px 0 12px; }
.lead { color: var(--muted); font-size: 13px; margin: 4px 0 10px; }
.grid { display: grid; gap: 10px; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); }
.item { display: block; background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 12px;
  text-decoration: none; }
.item:hover { border-color: var(--accent); }
.item .mu { font-size: 12px; color: var(--muted); }
.item .t { font-size: 15px; font-weight: 600; margin-top: 2px; display: -webkit-box; -webkit-line-clamp: 3;
  -webkit-box-orient: vertical; overflow: hidden; }
.item .p { margin-top: 6px; font-size: 13px; }
.b { display: inline-block; font-size: 11px; font-weight: 700; padding: 1px 8px; border-radius: 999px; margin-right: 6px;
  vertical-align: 1px; border: 1px solid var(--accent); color: var(--accent); }
.b.last { background: var(--accent); color: #fff; }
.b.end { border-color: var(--line); color: var(--muted); }
@media (prefers-color-scheme: dark) { .b.last { color: #151313; } }
.tag { font-size: 11px; color: var(--muted); border: 1px solid var(--line); border-radius: 4px; padding: 0 5px; margin-left: 4px; }
.more { margin: 14px 0; font-size: 14px; }
.more a { color: var(--accent); }
.monthlist { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 12px; }
.monthlist a { text-decoration: none; padding: 8px 12px; background: var(--card); border: 1px solid var(--line);
  border-radius: 8px; font-size: 13px; }
.monthlist a:hover { border-color: var(--accent); }
.monthlist .n { color: var(--muted); font-size: 12px; margin-left: 6px; }
.tablewrap { overflow-x: auto; background: var(--card); border: 1px solid var(--line); border-radius: 10px; }
table.list { width: 100%; border-collapse: collapse; font-size: 13px; }
table.list th, table.list td { border-bottom: 1px solid var(--line); text-align: left; padding: 7px 8px; vertical-align: top; }
table.list th { color: var(--muted); font-weight: 500; white-space: nowrap; background: var(--bg); }
table.list td.d { white-space: nowrap; }
table.list .nw { white-space: nowrap; }
table.list a { color: var(--accent); text-decoration: none; }
.detail { background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 20px; margin-top: 12px; }
.detail h1 { font-size: 21px; line-height: 1.45; }
.detail .mu { font-size: 14px; color: var(--muted); margin-bottom: 6px; }
.detail .mu a { color: var(--accent); }
.detail h2 { margin: 18px 0 6px; font-size: 15px; padding: 0; border: 0; }
.detail table.facts { border-collapse: collapse; font-size: 14px; margin-top: 12px; width: 100%; }
.detail table.facts th, .detail table.facts td { border-bottom: 1px solid var(--line); text-align: left; padding: 8px 4px;
  vertical-align: top; }
.detail table.facts th { color: var(--muted); font-weight: 500; width: 7.5em; white-space: nowrap; }
.detail .note { font-size: 12px; color: var(--muted); margin-top: 8px; }
.detail a { color: var(--accent); }
.official { display: inline-block; margin-top: 14px; padding: 9px 18px; border-radius: 8px; border: 1px solid var(--accent);
  text-decoration: none; font-size: 14px; }
.searchbox { margin: 12px 0; }
.searchbox input { width: 100%; font-size: 15px; padding: 10px 12px; border-radius: 8px; border: 1px solid var(--line);
  background: var(--card); color: var(--text); font-family: inherit; }
.filters { display: flex; gap: 12px; flex-wrap: wrap; font-size: 13px; margin: 6px 0; }
.filters select { font-size: 13px; padding: 4px 6px; border-radius: 6px; border: 1px solid var(--line); background: var(--card);
  color: var(--text); }
#search-status { font-size: 12px; color: var(--muted); margin: 6px 0; }
.about-body p { margin-top: 10px; font-size: 14px; }
.about-body a { color: var(--accent); }
.about { max-width: 980px; margin: 40px auto 0; padding: 20px 16px 0; border-top: 1px solid var(--line);
  color: var(--muted); font-size: 13px; line-height: 1.9; }
.about h2 { font-size: 14px; border-left-width: 3px; margin-bottom: 8px; color: var(--text); }
.about a { color: var(--accent); }
.empty { color: var(--muted); font-size: 14px; padding: 12px 0; }
footer { max-width: 980px; margin: 0 auto; padding: 16px; color: var(--muted); font-size: 12px; border-top: 1px solid var(--line); }
footer a { color: inherit; }
/* 手動のAdSense広告枠。設定が空の間は何も出力しない(width:100%必須、未充填は畳む) */
.ad-slot { width: 100%; max-width: 960px; margin: 16px auto; background: var(--card); border: 1px solid var(--line);
  border-radius: 10px; padding: 12px; text-align: center; }
.ad-slot:has(ins[data-ad-status="unfilled"]) { display: none; }
.grid > .ad-slot { max-width: none; margin: 0; }
"""


def build_css() -> str:
    return (CSS.replace("__ACCENT__", CONFIG.get("site_accent") or "#8E3B46")
            .replace("__ACCENT_DARK__", CONFIG.get("site_accent_dark") or "#E8A0AA"))


ADS_EVERY = 12
ADS_MAX_PER_GRID = 3


def render_ad_slot() -> str:
    """手動設置のディスプレイ広告。adsense_client_id / adsense_ad_slot のどちらかが空なら何も出さない。"""
    ad_slot = CONFIG.get("adsense_ad_slot", "")
    adsense_id = CONFIG.get("adsense_client_id", "")
    if not ad_slot or not adsense_id:
        return ""
    return f"""<div class="ad-slot">
<ins class="adsbygoogle" style="display:block" data-ad-client="{esc(adsense_id)}" data-ad-slot="{esc(ad_slot)}"
     data-ad-format="rectangle" data-full-width-responsive="true"></ins>
</div>"""


AD_JS = """
<script>
function syncAds() {
  document.querySelectorAll("ins[data-ad-slot]").forEach(function (ins) {
    if (ins.dataset.pushed) return;
    if (ins.offsetParent === null) { ins.classList.remove("adsbygoogle"); return; }
    ins.classList.add("adsbygoogle");
    ins.dataset.pushed = "1";
    (window.adsbygoogle = window.adsbygoogle || []).push({});
  });
}
syncAds();
</script>
"""


def disclosure_text() -> str:
    """フッター開示文(ポチ共通の統一文。2026-11-23)。実際に使っているものだけを書く。"""
    ads = bool(CONFIG.get("adsense_client_id"))
    ga = bool(CONFIG.get("ga_measurement_id"))
    if ads and ga:
        return "当サイトはGoogle AdSenseを掲載し、Googleアナリティクスを使っています。いずれもCookieを使うことがあります。"
    if ga:
        return "Googleアナリティクス（Cookie）を利用しています。"
    if ads:
        return "当サイトはGoogle AdSenseを掲載しています。Cookieを使うことがあります。"
    return ""


GNAV = ('<nav class="gnav"><a href="/">路線から探す</a><a href="/pref/">都道府県から探す</a><a href="/search/">検索</a>'
        '<a href="/about/">このサイトについて</a></nav>')


def page_shell(title: str, description: str, body: str, path: str, extra_head: str = "",
               header_ad: bool = False, is_top: bool = False) -> str:
    canonical = site_url() + path
    page_title = (f'{esc(title)}｜{esc(CONFIG["site_title"])}' if title != CONFIG["site_title"]
                  else esc(CONFIG.get("top_title") or title))
    ga_id = CONFIG.get("ga_measurement_id")
    ga_tag = ""
    if ga_id:  # 未設定(空)の間はタグを出さない
        ga_tag = (f'<script async src="https://www.googletagmanager.com/gtag/js?id={esc(ga_id)}"></script>\n'
                  "<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}"
                  f"gtag('js',new Date());gtag('config','{esc(ga_id)}');</script>")
    adsense_id = CONFIG.get("adsense_client_id", "")
    adsense_tag = ('<script async src="https://pagead2.googlesyndication.com/pagead/js/'
                   f'adsbygoogle.js?client={esc(adsense_id)}" crossorigin="anonymous"></script>' if adsense_id else "")
    ad_js = AD_JS if adsense_id and CONFIG.get("adsense_ad_slot") else ""
    header_ad_html = render_ad_slot() if header_ad else ""

    logo_img = '<img src="/assets/logo.png" alt="" width="44" height="44">' if has_asset("logo.png") else ""
    icon_tags = []
    if has_asset("favicon.png"):
        icon_tags.append('<link rel="icon" type="image/png" sizes="96x96" href="/assets/favicon.png">')
    if has_asset("apple-touch-icon.png"):
        icon_tags.append('<link rel="apple-touch-icon" href="/assets/apple-touch-icon.png">')
    ogp_tags = []
    if has_asset("ogp.jpg"):
        ogp_tags = [f'<meta property="og:image" content="{esc(site_url())}assets/ogp.jpg">',
                    '<meta property="og:image:width" content="1200">', '<meta property="og:image:height" content="630">',
                    '<meta name="twitter:card" content="summary_large_image">']

    related = CONFIG.get("related_sites") or []
    links = "\n".join(f'<a href="{esc(s["url"])}">{esc(s["name"])}'
                      + (f'<span class="lbl"> {esc(s["desc"])}</span>' if s.get("desc") else "") + "</a>"
                      for s in related)
    related_html = f'<nav class="sites"><span class="lbl">関連サイト</span>\n{links}\n</nav>' if related else ""
    disclosure = disclosure_text()
    site_name = f'<a href="/">{logo_img}{esc(CONFIG["site_title"])}</a>'
    site_head = f"<h1>{site_name}</h1>" if is_top else f'<div class="site-title">{site_name}</div>'

    out = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{page_title}</title>
<meta name="description" content="{esc(description)}">
<link rel="canonical" href="{esc(canonical)}">
{ga_tag}
{adsense_tag}
{chr(10).join(icon_tags)}
<meta property="og:type" content="website">
<meta property="og:title" content="{page_title}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:url" content="{esc(canonical)}">
<meta property="og:site_name" content="{esc(CONFIG['site_title'])}">
<meta property="og:locale" content="ja_JP">
{chr(10).join(ogp_tags)}
<style>{build_css()}</style>
{extra_head}
</head>
<body>
<header>
{site_head}
<p>{esc(CONFIG["site_tagline"])}</p>
{GNAV}
</header>
{header_ad_html}
<main>
{body}
</main>
<footer>
駐車台数・設備・営業時間は、NEXCO各社の公式ページから取得した時点のものです。改装・工事・年末年始などで変わることがあります。お出かけの前に必ず公式ページでご確認ください。
当サイトはNEXCO東日本・中日本・西日本とは関係のない非公式サイトです。
{disclosure}
｜ <a href="/about/">このサイトについて</a>
{related_html}
{SERIES_INDEX_HTML}
</footer>
{ad_js}
</body>
</html>
"""
    if adsense_id:
        out = re.sub(r'<a (?![^>]*data-google-vignette)', '<a data-google-vignette="false" ', out)
    return out


def breadcrumb_ld(crumbs: list[tuple[str, str]]) -> str:
    data = {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [{"@type": "ListItem", "position": i, "name": n, "item": site_url() + p}
                                for i, (n, p) in enumerate(crumbs, 1)]}
    return ('<script type="application/ld+json">' + json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
            + "</script>")


def breadcrumb_nav(crumbs: list[tuple[str, str]]) -> str:
    parts = [f'<a href="/{esc(p)}">{esc(n)}</a>' for n, p in crumbs[:-1]]
    if crumbs:
        parts.append(f'<span aria-current="page">{esc(crumbs[-1][0])}</span>')
    return '<nav class="crumbs" aria-label="パンくずリスト">' + " &gt; ".join(parts) + "</nav>"


def list_page(title: str, h1: str, description: str, path: str, crumbs, body: str, lead: str = "") -> str:
    lead_html = f'<p class="lead">{esc(lead)}</p>' if lead else ""
    inner = f'<h1 class="pt">{esc(h1)}</h1>\n{breadcrumb_nav(crumbs)}\n{lead_html}\n{body}'
    return page_shell(title, description, inner, path, extra_head=breadcrumb_ld(crumbs), header_ad=True)



CSS += """
.roadlist { display: grid; gap: 8px; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); }
.roadlist a { display: flex; justify-content: space-between; gap: 8px; text-decoration: none; padding: 9px 12px;
  background: var(--card); border: 1px solid var(--line); border-radius: 8px; font-size: 14px; }
.roadlist a:hover { border-color: var(--accent); }
.roadlist .n, .monthlist .n { color: var(--muted); font-size: 12px; white-space: nowrap; }
.chips { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 6px; }
.chip { font-size: 11px; padding: 1px 7px; border-radius: 999px; border: 1px solid var(--line); color: var(--muted); }
.chip.on { border-color: var(--accent); color: var(--accent); }
.sides { display: grid; gap: 12px; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); margin-top: 12px; }
.side { background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 16px; }
.side h2 { margin: 0 0 6px; font-size: 17px; }
.side .to { font-size: 13px; color: var(--muted); }
.park { display: flex; gap: 14px; flex-wrap: wrap; margin: 10px 0 4px; }
.park div { min-width: 64px; }
.park .num { font-size: 26px; font-weight: 700; line-height: 1.1; }
.park .lb { font-size: 11px; color: var(--muted); }
table.facts { border-collapse: collapse; font-size: 14px; margin-top: 10px; width: 100%; }
table.facts th, table.facts td { border-bottom: 1px solid var(--line); text-align: left; padding: 7px 4px; vertical-align: top; }
table.facts th { color: var(--muted); font-weight: 500; width: 7.5em; white-space: nowrap; }
.side .src { font-size: 12px; color: var(--muted); margin-top: 10px; }
.side a { color: var(--accent); }
.note { font-size: 12px; color: var(--muted); margin-top: 10px; }
.fac-head { margin-top: 12px; }
.fac-head h1 { font-size: 22px; }
.fac-head .mu { font-size: 13px; color: var(--muted); }
.fac-head .mu a { color: var(--accent); }
td.num, th.num { text-align: right; white-space: nowrap; }
"""


# ---------------------------------------------------------------------------
# データ → 施設
# ---------------------------------------------------------------------------

FLAG_LABELS = [("restaurant", "レストラン"), ("foodcourt", "フードコート"), ("cafe", "カフェ"), ("takeout", "テイクアウト"),
               ("shop", "売店"), ("convenience", "コンビニ"), ("gs", "ガソリンスタンド"), ("ev", "EV急速充電"),
               ("shower", "シャワー"), ("bath", "入浴施設"), ("hotel", "宿泊"), ("laundry", "コインランドリー"),
               ("dogrun", "ドッグラン"), ("baby", "ベビーコーナー"), ("atm", "ATM"), ("wifi", "無料Wi-Fi"),
               ("general_access", "一般道から入れる"), ("highway_oasis", "ハイウェイオアシス"), ("smart_ic", "スマートIC"),
               ("aed", "AED")]
CHIP_KEYS = ("gs", "ev", "shower", "bath", "hotel", "dogrun", "convenience", "general_access")
SEARCH_FLAGS = ("gs", "ev", "shower", "bath", "dogrun", "convenience", "general_access", "hotel")
DIR_ORDER = {"up": 0, "down": 1, "none": 2}


def side_flags(rec: dict) -> dict:
    """そのページの設備フラグ(個別ページ＋一覧)。True だけを「あり」として使う。"""
    det = rec.get("detail") or {}
    flags = dict((rec.get("list") or {}).get("flags") or {})
    for k, v in (det.get("flags") or {}).items():
        if v is not None:
            flags[k] = v if not flags.get(k) else True
    if det.get("gs"):
        flags["gs"] = True
    if det.get("ev_ports"):
        flags["ev"] = True
    return flags


def side_parking(rec: dict) -> dict:
    det = rec.get("detail") or {}
    p = dict(det.get("parking") or {})
    lst = rec.get("list") or {}
    if p.get("large") is None and lst.get("parking_large") is not None:
        p["large"] = lst["parking_large"]
    if p.get("small") is None and lst.get("parking_small") is not None:
        p["small"] = lst["parking_small"]
    return p


def build_facilities(stores: dict[str, dict], slugs: dict[str, str]) -> list[dict]:
    """上り・下り別のページを施設(facility_key)ごとに束ねる。一覧から消えたページは外す。URLが未割り当ての施設は出さない。"""
    groups: dict[str, list[dict]] = defaultdict(list)
    for slug in COMPANY_SLUGS:
        for rec in (stores.get(slug) or {}).get("pages", {}).values():
            if rec.get("missing_since"):
                continue
            groups[rec["facility_key"]].append(dict(rec, company=slug))
    out = []
    for key, sides in groups.items():
        path = slugs.get(key)
        if not path:
            continue
        sides.sort(key=lambda r: (DIR_ORDER.get(r.get("dir"), 3), r["page_id"]))
        first = sides[0]
        dets = [s.get("detail") or {} for s in sides]
        prefs = []
        for d in dets:
            if d.get("pref") and d["pref"] not in prefs:
                prefs.append(d["pref"])
        flags: dict[str, bool] = {}
        for s in sides:
            for k, v in side_flags(s).items():
                if v:
                    flags[k] = True
        company = first["company"]
        order = min(s.get("list_order", 0) for s in sides)
        if company == "west":
            order = min(int(s["page_id"]) for s in sides if s["page_id"].isdigit()) if any(
                s["page_id"].isdigit() for s in sides) else order
        out.append({
            "key": key, "path": path + "/", "company": company, "name": first["name"],
            "kind": facility_kind(first.get("official_name") or first["name"]),
            "brand": next((d.get("brand_name") for d in dets if d.get("brand_name") and d["brand_name"] != first["name"]), None),
            "road": road_normalize(first["road"]), "road_number": first.get("road_number"),
            "road_slug": path.split("/")[0], "prefs": prefs, "sides": sides, "flags": flags, "order": order,
            "first_seen": min(s.get("first_seen") or "9999" for s in sides),
            "initial": all(s.get("initial") for s in sides),
            "checked": max((s.get("checked") or "") for s in sides) or None,
        })
    out.sort(key=lambda f: (road_order(f["road"]), f["road"], COMPANIES.get(f["company"], {}).get("order", 9), f["order"]))
    disambiguate_names(out)
    return out


def disambiguate_names(facs: list[dict]) -> None:
    """同じ路線に同じ名前の施設が複数あるとき(上り・下りが別の施設キーになっている西湘PAなど)、
    片方向だけの施設は名前に「（上り）」「（下り）」を付けて区別する。URL(path)は変えない。"""
    by: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for f in facs:
        by[(f["road_slug"], f["name"])].append(f)
    for group in by.values():
        if len(group) < 2:
            continue
        for f in group:
            labels = {side_label(s) for s in f["sides"]}
            if len(labels) == 1 and (lab := labels.pop()):
                f["name"] = f"{f['name']}（{lab}）"


def roads_of(facs: list[dict]) -> list[tuple[str, str, list[dict]]]:
    by: dict[str, list[dict]] = defaultdict(list)
    names: dict[str, str] = {}
    for f in facs:
        by[f["road_slug"]].append(f)
        names.setdefault(f["road_slug"], f["road"])
    return sorted(((s, names[s], fs) for s, fs in by.items()), key=lambda x: (road_order(x[1]), x[1]))


def company_names(facs: list[dict]) -> str:
    seen = []
    for f in facs:
        n = COMPANIES[f["company"]]["name"]
        if n not in seen:
            seen.append(n)
    return "・".join(seen)


# ---------------------------------------------------------------------------
# 部品
# ---------------------------------------------------------------------------

def chips(flags: dict, keys=CHIP_KEYS) -> str:
    labels = dict(FLAG_LABELS)
    items = [f'<span class="chip on">{esc(labels[k])}</span>' for k in keys if flags.get(k)]
    return f'<div class="chips">{"".join(items)}</div>' if items else ""


def num(v) -> str:
    return "未確認" if v is None else f"{v:,}"


def parking_short(rec: dict) -> str:
    p = side_parking(rec)
    if p.get("large") is None and p.get("small") is None:
        return "未確認"
    return f"大型{num(p.get('large'))}・小型{num(p.get('small'))}"


def parking_short_html(rec: dict) -> str:
    """一覧表用。「大型61」「小型72」をそれぞれ折り返さない塊にする(スマホで「大型／61」と割れないように)。"""
    p = side_parking(rec)
    if p.get("large") is None and p.get("small") is None:
        return '<span class="nw">未確認</span>'
    return (f'<span class="nw">大型{esc(num(p.get("large")))}</span>・'
            f'<span class="nw">小型{esc(num(p.get("small")))}</span>')


def side_label(rec: dict) -> str:
    det = rec.get("detail") or {}
    lab = det.get("dir_label") or rec.get("dir_label") or ""
    return lab


def side_to(rec: dict) -> str:
    det = rec.get("detail") or {}
    return det.get("direction_to") or rec.get("direction_to") or ""


def render_fac_table(facs: list[dict], show_road: bool = False) -> str:
    if not facs:
        return '<p class="empty">該当するSA・PAはありません。</p>'
    trs = []
    for f in facs:
        park = "<br>".join(f"{esc(side_label(s))}：{parking_short_html(s)}" for s in f["sides"])
        road = f'<td>{esc(f["road"])}</td>' if show_road else ""
        trs.append(f'<tr><td><a href="/{esc(f["path"])}">{esc(f["name"])}</a>{chips(f["flags"])}</td>{road}'
                   f'<td>{esc("・".join(f["prefs"]))}</td><td>{park}</td></tr>')
    th_road = "<th>路線</th>" if show_road else ""
    return ('<div class="tablewrap"><table class="list"><thead><tr><th>SA・PA</th>' + th_road
            + "<th>都道府県</th><th>駐車台数</th></tr></thead><tbody>\n" + "\n".join(trs) + "\n</tbody></table></div>")


PARK_LABELS = (("large", "大型"), ("small", "小型"), ("shared", "大型・小型兼用"), ("motorcycle", "二輪"),
               ("trailer", "トレーラー"), ("disabled_large", "障がい者用（大型）"), ("disabled_small", "障がい者用（小型）"))


def render_side(rec: dict, company: dict) -> str:
    det = rec.get("detail") or {}
    p = side_parking(rec)
    big = [f'<div><div class="num">{esc(num(p.get(k)))}</div><div class="lb">{lab}</div></div>'
           for k, lab in PARK_LABELS[:2]]
    for k, lab in PARK_LABELS[2:]:
        if p.get(k) is not None:
            big.append(f'<div><div class="num">{p[k]:,}</div><div class="lb">{lab}</div></div>')
    rows = []
    if det.get("small_includes_shared"):
        rows.append(("駐車場の注記", "小型の台数は大型との兼用を含む（公式の記載）"))
    if det.get("address"):
        rows.append(("住所", esc(det["address"])))
    t = det.get("toilets") or {}
    tparts = []
    if t.get("men_stall") is not None:
        tparts.append(f"男性 個室{t['men_stall']}")
    if t.get("men_urinal") is not None:
        tparts.append(f"男性 小便器{t['men_urinal']}")
    if t.get("women") is not None:
        tparts.append(f"女性 {t['women']}")
    if t.get("accessible") is not None:
        tparts.append(f"障がい者用 {t['accessible']}")
    if tparts:
        rows.append(("トイレ", esc("・".join(tparts))))
    gs = det.get("gs")
    if gs:
        rows.append(("ガソリンスタンド", esc("　".join(x for x in (gs.get("brand"), gs.get("hours")) if x) or "あり")))
    elif side_flags(rec).get("gs"):
        rows.append(("ガソリンスタンド", "あり"))
    if det.get("ev_ports"):
        rows.append(("EV急速充電", esc(f"{det['ev_ports']}{det.get('ev_unit') or '口'}" + (f"　{det['ev_hours']}" if det.get("ev_hours") else ""))))
    elif side_flags(rec).get("ev"):
        rows.append(("EV急速充電", "あり" + (f"　{esc(det['ev_hours'])}" if det.get("ev_hours") else "")))
    if side_flags(rec).get("general_access"):
        h = det.get("general_access_hours")
        rows.append(("一般道から", "入れる出入口・駐車場あり" + (f"（{esc(h)}）" if h else "")))
    shops = [s for s in det.get("shops") or [] if s.get("hours") or s.get("count")]
    if shops:
        lis = "".join(f'<li>{esc(s["name"])}' + (f'（{s["count"]}店）' if s.get("count") else "")
                      + (f'　{esc(s["hours"])}' if s.get("hours") else "") + "</li>" for s in shops[:20])
        rows.append(("店舗・時間", f'<ul style="padding-left:1.1em">{lis}</ul>'))
    labels = dict(FLAG_LABELS)
    fl = side_flags(rec)
    eq = [labels[k] for k, _ in FLAG_LABELS if fl.get(k)]
    if eq:
        rows.append(("設備", "".join(f'<span class="chip on">{esc(x)}</span> ' for x in eq)))
    # 西日本の地図検索JSONの mujin_flag(list.unmanned)は意味が未確認のため表示しない
    # (淡河PA上りのように、時間つきの有人店舗があるページでも True になっている)
    trs = "".join(f"<tr><th>{k}</th><td>{v}</td></tr>" for k, v in rows)
    src = safe_http_url(rec.get("detail_source") or rec.get("source_url"))
    checked = rec.get("checked")
    src_html = (f'<p class="src">出典：<a href="{esc(src)}" target="_blank" rel="noopener">{esc(company["name"])}（{esc(company["site_name"])}）の公式ページ</a>'
                + (f"（{esc(checked)} 確認）" if checked else "（個別ページは未取得。一覧の値のみ）") + "</p>") if src else ""
    to = side_to(rec)
    return (f'<section class="side"><h2>{esc(side_label(rec) or "上下共通")}</h2>'
            + (f'<div class="to">{esc(to)}</div>' if to else "")
            + f'<div class="park">{"".join(big)}</div><table class="facts">{trs}</table>{src_html}</section>')


# ---------------------------------------------------------------------------
# 各ページ
# ---------------------------------------------------------------------------

def render_search_box(autofocus: bool = False) -> str:
    return (f'<form class="searchbox" action="/search/" role="search"><input id="search-input" name="q" type="search"'
            f'{" autofocus" if autofocus else ""} placeholder="SA・PA名・路線名・都道府県で検索（例: 海老名、東北道、静岡）">'
            '</form>')


def render_top(facs: list[dict]) -> str:
    rs = roads_of(facs)
    blocks = []
    for cslug in COMPANY_SLUGS:
        c = COMPANIES.get(cslug)
        if not c:
            continue
        mine = [(s, n, [f for f in fs if f["company"] == cslug]) for s, n, fs in rs]
        mine = [x for x in mine if x[2]]
        if not mine:
            continue
        links = "\n".join(f'<a href="/{esc(s)}/">{esc(n)}<span class="n">{len(fs)}か所</span></a>' for s, n, fs in mine)
        blocks.append(f'<h2>{esc(c["name"])}の路線</h2><div class="roadlist">{links}</div>')
    prefs = sorted({p for f in facs for p in f["prefs"]}, key=PREFS.index)
    plinks = "\n".join(f'<a href="/pref/{PREF_SLUGS[p]}/">{esc(p)}</a>' for p in prefs)
    body = (render_search_box()
            + f'<p class="lead">NEXCO東日本・中日本・西日本のSA・PA {len(facs):,}か所（上り・下りは1ページにまとめています）。'
            '駐車台数・トイレの数・ガソリンスタンド・EV急速充電・店舗の営業時間を、各社の公式ページから集めています。</p>'
            + "\n".join(blocks)
            + f'<h2>都道府県から探す</h2><div class="monthlist">{plinks}</div>'
            + render_about_block())
    return page_shell(CONFIG["site_title"], CONFIG["site_description"], body, "", header_ad=True, is_top=True)


def render_road_page(slug: str, name: str, facs: list[dict]) -> str:
    num_ = facs[0].get("road_number")
    crumbs = [("トップ", ""), (name, f"{slug}/")]
    lead = f"{company_names(facs)}の公式ページから。路線の起点側からおおむね順に並べています。"
    return list_page(f"{name}のSA・PA一覧", f"{name}のSA・PA（{len(facs)}か所）",
                     f"{name}{'（' + num_ + '）' if num_ else ''}のサービスエリア・パーキングエリア{len(facs)}か所の駐車台数・設備の一覧。",
                     f"{slug}/", crumbs, render_fac_table(facs), lead=lead)


def render_facility(f: dict, same_road: list[dict]) -> str:
    c = COMPANIES[f["company"]]
    sides = "".join(render_side(s, c) for s in f["sides"])
    prefs = "・".join(f'<a href="/pref/{PREF_SLUGS[p]}/">{esc(p)}</a>' for p in f["prefs"])
    brand = f'（{esc(f["brand"])}）' if f.get("brand") else ""
    idx = next((i for i, x in enumerate(same_road) if x["key"] == f["key"]), None)
    nav = []
    if idx is not None:
        if idx > 0:
            nav.append(f'前：<a href="/{esc(same_road[idx - 1]["path"])}">{esc(same_road[idx - 1]["name"])}</a>')
        if idx + 1 < len(same_road):
            nav.append(f'次：<a href="/{esc(same_road[idx + 1]["path"])}">{esc(same_road[idx + 1]["name"])}</a>')
    head = (f'<div class="fac-head"><div class="mu"><a href="/{esc(f["road_slug"])}/">{esc(f["road"])}</a>'
            f'{"・" + prefs if prefs else ""}・{esc(c["name"])}</div><h1>{esc(f["name"])}{brand}</h1></div>')
    body = (head + breadcrumb_nav(crumbs := [("トップ", ""), (f["road"], f'{f["road_slug"]}/'), (f["name"], f["path"])])
            + f'<div class="sides">{sides}</div>'
            + '<p class="note">数字・時間は各社の公式ページに書かれている値をそのまま載せています（足したり引いたりしていません）。'
            '公式に書かれていない項目は載せていません（駐車台数だけは「未確認」と表示）。設備は「ある」と確認できたものだけを表示しています。'
            '営業時間は年末年始や工事で変わることがあるので、お出かけ前に出典の公式ページでご確認ください。</p>'
            + (f'<p class="more">{"　".join(nav)}</p>' if nav else "")
            + render_ad_slot())
    park = "・".join(f"{side_label(s)} {parking_short(s)}" for s in f["sides"])
    desc = f"{f['road']}の{f['name']}（{'・'.join(f['prefs'])}）の駐車台数（{park}）、トイレ、ガソリンスタンド、EV急速充電、店舗の営業時間。"
    return page_shell(f"{f['name']}（{f['road']}）の駐車台数・設備", desc, body, f["path"],
                      extra_head=breadcrumb_ld(crumbs))


def render_pref_index(facs: list[dict]) -> str:
    cnt = defaultdict(int)
    for f in facs:
        for p in f["prefs"]:
            cnt[p] += 1
    links = "\n".join(f'<a href="/pref/{PREF_SLUGS[p]}/">{esc(p)}<span class="n">{cnt[p]}か所</span></a>'
                      for p in PREFS if cnt.get(p))
    crumbs = [("トップ", ""), ("都道府県から探す", "pref/")]
    return list_page("都道府県別のSA・PA", "都道府県から探す", "都道府県ごとの高速道路のサービスエリア・パーキングエリア一覧。",
                     "pref/", crumbs, f'<div class="monthlist">{links}</div>',
                     lead="住所が公式ページに書かれているSA・PAを、住所の都道府県で分けています。上りと下りで県が違う施設は両方の県に出ます。")


def render_pref_page(pref: str, facs: list[dict]) -> str:
    slug = PREF_SLUGS[pref]
    body = []
    for rs, rn, fs in roads_of(facs):
        body.append(f'<h2><a href="/{esc(rs)}/" style="text-decoration:none">{esc(rn)}</a>（{len(fs)}か所）</h2>' + render_fac_table(fs))
    crumbs = [("トップ", ""), ("都道府県から探す", "pref/"), (pref, f"pref/{slug}/")]
    return list_page(f"{pref}のSA・PA一覧", f"{pref}のSA・PA（{len(facs)}か所）",
                     f"{pref}にある高速道路のサービスエリア・パーキングエリア{len(facs)}か所の駐車台数・設備を路線別に。",
                     f"pref/{slug}/", crumbs, "\n".join(body))


SEARCH_JS = """
<script>
(function () {
  var box = document.getElementById('search-input');
  var results = document.getElementById('search-results');
  var status = document.getElementById('search-status');
  var fp = document.getElementById('f-pref');
  var fl = Array.prototype.slice.call(document.querySelectorAll('input[data-flag]'));
  if (!box || !results) return;
  var index = null;
  var LABELS = __LABELS__;
  function esc(v) {
    return String(v == null ? '' : v).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function norm(s) { return String(s || '').normalize('NFKC').toLowerCase().replace(/道$/, ''); }
  function run() {
    var q = norm(box.value.trim());
    var pv = fp ? fp.value : '';
    var need = fl.filter(function (x) { return x.checked; }).map(function (x) { return x.getAttribute('data-flag'); });
    if (!q && !pv && !need.length) { results.innerHTML = ''; status.textContent = ''; return; }
    if (!index) {
      status.textContent = '読み込み中…';
      fetch('/search-index.json').then(function (r) { return r.json(); }).then(function (data) {
        index = data.map(function (it) { it.k = norm(it.n + ' ' + (it.b || '') + ' ' + it.r + ' ' + it.p.join(' ') + ' ' + it.c); return it; }); run();
      }).catch(function () { status.textContent = '検索データを読み込めませんでした'; });
      return;
    }
    var words = q ? q.split(/\\s+/).map(function (w) { return w.replace(/(道|自動車道|高速道路|高速)$/, ''); }) : [];
    var hits = index.filter(function (it) {
      if (pv && it.p.indexOf(pv) === -1) return false;
      for (var i = 0; i < need.length; i++) if (it.f.indexOf(need[i]) === -1) return false;
      return words.every(function (w) { return it.k.indexOf(w) !== -1; });
    });
    status.textContent = hits.length + '件' + (hits.length > 100 ? '（100件まで表示）' : '');
    results.innerHTML = hits.slice(0, 100).map(function (it) {
      var ch = it.f.map(function (k) { return LABELS[k] ? '<span class="chip on">' + esc(LABELS[k]) + '</span>' : ''; }).join('');
      return '<a class="item" href="/' + esc(it.u) + '"><div class="mu">' + esc(it.r) + '・' + esc(it.p.join('・')) +
        '</div><div class="t">' + esc(it.n) + '</div><div class="p">' + esc(it.k2) + '</div><div class="chips">' + ch + '</div></a>';
    }).join('');
  }
  box.addEventListener('input', run);
  if (fp) fp.addEventListener('change', run);
  fl.forEach(function (x) { x.addEventListener('change', run); });
  var q0 = new URLSearchParams(location.search).get('q');
  if (q0) { box.value = q0; run(); }
})();
</script>
"""


def build_search_index(facs: list[dict]) -> list[dict]:
    out = []
    for f in facs:
        out.append({"u": f["path"], "n": f["name"], "b": f.get("brand") or "", "r": f["road"], "p": f["prefs"],
                    "c": COMPANIES[f["company"]]["name"], "f": [k for k in SEARCH_FLAGS if f["flags"].get(k)],
                    "k2": " / ".join(f"{side_label(s)} {parking_short(s)}" for s in f["sides"])})
    return out


def render_search_page(facs: list[dict]) -> str:
    prefs = sorted({p for f in facs for p in f["prefs"]}, key=PREFS.index)
    opts = "".join(f'<option value="{esc(p)}">{esc(p)}</option>' for p in prefs)
    labels = dict(FLAG_LABELS)
    boxes = "".join(f'<label><input type="checkbox" data-flag="{k}"> {esc(labels[k])}</label>' for k in SEARCH_FLAGS)
    js = SEARCH_JS.replace("__LABELS__", json.dumps({k: labels[k] for k in SEARCH_FLAGS}, ensure_ascii=False))
    body = (render_search_box(autofocus=True)
            + f'<div class="filters"><label>都道府県 <select id="f-pref"><option value="">すべて</option>{opts}</select></label></div>'
            + f'<div class="filters">{boxes}</div>'
            + '<p id="search-status"></p><div class="grid" id="search-results"></div>'
            + '<p class="lead">SA・PAの名前・路線名・都道府県で探せます。スペースで区切ると、すべてを含むものに絞ります。'
              '設備のチェックは、上りか下りのどちらかにあれば当てはまります。</p>' + js)
    crumbs = [("トップ", ""), ("検索", "search/")]
    return list_page("検索", "SA・PAを検索", "SA・PA名・路線名・都道府県・設備で高速道路のサービスエリアを検索。", "search/", crumbs, body)


def render_about_block() -> str:
    paras = "\n".join(f"<p>{esc(x)}</p>" for x in CONFIG.get("about") or [])
    return f'<section class="about"><h2>{esc(CONFIG["site_title"])}について</h2>\n{paras}\n<p><a href="/about/">詳しく</a></p></section>'


def render_about_page(facs: list[dict]) -> str:
    paras = "".join(f"<p>{esc(x)}</p>" for x in CONFIG.get("about") or [])
    cnt = defaultdict(int)
    for f in facs:
        cnt[f["company"]] += 1
    lis = "".join(f'<li><a href="{esc(safe_http_url(c["official_url"]))}" target="_blank" rel="noopener">{esc(c["name"])}</a>'
                  f'：{esc(c["source_note"])}（{cnt.get(s, 0)}か所）</li>' for s, c in COMPANIES.items())
    extra = (f'<p>出典（各社の公式サイト）：</p><ul style="padding-left:1.2em;font-size:14px">{lis}</ul>'
             '<p>各SA・PAのページには、上り・下りそれぞれの出典ページへのリンクと、そのページを確認した日を載せています。</p>'
             '<p>阪神高速・本四高速・首都高速のPA、NEXCO以外の有料道路のSA・PAは、今は載せていません。</p>'
             '<p>当サイトは、東日本高速道路株式会社・中日本高速道路株式会社・西日本高速道路株式会社およびそのグループ会社とは'
             '関係のない、個人が運営する非公式サイトです。</p>')
    crumbs = [("トップ", ""), ("このサイトについて", "about/")]
    return list_page("このサイトについて", "このサイトについて", "SA・PAポチについて。出典・掲載している情報・非公式である旨。",
                     "about/", crumbs, f'<div class="about-body">{paras}{extra}</div>')


def generate_robots() -> str:
    lines = [f"User-agent: {bot}" for bot in AI_TRAINING_BOTS]
    lines += ["Disallow: /", "", "User-agent: *", "Allow: /", "", f"Sitemap: {site_url()}sitemap.xml", ""]
    return "\n".join(lines)


def generate_sitemap(facs: list[dict]) -> str:
    base = site_url()
    latest = max((f["checked"] for f in facs if f["checked"]), default=None)
    urls = [(base, latest), (base + "pref/", latest), (base + "search/", None), (base + "about/", None)]
    for s, _, fs in roads_of(facs):
        urls.append((f"{base}{s}/", max((f["checked"] for f in fs if f["checked"]), default=None)))
    for p in sorted({p for f in facs for p in f["prefs"]}, key=PREFS.index):
        urls.append((f"{base}pref/{PREF_SLUGS[p]}/", None))
    for f in facs:
        urls.append((base + f["path"], f["checked"]))
    body = "\n".join(f"<url><loc>{esc(u)}</loc>" + (f"<lastmod>{dt}</lastmod>" if dt else "") + "</url>" for u, dt in urls)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{body}\n</urlset>\n'


def generate_feed(facs: list[dict], today: datetime.date, now: datetime.datetime) -> dict:
    """ポチフル連携用の feed.json(feed 仕様 v1)。新しく載ったSA・PA(初回の掲載日が feed_days 日以内。初期取り込み分は除く)を
    新しい順に最大 feed_max_items 件。画像なし。brand に運営会社名。"""
    days = int(CONFIG.get("feed_days", 7))
    out = []
    for f in sorted(facs, key=lambda x: x["first_seen"], reverse=True):
        if f["initial"]:
            continue
        try:
            fs = datetime.date.fromisoformat(f["first_seen"])
        except ValueError:
            continue
        if not 0 <= (today - fs).days <= days:
            continue
        out.append({"id": f"sapa:{f['key']}", "title": f"{f['name']}（{f['road']}）", "url": site_url() + f["path"],
                    "date": fs.isoformat(), "note": "掲載", "brand": COMPANIES[f["company"]]["name"], "source": "sapa",
                    "source_name": CONFIG["site_title"], "icon": None})
    return {"version": 1, "site": "sapa", "site_name": CONFIG["site_title"], "site_url": site_url(),
            "generated": now.isoformat(timespec="seconds"), "items": out[:int(CONFIG.get("feed_max_items", 20))]}


# ---------------------------------------------------------------------------
# 書き出し
# ---------------------------------------------------------------------------

def write(path: Path, text: str) -> None:
    atomic_write_text(path, text)


def generate(data_dir: Path, docs_dir: Path, today: datetime.date, now: datetime.datetime | None = None) -> dict:
    global DOCS
    DOCS = Path(docs_dir)
    now = now or datetime.datetime.now(JST)
    COMPANIES.clear()
    for mod in load_companies():
        COMPANIES[mod.COMPANY["slug"]] = dict(mod.COMPANY)
    stores = load_all(Path(data_dir))
    slugs = load_json(Path(data_dir) / "slugs.json", {})
    facs = build_facilities(stores, slugs)
    DOCS.mkdir(parents=True, exist_ok=True)
    rs = roads_of(facs)
    bad = [s for s, _, _ in rs if s in RESERVED]
    if bad:
        raise SystemExit(f"路線の slug が予約語と重なっています: {bad}")

    write(DOCS / "index.html", render_top(facs))
    valid_dirs = set()
    for slug, name, fs in rs:
        write(DOCS / slug / "index.html", render_road_page(slug, name, fs))
        valid_dirs.add(slug)
        for f in fs:
            write(DOCS / f["path"] / "index.html", render_facility(f, fs))
    write(DOCS / "pref" / "index.html", render_pref_index(facs))
    by_pref = defaultdict(list)
    for f in facs:
        for p in f["prefs"]:
            by_pref[p].append(f)
    for p, fs in by_pref.items():
        write(DOCS / "pref" / PREF_SLUGS[p] / "index.html", render_pref_page(p, fs))
    write(DOCS / "search" / "index.html", render_search_page(facs))
    write(DOCS / "about" / "index.html", render_about_page(facs))

    # データから消えた施設・路線のページを片付ける
    stale = 0
    valid_fac = {f["path"].rstrip("/") for f in facs}
    for d in DOCS.iterdir():
        if not d.is_dir() or d.name in RESERVED:
            continue
        if d.name not in valid_dirs:
            shutil.rmtree(d)
            stale += 1
            continue
        for sub in d.iterdir():
            if sub.is_dir() and f"{d.name}/{sub.name}" not in valid_fac:
                shutil.rmtree(sub)
                stale += 1
    pref_dir = DOCS / "pref"
    for sub in pref_dir.iterdir():
        if sub.is_dir() and sub.name not in {PREF_SLUGS[p] for p in by_pref}:
            shutil.rmtree(sub)
            stale += 1

    write(DOCS / "search-index.json", json.dumps(build_search_index(facs), ensure_ascii=False, separators=(",", ":")))
    write(DOCS / "sitemap.xml", generate_sitemap(facs))
    write(DOCS / "robots.txt", generate_robots())
    write(DOCS / "feed.json", json.dumps(generate_feed(facs, today, now), ensure_ascii=False, indent=1) + "\n")
    write(DOCS / "CNAME", site_url().replace("https://", "").strip("/") + "\n")
    write(DOCS / ".nojekyll", "")
    return {"facilities": len(facs), "roads": len(rs), "prefs": len(by_pref), "stale_removed": stale}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="SA・PAポチの静的サイト生成")
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--docs-dir", default=str(ROOT / "docs"))
    ap.add_argument("--today", help="今日の日付(YYYY-MM-DD。テスト・ローカル確認用)")
    args = ap.parse_args(argv)
    today = datetime.date.fromisoformat(args.today) if args.today else datetime.datetime.now(JST).date()
    r = generate(Path(args.data_dir), Path(args.docs_dir), today)
    print(f"generated: {r['facilities']} facility pages, {r['roads']} road pages, {r['prefs']} pref pages, "
          "top/search/about, sitemap.xml, search-index.json, feed.json"
          + (f" / removed {r['stale_removed']} stale pages" if r["stale_removed"] else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
