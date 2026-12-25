"""SA・PAポチの共通部品(HTMLのテキスト化・数字・営業時間の取り出し・かな→ローマ字・都道府県)。

ここにあるのは「公式ページの文字列から事実(数字・時刻・有無)だけを取り出す」ための関数。
説明文をそのまま保存するための関数は置かない(全社のサイトポリシーが転載を禁止しているため)。
"""

from __future__ import annotations

import html
import re
import unicodedata

PREFS = ("北海道", "青森県", "岩手県", "宮城県", "秋田県", "山形県", "福島県", "茨城県", "栃木県", "群馬県", "埼玉県",
         "千葉県", "東京都", "神奈川県", "新潟県", "富山県", "石川県", "福井県", "山梨県", "長野県", "岐阜県", "静岡県",
         "愛知県", "三重県", "滋賀県", "京都府", "大阪府", "兵庫県", "奈良県", "和歌山県", "鳥取県", "島根県", "岡山県",
         "広島県", "山口県", "徳島県", "香川県", "愛媛県", "高知県", "福岡県", "佐賀県", "長崎県", "熊本県", "大分県",
         "宮崎県", "鹿児島県", "沖縄県")

PREF_SLUGS = dict(zip(PREFS, (
    "hokkaido", "aomori", "iwate", "miyagi", "akita", "yamagata", "fukushima", "ibaraki", "tochigi", "gunma", "saitama",
    "chiba", "tokyo", "kanagawa", "niigata", "toyama", "ishikawa", "fukui", "yamanashi", "nagano", "gifu", "shizuoka",
    "aichi", "mie", "shiga", "kyoto", "osaka", "hyogo", "nara", "wakayama", "tottori", "shimane", "okayama",
    "hiroshima", "yamaguchi", "tokushima", "kagawa", "ehime", "kochi", "fukuoka", "saga", "nagasaki", "kumamoto", "oita",
    "miyazaki", "kagoshima", "okinawa")))


def nfkc(s: str | None) -> str:
    """全角英数・記号を半角に(ＳＡ→SA、１２３→123)。カタカナはそのまま。"""
    return unicodedata.normalize("NFKC", s or "")


def strip_tags(fragment: str) -> str:
    """HTML断片を1行ずつのテキストに。<br>・ブロック要素は改行、script/style/svg/コメントは捨てる。"""
    t = re.sub(r"(?is)<!--.*?-->", "", fragment or "")
    t = re.sub(r"(?is)<(script|style|svg|noscript)\b.*?</\1>", "", t)
    t = re.sub(r"(?i)<br\s*/?>", "\n", t)
    t = re.sub(r"(?i)</?(p|div|li|dt|dd|tr|h[1-6]|ul|dl|table)\b[^>]*>", "\n", t)
    t = re.sub(r"<[^>]+>", "", t)
    t = html.unescape(t).replace("\xa0", " ").replace("　", " ")
    lines = [re.sub(r"[ \t]+", " ", x).strip() for x in t.split("\n")]
    return "\n".join(x for x in lines if x)


def one_line(fragment: str) -> str:
    return re.sub(r"\s+", " ", strip_tags(fragment).replace("\n", " ")).strip()


def to_int(s) -> int | None:
    if s is None:
        return None
    m = re.search(r"\d[\d,]*", nfkc(str(s)))
    return int(m.group(0).replace(",", "")) if m else None


# ---------------------------------------------------------------------------
# 営業時間
# ---------------------------------------------------------------------------

_DAY = r"(平日|土日祝日?|土日祝|土日|土曜日?|日曜日?|日祝日?|休日|祝日|月[〜~～-]金|月曜?[〜~～-]金曜?)"
_TIME = r"(\d{1,2})[:：](\d{2})"
_RANGE_RE = re.compile(rf"(?:{_DAY}\s*[:：]?\s*)?{_TIME}\s*[~～〜\-－–―ー]\s*(?:翌\s*)?{_TIME}")
_24H_RE = re.compile(r"24\s*時間")


