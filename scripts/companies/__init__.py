"""会社ごとのパーサー。各モジュールは COMPANY(会社マスタ)・list_pages(get)・parse_detail(html, page) を持つ。

list_pages(get) は上り・下り別の「ページ」の一覧を返す。1件は次のキーを持つ dict:
  page_id        会社の中で一意(公式のIDから作る)
  facility_key   上り・下りをまとめた「施設」のキー(全社で一意。e…/c…/w…)
  road, road_number, name(方向を外した名前), official_name(公式表記のまま), dir(up/down/none), dir_label
  detail_url     事実を読む個別ページ(巡回で取る)
  source_url     出典として画面にリンクするページ
  list           一覧から読めた事実(台数・設備の有無)。無ければ {}
parse_detail(html, page) は個別ページから事実だけを取り出した dict を返す。読めなければ ValueError。
"""

FLAG_KEYS = ("restaurant", "foodcourt", "cafe", "takeout", "shop", "convenience", "gs", "ev", "shower", "bath", "hotel",
             "laundry", "dogrun", "baby", "atm", "wifi", "general_access", "highway_oasis", "smart_ic", "aed")

PARKING_KEYS = ("large", "small", "shared", "motorcycle", "trailer", "disabled_large", "disabled_small")
TOILET_KEYS = ("men_stall", "men_urinal", "women", "accessible")

GS_BRANDS = ("ENEOS", "エネオス", "出光", "apollostation", "アポロステーション", "コスモ", "COSMO", "シェル", "Shell", "キグナス",
             "JA-SS", "太陽石油", "SOLATO", "ソラト", "三菱商事エネルギー", "伊藤忠エネクス", "宇佐美")


def gs_brand(text: str) -> str | None:
    """文字列からGSの銘柄を探す(知っている銘柄名のどれかがあればそれを返す)。"""
    from common import nfkc
    t = nfkc(text or "")
    for b in GS_BRANDS:
        if nfkc(b).lower() in t.lower():
            return {"エネオス": "ENEOS", "アポロステーション": "apollostation", "COSMO": "コスモ", "Shell": "シェル",
                    "ソラト": "SOLATO"}.get(b, b)
    return None


def empty_detail() -> dict:
    return {"address": None, "pref": None, "reading": None,
            "parking": {k: None for k in PARKING_KEYS}, "small_includes_shared": False,
            "toilets": {k: None for k in TOILET_KEYS},
            "gs": None, "ev_ports": None, "shops": [], "flags": {}}
