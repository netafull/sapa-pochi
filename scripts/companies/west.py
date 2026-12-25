"""NEXCO西日本(西日本高速道路サービス・ホールディングス https://www.w-holdings.co.jp/)。

取得するのは w-holdings.co.jp だけ。www.w-nexco.co.jp には触らない(2026-12-25 の下調べで robots.txt が403。
オーナー指示で以後アクセスしない。facility ページ内の w-nexco.co.jp へのリンクも辿らない)。
一覧: 地図検索用 JSON /sapa/json/map-search.json(1本で全件・上り下り別)。緯度経度・道路名・方面・設備フラグ約50種。
      up_line_url / down_line_url で反対車線のページと組にする。
個別: /sapa/<ID>/facility/(住所・台数(大型/小型/兼用/二輪/トレーラー/障がい者用)・トイレ・店舗ごとの営業時間・EVの口数)。
ID: page_id は JSON の id、facility_key は「w<組の小さいほうのID>」。
"""

from __future__ import annotations

import json
import re

from common import base_name, clean_address, extract_hours, hours_text, nfkc, one_line, pref_of, strip_tags, to_int
from companies import empty_detail, gs_brand
from roads import split_number

COMPANY = {
    "slug": "west", "name": "NEXCO西日本", "site_name": "西日本高速道路サービス・ホールディングス", "host": "www.w-holdings.co.jp",
    "official_url": "https://www.w-holdings.co.jp/",
    "list_url": "https://www.w-holdings.co.jp/sapa/json/map-search.json",
    "source_note": "西日本高速道路サービス・ホールディングス（NEXCO西日本グループ）のSA・PA地図検索データと各SA・PAの「サービス・営業時間」ページ",
    "min_entries": 230, "order": 3,
}
BASE = "https://www.w-holdings.co.jp"
FORBIDDEN_HOSTS = ("w-nexco.co.jp",)

FLAG_MAP = {
    "service_restaurant": "restaurant", "service_snack": "foodcourt", "service_cafe": "cafe", "service_takeout": "takeout",
    "service_shopping": "shop", "service_convenience": "convenience", "service_gas": "gs", "service_ev_charge": "ev",
    "service_coin_shower": "shower", "service_highway_hotel": "hotel", "service_coin_laundry": "laundry",
    "service_dog_run": "dogrun", "service_baby_corner": "baby", "service_atm": "atm", "service_w-nexco_wi-fi": "wifi",
    "service_welcome_gate": "general_access", "service_highway_oasis": "highway_oasis", "service_smart_ic": "smart_ic",
    "service_aed": "aed",
}

ID_FROM_URL = re.compile(r"/sapa/(\d+)/")


def parse_list(text: str) -> list[dict]:
    data = json.loads(text)
    if not isinstance(data, list):
        raise ValueError("map-search.json の形が変わりました(配列ではありません)")
    ids = {str(x.get("id")) for x in data if isinstance(x, dict)}
    pages = []
    for x in data:
        if not isinstance(x, dict) or not str(x.get("id", "")).isdigit():
            continue
        pid = str(x["id"])
        other = None
        for k in ("up_line_url", "down_line_url"):
            m = ID_FROM_URL.search(x.get(k) or "")
            if m and m.group(1) != pid and m.group(1) in ids:
                other = m.group(1)
        key = "w" + str(min(int(pid), int(other))) if other else "w" + pid
        num, road = split_number(x.get("road_name") or "")
        d = {"up": "up", "down": "down"}.get(x.get("up_down_line"), "none")
        short = nfkc(x.get("sa_pa_short") or x.get("sa_pa") or "")
        flags = {}
        for src, dst in FLAG_MAP.items():
            if isinstance(x.get(src), bool):
                flags[dst] = flags.get(dst, False) or x[src]
        if isinstance(x.get("service_snack"), bool) or isinstance(x.get("service_eat-in"), bool):
            flags["foodcourt"] = bool(x.get("service_snack")) or bool(x.get("service_eat-in"))
        url = (x.get("url") or f"{BASE}/sapa/{pid}/").replace("http://", "https://")
        if not url.startswith(BASE):
            continue
        url = url if url.endswith("/") else url + "/"
        lat, lng = x.get("latitude"), x.get("longitude")
        pages.append({
            "page_id": pid, "facility_key": key, "road": road, "road_number": num,
            "name": base_name(short or x.get("sa_pa") or ""), "official_name": nfkc(x.get("sa_pa") or short),
            "dir": d, "dir_label": {"up": "上り", "down": "下り"}.get(d, "上下共通"),
            "direction_to": nfkc(x.get("field") or "") or None,
            "detail_url": url + "facility/", "source_url": url + "facility/",
            "list": {"flags": flags, "unmanned": bool(x.get("mujin_flag")),
                     "lat": round(lat, 6) if isinstance(lat, (int, float)) else None,
                     "lng": round(lng, 6) if isinstance(lng, (int, float)) else None},
        })
    return pages