def extract_hours(text: str | None) -> str | None:
    """文字列から営業時間だけを取り出して正規化する(「7:00〜20:00」「24時間」「平日 9:00〜20:00 / 土日祝 9:00〜21:00」)。
    時間が書かれていなければ None。前後の説明文は捨てる。"""
    t = nfkc(text or "").replace("：", ":")
    parts = []
    for m in _RANGE_RE.finditer(t):
        day, h1, m1, h2, m2 = m.groups()
        seg = f"{int(h1)}:{m1}〜{int(h2)}:{m2}"
        if day:
            seg = f"{day} {seg}"
        if seg not in parts:
            parts.append(seg)
        if len(parts) >= 4:
            break
    if not parts and _24H_RE.search(t):
        return "24時間"
    if parts and _24H_RE.search(t) and not any("24時間" in p for p in parts):
        # 「24時間(一部は7:00〜22:00)」のような混在は、時刻のほうだけを出すと誤解を招くので両方残す
        if t.find("24") < t.find(parts[0].split(" ")[-1].split(":")[0]):
            parts.insert(0, "24時間")
    return " / ".join(parts) if parts else None


# ---------------------------------------------------------------------------
# 住所・都道府県
# ---------------------------------------------------------------------------

def clean_address(s: str | None) -> str | None:
    """〒・郵便番号を落として、都道府県から始まる住所だけを返す。都道府県が見つからなければ None。"""
    t = nfkc(s or "").strip()
    t = re.sub(r"〒?\s*\d{3}-?\d{4}", "", t).strip()
    for p in PREFS:
        i = t.find(p)
        if i >= 0:
            return re.sub(r"\s+", " ", t[i:]).strip()[:80]
    return None


def pref_of(address: str | None) -> str | None:
    if not address:
        return None
    for p in PREFS:
        if address.startswith(p):
            return p
    return None


# ---------------------------------------------------------------------------
# 名前
# ---------------------------------------------------------------------------

DIR_RE = re.compile(r"\s*[（(]\s*(上り?|下り?|上下|東行き?|西行き?|南行き?|北行き?|内回り?|外回り?)\s*[)）]\s*")


def facility_kind(name: str) -> str:
    n = nfkc(name)
    if "SA" in n or "サービスエリア" in n or "EXPASA" in n:
        return "SA"
    if "HO" in n.upper() and "ハイウェイオアシス" in n:
        return "HO"
    return "PA"


def base_name(name: str) -> str:
    """「蓮田ＳＡ(上)」「淡河PA（上）」「西湘（下）PA」→「蓮田SA」「淡河PA」「西湘PA」。"""
    n = nfkc(name).strip()
    n = DIR_RE.sub("", n)
    n = n.replace("パーキングエリア", "PA").replace("サービスエリア", "SA")
    return re.sub(r"\s+", "", n)


# ---------------------------------------------------------------------------
# かな → ローマ字(ヘボン式・長音は書かない。URL の slug 用)
# ---------------------------------------------------------------------------

_KANA = {
    "きゃ": "kya", "きゅ": "kyu", "きょ": "kyo", "しゃ": "sha", "しゅ": "shu", "しょ": "sho", "ちゃ": "cha", "ちゅ": "chu",
    "ちょ": "cho", "にゃ": "nya", "にゅ": "nyu", "にょ": "nyo", "ひゃ": "hya", "ひゅ": "hyu", "ひょ": "hyo", "みゃ": "mya",
    "みゅ": "myu", "みょ": "myo", "りゃ": "rya", "りゅ": "ryu", "りょ": "ryo", "ぎゃ": "gya", "ぎゅ": "gyu", "ぎょ": "gyo",
    "じゃ": "ja", "じゅ": "ju", "じょ": "jo", "ぢゃ": "ja", "ぢゅ": "ju", "ぢょ": "jo", "びゃ": "bya", "びゅ": "byu",
    "びょ": "byo", "ぴゃ": "pya", "ぴゅ": "pyu", "ぴょ": "pyo", "しぇ": "she", "じぇ": "je", "ちぇ": "che", "てぃ": "ti",
    "でぃ": "di", "ふぁ": "fa", "ふぃ": "fi", "ふぇ": "fe", "ふぉ": "fo", "うぃ": "wi", "うぇ": "we", "ゔぁ": "va",
    "あ": "a", "い": "i", "う": "u", "え": "e", "お": "o", "か": "ka", "き": "ki", "く": "ku", "け": "ke", "こ": "ko",
    "さ": "sa", "し": "shi", "す": "su", "せ": "se", "そ": "so", "た": "ta", "ち": "chi", "つ": "tsu", "て": "te", "と": "to",
    "な": "na", "に": "ni", "ぬ": "nu", "ね": "ne", "の": "no", "は": "ha", "ひ": "hi", "ふ": "fu", "へ": "he", "ほ": "ho",
    "ま": "ma", "み": "mi", "む": "mu", "め": "me", "も": "mo", "や": "ya", "ゆ": "yu", "よ": "yo", "ら": "ra", "り": "ri",
    "る": "ru", "れ": "re", "ろ": "ro", "わ": "wa", "ゐ": "i", "ゑ": "e", "を": "o", "ん": "n", "が": "ga", "ぎ": "gi",
    "ぐ": "gu", "げ": "ge", "ご": "go", "ざ": "za", "じ": "ji", "ず": "zu", "ぜ": "ze", "ぞ": "zo", "だ": "da", "ぢ": "ji",
    "づ": "zu", "で": "de", "ど": "do", "ば": "ba", "び": "bi", "ぶ": "bu", "べ": "be", "ぼ": "bo", "ぱ": "pa", "ぴ": "pi",
    "ぷ": "pu", "ぺ": "pe", "ぽ": "po", "ゔ": "vu", "ぁ": "a", "ぃ": "i", "ぅ": "u", "ぇ": "e", "ぉ": "o", "ゃ": "ya",
    "ゅ": "yu", "ょ": "yo", "ゎ": "wa",
}


