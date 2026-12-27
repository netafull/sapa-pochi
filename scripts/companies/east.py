"""NEXCO東日本(ドラぷら https://www.driveplaza.com/)。

一覧: 全国一括検索 /dp/SAPAServRes?arealist=0&HIGHWAY=AA&UP=1&DOWN=1(1リクエストで全国の約875件)。
      設備アイコン(icon_shisetsu_*)があるブロックだけが東日本の施設。他社分は簡易表示で、数字が古いことがあるので使わない。
      1ブロック = 上り・下り別の1ページ。URL /sapa/<道路コード>/<施設コード>/<1|2>/ の施設コードで上下をまとめる。
個別: /sapa/<道路>/<施設>/<1|2>/shisetsu_service.html(住所・駐車場・トイレ・障がい者等用・店舗ごとの営業時間・GS・EV)。
ID: page_id は「<施設コード>-<1|2>」、facility_key は「e<施設コード>」。
"""

from __future__ import annotations

import re

from common import base_name, clean_address, extract_hours, hours_text, nfkc, one_line, pref_of, strip_tags, to_int
from companies import empty_detail, gs_brand

COMPANY = {
    "slug": "east", "name": "NEXCO東日本", "site_name": "ドラぷら", "host": "www.driveplaza.com",
    "official_url": "https://www.driveplaza.com/sapa/",
    "list_url": "https://www.driveplaza.com/dp/SAPAServRes?arealist=0&HIGHWAY=AA&UP=1&DOWN=1",
    "source_note": "ドラぷら（NEXCO東日本）のSA・PA検索と各SA・PAの「施設・サービス」ページ",
    "min_entries": 250, "order": 1,
}

# 一覧の設備アイコン番号 → フラグ
ICONS = {"01": "restaurant", "02": "shop", "03": "gs", "04": "ev", "05": "convenience_life", "06": "rest", "07": "aed",
         "08": "barrier_free", "09": "highway_service", "10": "kids", "11": "pet"}

URL_RE = re.compile(r"/sapa/(\d+[A-Z]?)/([0-9A-Z]+)/([12])/")
DIR_LABEL_RE = re.compile(r"[（(]([^()（）]+)[)）]\s*$")


def _dir(label: str, num: str) -> tuple[str, str]:
    lab = {"上": "上り", "下": "下り"}.get(label, label)
    if label in ("上", "上り"):
        return "up", lab
    if label in ("下", "下り"):
        return "down", lab
    return ("up" if num == "1" else "down"), lab


def parse_list(text: str) -> list[dict]:
    pages = []
    for block in text.split('c-roundbox has-shadow box-sapa')[1:]:
        if "icon_shisetsu_" not in block:
            continue  # 他社(簡易表示)
        a = re.search(r'<a href="([^"]+)"[^>]*>(.*?)<i class', block, re.S)
        road = re.search(r'txt-road">([^<]*)<', block)
        if not a or not road:
            continue
        url = a.group(1).replace("http://", "https://")
        m = URL_RE.search(url)
        if not m:
            continue
        road_code, code, num = m.groups()
        official = nfkc(one_line(a.group(2)))
        lm = DIR_LABEL_RE.search(official)
        d, lab = _dir(lm.group(1) if lm else "", num)
        info = re.search(r'txt-info">([^<]*)<', block)
        park = nfkc(info.group(1)) if info else ""
        large = re.search(r"大型[:：]\s*(\d+)", park)
        small = re.search(r"小型[:：]\s*(\d+)", park)
        icons = {}
        for li_cls, color, n in re.findall(r'<li( class="none")?>\s*<img src="[^"]*icon_shisetsu_(green|gray)_(\d+)\.svg', block):
            icons[ICONS.get(n, n)] = not li_cls and color == "green"
        base = url if url.endswith("/") else url + "/"
        pages.append({
            "page_id": f"{code}-{num}", "facility_key": f"e{code}", "road": nfkc(road.group(1)).strip(), "road_number": None,
            "name": base_name(official), "official_name": official, "dir": d, "dir_label": lab, "direction_to": None,
            "detail_url": base + "shisetsu_service.html", "source_url": base + "shisetsu_service.html",
            "list": {"parking_large": int(large.group(1)) if large else None,
                     "parking_small": int(small.group(1)) if small else None,
                     "flags": {"restaurant": icons.get("restaurant"), "shop": icons.get("shop"), "gs": icons.get("gs"),
                               "ev": icons.get("ev"), "aed": icons.get("aed")}},
        })
    return pages


