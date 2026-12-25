"""路線名 → URL の slug と並び順。

各社の路線名の表記を1つにまとめる(西日本の「E2A 中国自動車道」は路線番号を外して「中国自動車道」)。
表に無い路線名が来たら、生成は止めずに路線番号つきの仮 slug(road-<番号>)にし、テストで検出する。
並び順はおおむね北から南(東日本→中日本→西日本)。
"""

from __future__ import annotations

import hashlib
import re

from common import nfkc

# (路線名, slug)
ROADS: list[tuple[str, str]] = [
    ("道央自動車道", "doo"), ("札樽自動車道", "sasson"), ("道東自動車道", "doto"),
    ("東北自動車道", "tohoku"), ("八戸自動車道", "hachinohe"), ("秋田自動車道", "akita"), ("山形自動車道", "yamagata"),
    ("東北中央自動車道", "tohoku-chuo"), ("日本海東北自動車道", "nihonkai-tohoku"), ("磐越自動車道", "banetsu"),
    ("常磐自動車道", "joban"), ("北関東自動車道", "kitakanto"), ("関越自動車道", "kanetsu"), ("上信越自動車道", "joshinetsu"),
    ("東関東自動車道", "higashikanto"), ("京葉道路", "keiyo"), ("千葉東金道路", "chiba-togane"), ("館山自動車道", "tateyama"),
    ("東京湾アクアライン", "aqualine"), ("東京外環自動車道", "gaikan"), ("圏央道", "kenodo"),
    ("第三京浜道路", "daisan-keihin"), ("横浜新道", "yokohama-shindo"), ("横浜横須賀道路", "yokoyoko"),
    ("東名高速道路", "tomei"), ("新東名高速道路", "shin-tomei"), ("小田原厚木道路", "odawara-atsugi"),
    ("西湘バイパス", "seisho-bypass"), ("中央自動車道", "chuo"), ("長野自動車道", "nagano"),
    ("中部横断自動車道", "chubu-odan"), ("北陸自動車道", "hokuriku"), ("東海北陸自動車道", "tokai-hokuriku"),
    ("東海環状自動車道", "tokai-kanjo"), ("伊勢湾岸自動車道", "isewangan"), ("東名阪自動車道", "higashi-meihan"),
    ("伊勢自動車道", "ise"), ("紀勢自動車道", "kisei"), ("名神高速道路", "meishin"), ("新名神高速道路", "shin-meishin"),
    ("舞鶴若狭自動車道", "maizuru-wakasa"), ("京都縦貫自動車道", "kyoto-jukan"), ("第二京阪道路", "daini-keihan"),
    ("西名阪自動車道", "nishi-meihan"), ("近畿自動車道", "kinki"), ("阪和自動車道", "hanwa"),
    ("湯浅御坊道路", "yuasa-gobo"), ("第二神明道路", "daini-shinmei"), ("姫路バイパス", "himeji-bypass"),
    ("中国自動車道", "chugoku"), ("山陽自動車道", "sanyo"), ("岡山自動車道", "okayama"), ("米子自動車道", "yonago"),
    ("山陰自動車道", "sanin"), ("松江自動車道", "matsue"), ("浜田自動車道", "hamada"), ("広島自動車道", "hiroshima"),
    ("関門自動車道", "kanmon"), ("高松自動車道", "takamatsu"), ("徳島自動車道", "tokushima"),
    ("松山自動車道", "matsuyama"), ("高知自動車道", "kochi"), ("九州自動車道", "kyushu"),
    ("長崎自動車道", "nagasaki"), ("大分自動車道", "oita"), ("東九州自動車道", "higashi-kyushu"),
    ("宮崎自動車道", "miyazaki"), ("南九州西回り自動車道", "minami-kyushu-nishimawari"), ("沖縄自動車道", "okinawa"),
]
ROAD_SLUGS = dict(ROADS)
ROAD_ORDER = {name: i for i, (name, _) in enumerate(ROADS)}
ALIASES = {"首都圏中央連絡自動車道": "圏央道", "東京外かく環状道路": "東京外環自動車道"}

_NUM_RE = re.compile(r"^\s*([EＥ][0-9０-９]+[A-ZＡ-Ｚ]?)\s+")


def split_number(name: str) -> tuple[str | None, str]:
    """「E2A 中国自動車道」→ ("E2A", "中国自動車道")。番号が無ければ (None, 名前)。"""
    n = nfkc(name or "").strip()
    m = _NUM_RE.match(n)
    if m:
        return m.group(1), n[m.end():].strip()
    return None, n


def normalize(name: str) -> str:
    _, n = split_number(name)
    n = re.sub(r"\s+", "", n)
    return ALIASES.get(n, n)


def road_slug(name: str) -> str:
    n = normalize(name)
    if n in ROAD_SLUGS:
        return ROAD_SLUGS[n]
    num, _ = split_number(name)
    return "road-" + (num.lower() if num else hashlib.md5(n.encode("utf-8")).hexdigest()[:6])


def road_order(name: str) -> int:
    return ROAD_ORDER.get(normalize(name), 10_000)