def kata_to_hira(s: str) -> str:
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in s)


def romaji(kana: str | None) -> str:
    """ひらがな・カタカナをローマ字に。かな以外(漢字・記号)は捨てる。長音記号は書かない。"""
    s = kata_to_hira(nfkc(kana or "")).replace("ー", "")
    out, i = [], 0
    while i < len(s):
        two, one = s[i:i + 2], s[i]
        if one == "っ":
            nxt = s[i + 1:i + 3]
            r = _KANA.get(nxt) or _KANA.get(s[i + 1:i + 2]) or ""
            if r:
                out.append("t" if r.startswith("ch") else r[0])
            i += 1
            continue
        if two in _KANA:
            out.append(_KANA[two])
            i += 2
            continue
        if one in _KANA:
            r = _KANA[one]
            if one == "ん" and i + 1 < len(s) and (_KANA.get(s[i + 1:i + 3]) or _KANA.get(s[i + 1], "")).startswith(
                    ("a", "i", "u", "e", "o", "y")):
                r = "n-"
            out.append(r)
        elif re.match(r"[a-z0-9]", one, re.I):
            out.append(one.lower())
        i += 1
    r = "".join(out)
    # 長音はヘボン式(旅券式)にならって書かない: おう→o、うう→u(はにゅう → hanyu、ほっかいどう → hokkaido)
    r = r.replace("ou", "o").replace("uu", "u")
    return re.sub(r"-+", "-", r).strip("-")


_TIME_LINE_RE = re.compile(r"\d{1,2}\s*[:：]\s*\d{2}|\d{1,2}\s*時\s*[〜~～-]\s*\d{1,2}\s*時|24\s*時間|定休|休業|休止|営業時間外")
_CLOCK_RE = re.compile(r"\d{1,2}\s*[:：]\s*\d{2}")
_TEL_RE = re.compile(r"(TEL|Tel|tel|電話)\s*[:：]?\s*[\d-]{6,}|\d{2,4}-\d{2,4}-\d{3,4}")


def hours_text(text: str | None, limit: int = 120) -> str | None:
    """営業時間の記載(時刻・24時間・定休などを含む行)だけを、公式の表記のまま1行にまとめる。
    電話番号は落とす。時刻の書かれていない説明の行は捨てる。何も無ければ None。
    例: 「【平日】11:00～21:00（LO20:30）\\n【土日祝】7:00～22:00\\nTEL:048-…」→「【平日】11:00〜21:00(LO20:30) / 【土日祝】7:00〜22:00」"""
    out = []
    for line in nfkc(text or "").replace("～", "〜").replace("~", "〜").split("\n"):
        line = _TEL_RE.sub("", line).strip(" 　/,、")
        line = re.sub(r"\s+", " ", line)
        if not line or not _TIME_LINE_RE.search(line):
            continue
        # 文章の行(「。」を含む)は、時刻(7:00 など)が書かれた営業時間の告知だけ残す。
        # 「…24時間お買い求めいただけます。」「…営業を休止いたします。」のような説明文は載せない
        if "。" in line and not _CLOCK_RE.search(line):
            continue
        if line not in out:
            out.append(line)
    if not out:
        return None
    s = " / ".join(out)
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"
