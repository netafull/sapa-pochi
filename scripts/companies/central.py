"""NEXCO中日本(SAPA INFO https://sapa.c-nexco.co.jp/)。

一覧: 路線検索ページ /search/highway の <area data-up="9" data-down="10" alt="海老名SA" data-roadname="東名高速道路">。
      1つの area = 1施設。data-up / data-down が上り・下りの sapainfoid(片方だけの施設もある)。
個別: /sapa/guide?sapainfoid=N(施設・サービス案内)。右側の概要欄に所在地(市区町村まで)・駐車台数・トイレ・障がい者用、
      本文に GS(銘柄・営業時間)・EV急速充電の口数・ぷらっとパーク(一般道から入れる駐車場)・店舗数・各設備の時間。
      店舗ごとの営業時間は別ページ(店舗情報)にあり、リクエスト数を抑えるため取っていない。
ID: page_id は sapainfoid、facility_key は「c<上りのID、無ければ下りのID>」。
"""

from __future__ import annotations

import re
import urllib.parse

from common import base_name, clean_address, extract_hours, hours_text, nfkc, one_line, pref_of, strip_tags, to_int
from companies import empty_detail, gs_brand
from fetch import NotFoundError

COMPANY = {
    "slug": "central", "name": "NEXCO中日本", "site_name": "SAPA INFO", "host": "sapa.c-nexco.co.jp",
    "official_url": "https://sapa.c-nexco.co.jp/",
    "list_url": "https://sapa.c-nexco.co.jp/search/highway",
    "source_note": "SAPA INFO（NEXCO中日本）の路線検索と各SA・PAの「施設・サービス案内」ページ",
    "min_entries": 150, "order": 2,
}

BASE = "https://sapa.c-nexco.co.jp"


def parse_list(text: str) -> list[dict]:
    pages, seen = [], set()
    for a in re.findall(r"<area\b[^>]*>", text):
        def g(k):
            m = re.search(k + r'="([^"]*)"', a)
            return m.group(1).strip() if m else ""
        alt, road, up, down = g("alt"), g("data-roadname"), g("data-up"), g("data-down")
        if not alt or not road or not (up or down):
            continue
        key = "c" + (up or down)
        if key in seen:
            continue
        seen.add(key)
        for pid, d in ((up, "up"), (down, "down")):
            if not pid or not pid.isdigit():
                continue
            pages.append({
                "page_id": pid, "facility_key": key, "road": nfkc(road), "road_number": None,
                "name": base_name(alt), "official_name": nfkc(alt), "dir": d, "dir_label": "上り" if d == "up" else "下り",
                "direction_to": None,
                "detail_url": f"{BASE}/sapa/guide?sapainfoid={pid}", "source_url": f"{BASE}/sapa/guide?sapainfoid={pid}",
                "list": {},
            })
    return pages


def missing_areas(text: str) -> list[tuple[str, str]]:
    """路線図に載っているのに sapainfoid が空の施設(東海環状道の各PA・圏央道の厚木PAなど)。(名前, 路線名)。"""
    out = []
    for a in re.findall(r"<area\b[^>]*>", text):
        def g(k):
            m = re.search(k + r'="([^"]*)"', a)
            return m.group(1).strip() if m else ""
        if g("alt") and g("data-roadname") and not g("data-up") and not g("data-down"):
            out.append((nfkc(g("alt")), nfkc(g("data-roadname"))))
    return out