def list_pages(get) -> list[dict]:
    return parse_list(get(COMPANY["list_url"]))


def parse_detail(html_text: str, page: dict) -> dict:
    out = empty_detail()
    flags = out["flags"]
    info = {}
    for head, txt in re.findall(r'box-facility-info__list-head">(.*?)</p>\s*<p class="box-facility-info__list-text">(.*?)</p>\s*</li>',
                                html_text, re.S):
        info[one_line(head)] = nfkc(strip_tags(txt))
    out["address"] = clean_address(info.get("住所", "").replace("\n", " "))
    out["pref"] = pref_of(out["address"])
    park = info.get("パーキング", "")
    for key, label in (("large", "大型"), ("small", "小型"), ("shared", "兼用"), ("motorcycle", "二輪"),
                       ("trailer", "トレーラー"), ("disabled_large", "障がい者用大型"), ("disabled_small", "障がい者用小型")):
        m = re.search(r"【" + label + r"】\s*(\d+)", park)
        if m:
            out["parking"][key] = int(m.group(1))
    toilet = info.get("トイレ", "").replace("\n", " ")
    m = re.search(r"【男】\s*個室\s*[:：]\s*(\d+)", toilet)
    out["toilets"]["men_stall"] = int(m.group(1)) if m else None
    m = re.search(r"小のみ\s*[:：]\s*(\d+)", toilet)
    out["toilets"]["men_urinal"] = int(m.group(1)) if m else None
    m = re.search(r"【女】\s*(\d+)", toilet)
    out["toilets"]["women"] = int(m.group(1)) if m else None
    m = re.search(r"【障がい者用】\s*(\d+)", toilet)
    out["toilets"]["accessible"] = int(m.group(1)) if m else None
    img = re.search(r'/assets/([a-z]+)_[a-z]{1,2}_lomap\.', html_text)
    out["image_key"] = img.group(1) if img else None

    for sec in re.split(r'<h2 class="ttl-heading-04">', html_text)[1:]:
        sec_name = nfkc(one_line(sec.split("</h2>", 1)[0]))
        for m in re.finditer(r'<p class="box-icon-facility__title[^"]*">(.*?)</p>\s*'
                             r'(?:<p class="box-icon-facility__subtitle">(.*?)</p>\s*)?'
                             r'(?:<p class="box-icon-facility__text">.*?</p>\s*)?'
                             r'(?:<div class="box-icon-facility__shop">(.*?)</div>)?',
                             sec, re.S):
            title_lines = nfkc(strip_tags(m.group(1))).split("\n")
            name = title_lines[0]
            body = nfkc(strip_tags(m.group(3) or ""))
            hours = hours_text("\n".join(title_lines[1:]) + "\n" + body)
            if "ガスステーション" in name:
                # 銘柄と時間は小見出し(例「ENEOS&西日本フリート\n【24時間営業】」)。給油方式の説明文(__text)は載せない
                sub = nfkc(strip_tags(m.group(2) or ""))
                flags["gs"] = True
                out["gs"] = {"brand": gs_brand(" ".join(title_lines) + " " + sub + " " + body),
                             "hours": hours_text("\n".join(title_lines[1:]) + "\n" + sub + "\n" + body)}
            elif "EV" in name:
                flags["ev"] = True
                n = re.search(r"(\d+)\s*口", body)
                out["ev_ports"] = int(n.group(1)) if n else None
                out["ev_hours"] = hours
            elif sec_name in ("グルメ", "ショッピング"):
                shops = re.findall(r"『([^』]{1,40})』\s*([^『]*)", body)
                if shops:
                    for shop, rest in shops:
                        out["shops"].append({"cat": sec_name, "name": f"{name}：{shop}"[:60], "hours": hours_text(rest)})
                else:
                    out["shops"].append({"cat": sec_name, "name": name[:40], "hours": hours})
            elif sec_name.startswith("宿泊") or "シャワー" in name or "ランドリー" in name:
                if "シャワー" in name:
                    flags["shower"] = True
                if "ランドリー" in name:
                    flags["laundry"] = True
                if "ホテル" in name:
                    flags["hotel"] = True
                out["shops"].append({"cat": sec_name, "name": name[:40], "hours": hours})
    for k, v in (page.get("list") or {}).get("flags", {}).items():
        flags.setdefault(k, v)
    if out["address"] is None and out["parking"]["large"] is None and out["parking"]["small"] is None:
        raise ValueError("住所も駐車台数も読めません")
    return out


FIXTURE_MAP = {
    COMPANY["list_url"]: "west-list.json",
    f"{BASE}/sapa/10010/facility/": "west-10010-facility.html",
}