def list_pages(get) -> list[dict]:
    return parse_list(get(COMPANY["list_url"]))


def _li_info(html_text: str) -> dict[str, str]:
    """駐車場・トイレ・障がい者等用施設の dt/dd。通常は <dl class="li-info">、大型SA(Pasar蓮田・守谷・三芳・幕張など)の
    独自デザインのページは <dl class="cont_information-park|toilet|handicap"> に分かれている。"""
    blocks = re.findall(r'<dl class="(?:li-info|cont_information-(?:park|toilet|handicap))">(.*?)</dl>', html_text, re.S)
    out = {}
    for blk in blocks:
        for dt, dd in re.findall(r"<dt>(.*?)</dt>\s*<dd>(.*?)</dd>", blk, re.S):
            out.setdefault(one_line(dt).replace(" ", ""), strip_tags(dd))
    return out


def _address(html_text: str) -> str | None:
    box = re.search(r'<div class="box-info">\s*<p>(.*?)</p>', html_text, re.S)
    if not box:  # 独自デザインのページ: <h2>施設名</h2><p>〒… 住所</p>
        box = re.search(r'</h2>\s*<p>(〒[^<]*)</p>', html_text)
    return clean_address(one_line(box.group(1))) if box else None


def parse_detail(html_text: str, page: dict) -> dict:
    out = empty_detail()
    ruby = re.search(r'<span class="txt-ruby">([^<]*)</span>', html_text)
    out["reading"] = ruby.group(1).strip() if ruby else None
    out["address"] = _address(html_text)
    out["pref"] = pref_of(out["address"])
    info = _li_info(html_text)
    park = nfkc(info.get("駐車場", ""))
    for key, label in (("large", "大型"), ("small", "小型"), ("shared", "兼用"), ("motorcycle", "二輪"),
                       ("trailer", "トレーラー")):
        m = re.search(label + r"\s*[:：]?\s*(\d+)", park)
        if m:
            out["parking"][key] = int(m.group(1))
    toilet = nfkc(info.get("トイレ", ""))
    m = re.search(r"男\s*[:：]?\s*大\s*(\d+)", toilet)
    out["toilets"]["men_stall"] = int(m.group(1)) if m else None
    m = re.search(r"小\s*(\d+)", toilet)
    out["toilets"]["men_urinal"] = int(m.group(1)) if m else None
    m = re.search(r"女\s*[:：]?\s*(\d+)", toilet)
    out["toilets"]["women"] = int(m.group(1)) if m else None
    dis = nfkc(next((v for k, v in info.items() if k.startswith("障がい者")), ""))
    for line in dis.split("\n"):
        if "駐車" in line:
            m = re.search(r"大型[:：]\s*(\d+)", line)
            if m:
                out["parking"]["disabled_large"] = int(m.group(1))
            m = re.search(r"小型[:：]\s*(\d+)", line)
            if m:
                out["parking"]["disabled_small"] = int(m.group(1))
        if "トイレ" in line and "オストメイト" not in line:
            nums = [int(x) for x in re.findall(r"[:：]\s*(\d+)", line)]
            if nums:
                out["toilets"]["accessible"] = sum(nums)

    # 施設・サービス案内(カテゴリ見出し h3 と施設名 h4、その下の p に時間・電話)
    sec = re.search(r'<div class="box-information">(.*?)(?:<!-- ↑『SAPA施設・サービス案内』|<h2|$)', html_text, re.S)
    flags = out["flags"]
    if sec:
        cat_icon, cat = None, None
        for m in re.finditer(r'<h3 class="ttl-facility">(.*?)</h3>|<h4 class="facilityName">(.*?)</h4>\s*(<p[^>]*>.*?</p>)?',
                             sec.group(1), re.S):
            if m.group(1) is not None:
                ic = re.search(r"icon_shisetsu_green_(\d+)", m.group(1))
                cat_icon = ic.group(1) if ic else None
                cat = one_line(m.group(1))
                continue
            name = nfkc(one_line(m.group(2)))
            body = nfkc(strip_tags(m.group(3) or ""))
            hours = hours_text(body)
            if cat_icon == "03" or "給油" in (cat or ""):
                # 給油の欄の最初の項目がGS(見出しが銘柄「apollostation／宇佐美」)。洗車機などの後続の項目は飛ばす
                if out["gs"] is None and (gs_brand(name) or "ガスステーション" in name or "GS" in name):
                    flags["gs"] = True
                    out["gs"] = {"brand": gs_brand_text(name) if gs_brand(name) else None, "hours": hours}
                continue
            if cat_icon == "04" or "EV" in name or "充電" in name or "給電" in name:
                flags["ev"] = True
                n = re.search(r"(\d+)\s*(口|基|台分|台)", body + " " + name)
                if n and out["ev_ports"] is None:
                    out["ev_ports"] = int(n.group(1))
                    out["ev_unit"] = n.group(2)  # 公式の単位のまま(東日本は「4台分」)
                out["ev_hours"] = out.get("ev_hours") or hours
                continue
            _flag_from_name(name, flags)
            if cat_icon in ("01", "02") or (hours and cat_icon in ("05", "06")):
                out["shops"].append({"cat": cat, "name": name[:40], "hours": hours})
    for k, v in (page.get("list") or {}).get("flags", {}).items():
        if v is not None and k not in flags:
            flags[k] = v
    if out["address"] is None and out["parking"]["large"] is None and out["parking"]["small"] is None:
        raise ValueError("住所も駐車台数も読めません")
    return out