def parse_name_result(text: str, name: str, road: str) -> list[dict]:
    """名称検索の結果から、同じ名前の施設の sapainfoid を拾う(方向は結果の表記「（外回り）」などのまま)。"""
    pages = []
    hits = []
    for pid, label in re.findall(r'sapainfoid=(\d+)">([^<]+)<', text):
        label = nfkc(label).strip()
        if base_name(label) == base_name(name) and pid not in [h[0] for h in hits]:
            hits.append((pid, label))
    hits.sort(key=lambda h: int(h[0]))
    if not hits:
        return []
    key = "c" + hits[0][0]
    for i, (pid, label) in enumerate(hits[:2]):
        m = re.search(r"[（(]([^）)]+)[）)]", label)
        pages.append({
            "page_id": pid, "facility_key": key, "road": road, "road_number": None, "name": base_name(name),
            "official_name": label, "dir": "up" if i == 0 else "down", "dir_label": m.group(1) if m else "",
            "direction_to": None,
            "detail_url": f"{BASE}/sapa/guide?sapainfoid={pid}", "source_url": f"{BASE}/sapa/guide?sapainfoid={pid}",
            "list": {},
        })
    return pages


def list_pages(get) -> list[dict]:
    text = get(COMPANY["list_url"])
    pages = parse_list(text)
    known = {p["page_id"] for p in pages}
    for name, road in missing_areas(text):
        word = re.sub(r"(SA|PA|スマートPA)$", "", base_name(name))
        try:
            res = get(f"{BASE}/search/NameResult?SearchWord={urllib.parse.quote(word)}")
        except NotFoundError:
            continue
        for p in parse_name_result(res, name, road):
            if p["page_id"] not in known:
                pages.append(p)
                known.add(p["page_id"])
    return pages


def _items(section_html: str):
    """見出し(h4 か表の左欄)と dl の dt/dd の組を返す。"""
    for m in re.finditer(r'(?:<h4>(.*?)</h4>|<p class="sub-box">(.*?)</p>)\s*(?:</th>\s*<td>)?\s*'
                         r'<dl class="summary-01">(.*?)</dl>', section_html, re.S):
        name = nfkc(one_line(m.group(1) if m.group(1) is not None else m.group(2)))
        pairs = [(nfkc(one_line(dt)).rstrip(":："), nfkc(strip_tags(dd)))
                 for dt, dd in re.findall(r"<dt>(.*?)</dt>\s*<dd\s*>(.*?)</dd>", m.group(3), re.S)]
        yield name, pairs


def _val(pairs, *labels) -> str:
    for k, v in pairs:
        if any(k.startswith(lab) for lab in labels):
            return v
    return ""


