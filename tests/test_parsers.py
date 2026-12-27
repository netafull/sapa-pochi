"""各社パーサーと共通部品のテスト(保存ページ tests/fixtures を使う。ネットワークなし)。"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import common  # noqa: E402
import roads  # noqa: E402
from companies import central, east, west  # noqa: E402

F = ROOT / "tests" / "fixtures"


def read(name):
    return (F / name).read_text(encoding="utf-8")


class CommonTest(unittest.TestCase):
    def test_hours_text_keeps_official_lines_and_drops_tel(self):
        t = "【平日】11:00～21:00（LO20:30）\n【土日祝】7:00～22:00\nTEL:048-768-6411"
        self.assertEqual(common.hours_text(t), "【平日】11:00〜21:00(LO20:30) / 【土日祝】7:00〜22:00")

    def test_hours_text_drops_description_lines(self):
        self.assertEqual(common.hours_text("24時間営業\n男3室、女1室 300円/10分"), "24時間営業")
        self.assertIsNone(common.hours_text("キャッシュレス決済については、市中店舗と同様です"))
        self.assertIsNone(common.hours_text(""))
        self.assertEqual(common.hours_text("出光興産&西日本宇佐美\n【7時〜22時】"), "【7時〜22時】")
        # 時刻のない文章の行は「24時間」「休止」を含んでも説明文として捨てる
        self.assertEqual(common.hours_text("9:00〜13:00\nコーヒーなどを販売しています。自動販売機でも24時間お買い求めいただけます。"),
                         "9:00〜13:00")
        self.assertIsNone(common.hours_text("地下タンク更新工事に伴い、以下の期間にて営業を休止いたします。"))
        # 時刻のある告知は事実として残す
        self.assertEqual(common.hours_text("7:00〜21:00\n※令和10年3月31日までの期間は7:00〜22:00の時間帯で営業しております。"),
                         "7:00〜21:00 / ※令和10年3月31日までの期間は7:00〜22:00の時間帯で営業しております。")

    def test_hours_text_limit(self):
        s = common.hours_text("9:00〜18:00 " + "あ" * 200)
        self.assertLessEqual(len(s), 120)
        self.assertTrue(s.endswith("…"))

    def test_romaji(self):
        self.assertEqual(common.romaji("やたべひがし"), "yatabehigashi")
        self.assertEqual(common.romaji("エビナ"), "ebina")
        self.assertEqual(common.romaji("はにゅう"), "hanyu")
        self.assertEqual(common.romaji("おうご"), "ogo")
        self.assertEqual(common.romaji("ほっかいどう"), "hokkaido")
        self.assertEqual(common.romaji("きっちゃ"), "kitcha")
        self.assertEqual(common.romaji("つがにしかた"), "tsuganishikata")
        self.assertEqual(common.romaji("しんよう"), "shin-yo")

    def test_base_name(self):
        self.assertEqual(common.base_name("蓮田ＳＡ(上)"), "蓮田SA")
        self.assertEqual(common.base_name("淡河PA（上）"), "淡河PA")
        self.assertEqual(common.base_name("西湘（下）PA"), "西湘PA")
        self.assertEqual(common.base_name("狭山ＰＡ(内回り)"), "狭山PA")
        self.assertEqual(common.base_name("淡河パーキングエリア"), "淡河PA")

    def test_clean_address(self):
        self.assertEqual(common.clean_address("〒305-0076 茨城県つくば市新牧田263-2"), "茨城県つくば市新牧田263-2")
        self.assertIsNone(common.clean_address("住所不明"))
        self.assertEqual(common.pref_of("北海道札幌市"), "北海道")

    def test_roads(self):
        self.assertEqual(roads.split_number("E2A 中国自動車道"), ("E2A", "中国自動車道"))
        self.assertEqual(roads.road_slug("E2A 中国自動車道"), "chugoku")
        self.assertEqual(roads.road_slug("東名高速道路"), "tomei")
        self.assertEqual(len(set(roads.ROAD_SLUGS.values())), len(roads.ROAD_SLUGS))  # slug の重複なし
        self.assertTrue(roads.road_slug("未知の道路").startswith("road-"))
        self.assertEqual(roads.road_slug("未知の道路"), roads.road_slug("未知の道路"))  # 実行ごとに変わらない


class EastTest(unittest.TestCase):
    def setUp(self):
        self.pages = east.parse_list(read("east-list.html"))

    def test_list_only_east_blocks_with_icons(self):
        ids = [p["page_id"] for p in self.pages]
        self.assertIn("1400036-1", ids)
        self.assertNotIn("1010011-1", ids)  # 港北PA(中日本)は簡易表示なので取らない
        p = next(p for p in self.pages if p["page_id"] == "1040021-1")
        self.assertEqual((p["name"], p["dir"], p["dir_label"], p["road"]), ("蓮田SA", "up", "上り", "東北自動車道"))
        self.assertEqual((p["list"]["parking_large"], p["list"]["parking_small"]), (132, 354))
        self.assertTrue(p["list"]["flags"]["gs"])
        self.assertEqual(p["facility_key"], "e1040021")
        self.assertTrue(p["detail_url"].startswith("https://www.driveplaza.com/sapa/1040/1040021/1/shisetsu_service.html"))

    def test_list_direction_labels(self):
        p = next(p for p in self.pages if p["page_id"] == "1461040-1")
        self.assertIn(p["dir_label"], ("西行き", "東行き"))
        self.assertEqual(p["name"], "波志江PA")

    def test_detail(self):
        p = next(p for p in self.pages if p["page_id"] == "1400036-1")
        d = east.parse_detail(read("east-1400036-1.html"), p)
        self.assertEqual(d["address"], "茨城県つくば市新牧田263-2")
        self.assertEqual(d["pref"], "茨城県")
        self.assertEqual(d["reading"], "やたべひがし")
        self.assertEqual((d["parking"]["large"], d["parking"]["small"], d["parking"]["disabled_small"]), (33, 56, 2))
        self.assertEqual(d["toilets"], {"men_stall": 6, "men_urinal": 9, "women": 25, "accessible": 1})
        self.assertIn({"cat": "軽食・カフェ・レストラン", "name": "フードコート", "hours": "7:30〜19:30"}, d["shops"])
        self.assertTrue(d["flags"]["general_access"])  # ウォークインゲート
        self.assertFalse(d["flags"]["gs"])
        self.assertIsNone(d["gs"])

    def test_fallback_top_page(self):
        p = next(p for p in self.pages if p["page_id"] == "1400036-1")
        d = east.parse_detail(read("east-1400036-1-top.html"), p)
        self.assertEqual(d["parking"]["large"], 33)
        self.assertEqual(east.fallback_url(p), "https://www.driveplaza.com/sapa/1400/1400036/1/")

    def test_custom_design_page(self):
        # 大型SA・PA(Pasar蓮田・守谷・三芳・幕張など)の独自デザインのページ。欄の class が違う
        p = {"page_id": "213A041-1", "list": {"flags": {}}}
        d = east.parse_detail(read("east-213A041-1-custom.html"), p)
        self.assertEqual(d["address"], "千葉県千葉市花見川区幕張町2-2621")
        self.assertEqual(d["pref"], "千葉県")
        self.assertEqual((d["parking"]["large"], d["parking"]["small"]), (54, 238))
        self.assertEqual((d["parking"]["disabled_large"], d["parking"]["disabled_small"]), (1, 3))
        self.assertEqual(d["toilets"], {"men_stall": 24, "men_urinal": 19, "women": 19, "accessible": 1})

    def test_unreadable_raises(self):
        with self.assertRaises(ValueError):
            east.parse_detail("<html><body>メンテナンス中</body></html>", self.pages[0])

    def test_gs_brand_drops_self_service(self):
        # 「セルフサービス方式」は給油方式で銘柄ではない(30文字で途切れた「セルフサービス」も外す)
        cases = {
            "ENEOS セルフサービス方式": "ENEOS",
            "apollostation／宇佐美 セルフサービス方式": "apollostation/宇佐美",
            "出光興産(シェル)/エネクスフリート セルフサービス方式": "出光興産(シェル)/エネクスフリート",
            "apollostation/エネクスフリート セルフサービス": "apollostation/エネクスフリート",
            "apollostation/宇佐美": "apollostation/宇佐美",
            "ENEOS/ENEOSウイング": "ENEOS/ENEOSウイング",
        }
        for src, want in cases.items():
            self.assertEqual(east.gs_brand_text(src), want, src)
        # 保存ページの施設案内の先頭に、給油の欄(公式の形)を差し込んで読む
        gs_sec = ('<h3 class="ttl-facility"><img src="icon_shisetsu_green_03.png">給油</h3>'
                  '<h4 class="facilityName">ENEOS/宇佐美 セルフサービス方式</h4><p>24時間</p>')
        html = read("east-1400036-1.html").replace('<div class="box-information">',
                                                    '<div class="box-information">' + gs_sec, 1)
        p = next(p for p in self.pages if p["page_id"] == "1400036-1")
        d = east.parse_detail(html, p)
        self.assertEqual(d["gs"]["brand"], "ENEOS/宇佐美")


class CentralTest(unittest.TestCase):
    def setUp(self):
        self.pages = central.parse_list(read("central-list.html"))

    def test_list(self):
        p = next(p for p in self.pages if p["page_id"] == "9")
        self.assertEqual((p["name"], p["road"], p["dir"], p["facility_key"]), ("海老名SA", "東名高速道路", "up", "c9"))
        self.assertEqual(next(p for p in self.pages if p["page_id"] == "10")["facility_key"], "c9")
        self.assertEqual(len({p["page_id"] for p in self.pages}), len(self.pages))
        self.assertGreater(len(self.pages), 190)

    def test_missing_areas_and_name_result(self):
        missing = central.missing_areas(read("central-list.html"))
        self.assertIn(("厚木PA", "圏央道"), missing)
        res = central.parse_name_result(read("central-nameresult-atsugi.html"), "厚木PA", "圏央道")
        self.assertEqual([(p["page_id"], p["dir_label"]) for p in res], [("203", "外回り"), ("204", "内回り")])
        self.assertEqual({p["facility_key"] for p in res}, {"c203"})

    def test_detail(self):
        p = next(p for p in self.pages if p["page_id"] == "9")
        d = central.parse_detail(read("central-guide-9.html"), p)
        self.assertEqual(d["address"], "神奈川県海老名市")
        self.assertEqual((d["parking"]["large"], d["parking"]["small"]), (142, 449))
        self.assertTrue(d["small_includes_shared"])
        self.assertEqual((d["parking"]["disabled_large"], d["parking"]["disabled_small"]), (1, 6))
        self.assertEqual(d["toilets"], {"men_stall": 35, "men_urinal": 59, "women": 105, "accessible": 5})
        self.assertEqual(d["gs"], {"brand": "ENEOS", "hours": "24時間"})
        self.assertEqual(d["ev_ports"], 8)
        self.assertTrue(d["flags"]["general_access"])  # ぷらっとパーク
        self.assertEqual((d["dir_label"], d["direction_to"]), ("上り", "東京方面"))
        self.assertEqual(d["reading"], "エビナ")
        fc = next(s for s in d["shops"] if s["name"] == "フードコート")
        self.assertEqual(fc["count"], 5)


class WestTest(unittest.TestCase):
    def setUp(self):
        self.pages = west.parse_list(read("west-list.json"))

    def test_list_pairs(self):
        a = next(p for p in self.pages if p["page_id"] == "10010")
        b = next(p for p in self.pages if p["page_id"] == "10020")
        self.assertEqual(a["facility_key"], b["facility_key"])
        self.assertEqual(a["facility_key"], "w10010")
        self.assertEqual((a["road"], a["road_number"], a["name"]), ("山陽自動車道", "E2", "淡河PA"))
        self.assertEqual(a["direction_to"], "大阪方面")
        self.assertTrue(a["detail_url"].startswith("https://www.w-holdings.co.jp/sapa/10010/facility/"))
        for p in self.pages:
            self.assertNotIn("w-nexco.co.jp", p["detail_url"] + p["source_url"])

    def test_detail(self):
        p = next(p for p in self.pages if p["page_id"] == "10010")
        d = west.parse_detail(read("west-10010-facility.html"), p)
        self.assertEqual(d["address"], "兵庫県神戸市北区淡河町神田869-1")
        self.assertEqual(d["parking"], {"large": 137, "small": 60, "shared": 0, "motorcycle": 4, "trailer": 4,
                                        "disabled_large": 0, "disabled_small": 2})
        self.assertEqual(d["toilets"], {"men_stall": 9, "men_urinal": 26, "women": 37, "accessible": 1})
        self.assertEqual(d["ev_ports"], 1)
        self.assertTrue(d["flags"]["shower"])
        self.assertEqual(d["image_key"], "ougo")
        shop = next(s for s in d["shops"] if "マネキダイニング" in s["name"])
        self.assertEqual(shop["hours"], "7:00〜20:00")
        shower = next(s for s in d["shops"] if s["name"] == "コインシャワー")
        self.assertEqual(shower["hours"], "24時間営業")  # 料金などの説明の行は入れない

    def test_gs_brand_and_hours_from_subtitle(self):
        # 宝塚北SA(01070)の「給油・給電」欄の形。銘柄・時間は小見出し、給油方式の説明は載せない
        html_text = read("west-10010-facility.html").replace(
            '<h2 class="ttl-heading-04">',
            '<h2 class="ttl-heading-04"><span class="ttl-heading-04__text">給油・給電</span></h2>'
            '<p class="box-icon-facility__title ttl-heading-06">ガスステーション</p>\n'
            '<p class="box-icon-facility__subtitle">ENEOS&amp;西日本フリート\n【24時間営業】</p>\n'
            '<p class="box-icon-facility__text">普通車：セルフ給油、大型車：スタッフ給油</p>\n'
            '<h2 class="ttl-heading-04">', 1)
        p = next(p for p in self.pages if p["page_id"] == "10010")
        d = west.parse_detail(html_text, p)
        self.assertEqual(d["gs"], {"brand": "ENEOS", "hours": "【24時間営業】"})
        self.assertTrue(d["flags"]["gs"])

    def test_bad_json_shape(self):
        with self.assertRaises(ValueError):
            west.parse_list('{"items": []}')


if __name__ == "__main__":
    unittest.main()