SELF_SERVICE_RE = re.compile(r"[\s/／]*セルフ(?:サービス)?(?:方式)?(?:\s*給油)?\s*$")


def gs_brand_text(name: str) -> str | None:
    """GSの見出し(「ENEOS／宇佐美 セルフサービス方式」など)から銘柄の部分だけを返す。
    「セルフサービス方式」は給油方式で銘柄ではないので外す。30文字で切ると末尾が「セルフサービス」で
    途切れることがあるため、外してから切る。"""
    brand = SELF_SERVICE_RE.sub("", nfkc(name or "")).strip()
    return brand[:30] or None


def _flag_from_name(name: str, flags: dict) -> None:
    rules = (("restaurant", ("レストラン",)), ("foodcourt", ("フードコート", "スナックコーナー")),
             ("cafe", ("カフェ", "コーヒー")), ("shop", ("ショッピング", "売店", "お土産")),
             ("convenience", ("コンビニ", "セブン", "ローソン", "ファミリーマート", "ミニストップ", "デイリーヤマザキ", "NEWDAYS")),
             ("shower", ("シャワー",)), ("bath", ("入浴", "温泉", "風呂")), ("hotel", ("宿泊", "ホテル", "仮眠")),
             ("laundry", ("ランドリー",)), ("dogrun", ("ドッグラン",)), ("baby", ("ベビー", "授乳")),
             ("atm", ("ATM", "キャッシュコーナー")), ("wifi", ("Wi-Fi", "WiFi", "無線LAN")),
             ("general_access", ("ウォークインゲート", "一般道")), ("highway_oasis", ("ハイウェイオアシス",)),
             ("smart_ic", ("スマートIC", "スマートインター")), ("aed", ("AED",)))
    for key, words in rules:
        if any(w in name for w in words):
            flags[key] = True


FIXTURE_MAP = {
    COMPANY["list_url"]: "east-list.html",
    "https://www.driveplaza.com/sapa/1400/1400036/1/shisetsu_service.html": "east-1400036-1.html",
    # 施設・サービスページが404のときの代わり(テストでは 1400036-2 を404にして、上りのトップページで代用する)
    "https://www.driveplaza.com/sapa/1400/1400036/2/": "east-1400036-1-top.html",
}


def fallback_url(page: dict) -> str:
    """「施設・サービス」ページが404のSA・PA(蓮田SA上りなど)は、SA・PAのトップページ(住所・駐車場・トイレはある)を読む。"""
    return page["detail_url"].replace("shisetsu_service.html", "")