def parse_detail(html_text: str, page: dict) -> dict:
    out = empty_detail()
    flags = out["flags"]
    side = re.search(r'<div class="mod-box-inset sapa_summary">(.*?)<!-- /\.mod-box -->', html_text, re.S)
    if side:
        s = side.group(1)
        h = re.search(r'<h3 class="heading">(.*?)</h3>', s, re.S)
        if h:
            title = nfkc(one_line(h.group(1)))
            m = re.search(r"[（(]([^：:）)]+)[：:]([^）)]+)[）)]", title)
            if m:
                out["dir_label"] = m.group(1).strip()
                out["direction_to"] = m.group(2).strip()
            out["brand_name"] = re.sub(r"[（(].*$", "", title).strip()
        a = re.search(r'<p class="address">(.*?)</p>', s, re.S)
        out["address"] = clean_address(one_line(a.group(1))) if a else None
        out["pref"] = pref_of(out["address"])
        p = re.search(r'<p class="ico-parking">(.*?)</p>', s, re.S)
        park = nfkc(one_line(p.group(1))) if p else ""
        for key, label in (("large", "大型"), ("small", "小型"), ("shared", "兼用"), ("motorcycle", "二輪"),
                           ("trailer", "トレーラー")):
            m = re.search(label + r"\s*[:：]\s*(\d+)", park)
            if m:
                out["parking"][key] = int(m.group(1))
        out["small_includes_shared"] = "兼用を含む" in park
        t = re.search(r'<p class="ico-toilet">(.*?)</p>', s, re.S)
        toilet = nfkc(one_line(t.group(1))) if t else ""
        for key, label in (("men_stall", "男大"), ("men_urinal", "男小"), ("women", "女")):
            m = re.search(label + r"\s*[:：]\s*(\d+)", toilet)
            if m:
                out["toilets"][key] = int(m.group(1))
        dz = re.search(r'<p class="ico-disabilities">(.*?)</p>', s, re.S)
        dis = nfkc(one_line(dz.group(1))) if dz else ""
        for key, label in (("disabled_large", "駐車場大型"), ("disabled_small", "駐車場小型")):
            m = re.search(label + r"\s*[:：]\s*(\d+)", dis)
            if m:
                out["parking"][key] = int(m.group(1))
        m = re.search(r"トイレ\s*[:：]\s*(\d+)", dis)
        if m:
            out["toilets"]["accessible"] = int(m.group(1))
    ruby = re.search(r'<p class="ruby">([^<]*)</p>', html_text)
    out["reading"] = ruby.group(1).strip() if ruby else None

    panel = re.search(r'id="tab_service_guide_01">(.*)', html_text, re.S)
    body = panel.group(1) if panel else ""
    body = re.split(r'<div class="mod-box sp_rightBox|<!-- /\.ui-tab-panel', body)[0]
    sections = re.split(r'<h3 class="heading-border04"[^>]*>', body)[1:]
    for sec in sections:
        sec_name = nfkc(one_line(sec.split("</h3>", 1)[0]))
        for name, pairs in _items(sec):
            hours = hours_text(_val(pairs, "営業時間", "時間", "開閉時間"))
            if name == "ガスステーション":
                flags["gs"] = True
                brand_txt = " ".join(v for k, v in pairs if not k)
                out["gs"] = {"brand": gs_brand(brand_txt) or (brand_txt.split(" ")[0][:20] if brand_txt else None),
                             "hours": hours}
            elif name.startswith("EV急速充電"):
                flags["ev"] = True
                out["ev_ports"] = to_int(_val(pairs, "口数"))
                out["ev_hours"] = hours
            elif name.startswith("ぷらっとパーク"):
                flags["general_access"] = True
                out["general_access_hours"] = hours
            elif sec_name == "グルメ" or sec_name == "ショッピング":
                n = to_int(_val(pairs, "店舗数", "食品", "雑貨", "店舗"))
                key = {"レストラン": "restaurant", "フードコート": "foodcourt", "カフェ": "cafe", "テイクアウト": "takeout",
                       "ショッピングコーナー": "shop", "コンビニエンスストア": "convenience"}.get(name)
                if key:
                    flags[key] = True
                out["shops"].append({"cat": sec_name, "name": name[:40], "hours": hours, "count": n})
            else:
                _flag(name, sec_name, flags)
    if out["address"] is None and out["parking"]["large"] is None and out["parking"]["small"] is None:
        raise ValueError("住所も駐車台数も読めません")
    return out


def _flag(name: str, sec: str, flags: dict) -> None:
    n = name
    if "ドッグラン" in n:
        flags["dogrun"] = True
    if "シャワー" in n:
        flags["shower"] = True
    if any(w in n for w in ("入浴", "温泉", "風呂")):
        flags["bath"] = True
    if any(w in n for w in ("宿泊", "ホテル")):
        flags["hotel"] = True
    if "ランドリー" in n:
        flags["laundry"] = True
    if any(w in n for w in ("ベビー", "授乳", "おむつ")):
        flags["baby"] = True
    if "ATM" in n:
        flags["atm"] = True
    if "無線LAN" in n or "Wi-Fi" in n:
        flags["wifi"] = True
    if "AED" in n:
        flags["aed"] = True
    if "ハイウェイオアシス" in n:
        flags["highway_oasis"] = True
    if "スマートIC" in n:
        flags["smart_ic"] = True
    if "コンビニ" in n:
        flags["convenience"] = True


FIXTURE_MAP = {
    COMPANY["list_url"]: "central-list.html",
    f"{BASE}/sapa/guide?sapainfoid=9": "central-guide-9.html",
    f"{BASE}/search/NameResult?SearchWord=%E5%8E%9A%E6%9C%A8": "central-nameresult-atsugi.html",
}
