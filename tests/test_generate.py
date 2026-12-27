"""サイト生成のテスト(保存ページで巡回したデータから docs/ を作って中身を確かめる)。ネットワークなし。"""

import datetime
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import crawl  # noqa: E402
import generate_site as gs  # noqa: E402
from companies import central, east, west  # noqa: E402

F = ROOT / "tests" / "fixtures"
TODAY = datetime.date(2026, 12, 25)
NOW = datetime.datetime(2026, 12, 25, 6, 10, tzinfo=crawl.JST)


class GenerateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.data = Path(cls.tmp.name) / "data"
        cls.docs = Path(cls.tmp.name) / "docs"
        mods = [east, central, west]
        with mock.patch.dict(east.COMPANY, {"min_entries": 1}), mock.patch.dict(central.COMPANY, {"min_entries": 1}), \
                mock.patch.dict(west.COMPANY, {"min_entries": 1}):
            crawl.run(cls.data, "list", crawl.OfflineGetter(F, mods), mods, TODAY, now=NOW, parallel=False,
                      log=lambda m: None)
        # GA4・広告は空にして生成する(config.json の本番の値にテストが左右されないように)
        with mock.patch.dict(gs.CONFIG, {"ga_measurement_id": "", "adsense_client_id": "", "adsense_ad_slot": ""}):
            cls.result = gs.generate(cls.data, cls.docs, TODAY, now=NOW)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def read(self, rel):
        return (self.docs / rel).read_text(encoding="utf-8")

    def test_pages_exist(self):
        for rel in ("index.html", "joban/index.html", "joban/yatabehigashi-pa/index.html", "tomei/ebina-sa/index.html",
                    "sanyo/ougo-pa/index.html", "pref/index.html", "pref/ibaraki/index.html", "pref/kanagawa/index.html",
                    "search/index.html", "about/index.html", "sitemap.xml", "robots.txt", "feed.json",
                    "search-index.json", "CNAME", ".nojekyll"):
            self.assertTrue((self.docs / rel).exists(), rel)
        self.assertEqual(self.read("CNAME").strip(), "sapa.netaful.jp")

    def test_facility_page_has_both_directions_and_sources(self):
        h = self.read("tomei/ebina-sa/index.html")
        self.assertIn("上り", h)
        self.assertIn("東京方面", h)
        self.assertIn("142", h)
        self.assertIn("ENEOS", h)
        self.assertIn("8口", h)
        self.assertIn("小型の台数は大型との兼用を含む", h)
        self.assertIn('href="https://sapa.c-nexco.co.jp/sapa/guide?sapainfoid=9"', h)
        self.assertIn("2026-12-25 確認", h)
        self.assertIn('<link rel="canonical" href="https://sapa.netaful.jp/tomei/ebina-sa/">', h)
        # 下りは個別ページ未取得(保存ページなし)→ 駐車台数は「未確認」
        self.assertIn("未確認", h)

    def test_west_facility(self):
        h = self.read("sanyo/ougo-pa/index.html")
        for s in ("兵庫県神戸市北区淡河町神田869-1", "トレーラー", "二輪", "障がい者用（小型）", "1口", "マネキダイニング",
                  "大阪方面"):
            self.assertIn(s, h)
        self.assertNotIn("w-nexco.co.jp", h)

    def test_no_official_descriptions_or_images(self):
        for rel in ("joban/yatabehigashi-pa/index.html", "tomei/ebina-sa/index.html", "sanyo/ougo-pa/index.html"):
            h = self.read(rel)
            self.assertNotIn("<img", h)
            self.assertNotIn("イチオシメニュー", h)
            self.assertNotIn("デポジット", h)
            self.assertNotIn("TEL:", h)

    def test_footer_disclosure_and_unofficial(self):
        h = self.read("index.html")
        self.assertIn("非公式サイト", h)
        self.assertNotIn("googletagmanager", h)  # GA4 未設定ならタグを出さない
        self.assertNotIn("adsbygoogle", h)
        self.assertNotIn("Cookie", h)
        self.assertIn("展覧会ポチ", h)
        self.assertIn("ガチャポチ", h)
        self.assertIn("100均ポチ", h)
        self.assertIn("https://pochi.netaful.jp/", h)
        about = self.read("about/index.html")
        self.assertIn("非公式サイト", about)
        self.assertIn("NEXCO東日本", about)

    def test_disclosure_variants(self):
        with mock.patch.dict(gs.CONFIG, {"ga_measurement_id": "G-TEST", "adsense_client_id": ""}):
            self.assertEqual(gs.disclosure_text(), "Googleアナリティクス（Cookie）を利用しています。")
        with mock.patch.dict(gs.CONFIG, {"ga_measurement_id": "G-TEST", "adsense_client_id": "ca-pub-1"}):
            self.assertEqual(gs.disclosure_text(),
                             "当サイトはGoogle AdSenseを掲載し、Googleアナリティクスを使っています。いずれもCookieを使うことがあります。")
            html = gs.page_shell("x", "d", "<p>b</p>", "x/")
            self.assertIn("G-TEST", html)
            self.assertIn("ca-pub-1", html)

    def test_road_and_pref_pages(self):
        h = self.read("joban/index.html")
        self.assertIn("谷田部東PA", h)
        self.assertIn("常磐自動車道", h)
        p = self.read("pref/ibaraki/index.html")
        self.assertIn("谷田部東PA", p)

    def test_top_lists_roads_by_company_and_search(self):
        h = self.read("index.html")
        self.assertIn("NEXCO東日本の路線", h)
        self.assertIn("NEXCO中日本の路線", h)
        self.assertIn("NEXCO西日本の路線", h)
        self.assertIn('href="/tomei/"', h)
        self.assertIn('id="search-input"', h)

    def test_search_index(self):
        idx = json.loads(self.read("search-index.json"))
        ebina = next(x for x in idx if x["u"] == "tomei/ebina-sa/")
        self.assertIn("gs", ebina["f"])
        self.assertIn("ev", ebina["f"])
        self.assertEqual(ebina["p"], ["神奈川県"])

    def test_sitemap_robots_feed(self):
        sm = self.read("sitemap.xml")
        self.assertIn("<loc>https://sapa.netaful.jp/tomei/ebina-sa/</loc>", sm)
        self.assertIn("<loc>https://sapa.netaful.jp/pref/kanagawa/</loc>", sm)
        rb = self.read("robots.txt")
        self.assertIn("User-agent: GPTBot\n", rb)
        self.assertIn("Sitemap: https://sapa.netaful.jp/sitemap.xml", rb)
        feed = json.loads(self.read("feed.json"))
        self.assertEqual((feed["version"], feed["site"]), (1, "sapa"))
        self.assertTrue(feed["items"])  # このテストのデータは初期取り込み扱いではない
        it = feed["items"][0]
        self.assertTrue(it["id"].startswith("sapa:"))
        self.assertIsNone(it["icon"])

    def test_feed_excludes_initial_import(self):
        stores = crawl.load_all(self.data)
        for st in stores.values():
            for p in st["pages"].values():
                p["initial"] = True
        gs.COMPANIES.update({m.COMPANY["slug"]: m.COMPANY for m in (east, central, west)})
        facs = gs.build_facilities(stores, json.loads((self.data / "slugs.json").read_text(encoding="utf-8")))
        self.assertEqual(gs.generate_feed(facs, TODAY, NOW)["items"], [])

    def test_missing_pages_hidden_and_stale_removed(self):
        st = json.loads((self.data / "sapa" / "central.json").read_text(encoding="utf-8"))
        for p in st["pages"].values():
            if p["facility_key"] == "c9":
                p["missing_since"] = "2026-12-25"
        with tempfile.TemporaryDirectory() as d:
            data2 = Path(d) / "data"
            import shutil
            shutil.copytree(self.data, data2)
            (data2 / "sapa" / "central.json").write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
            docs2 = Path(d) / "docs"
            shutil.copytree(self.docs, docs2)
            r = gs.generate(data2, docs2, TODAY, now=NOW)
            self.assertFalse((docs2 / "tomei" / "ebina-sa").exists())
            self.assertGreaterEqual(r["stale_removed"], 1)

    def test_all_links_internal_resolve(self):
        missing = set()
        for page in self.docs.rglob("index.html"):
            for href in re.findall(r'href="(/[^"#?\x27+ ]*)"', page.read_text(encoding="utf-8")):
                if href.startswith("/assets/"):
                    continue
                target = self.docs / href.lstrip("/")
                if not (target / "index.html").exists() and not target.is_file():
                    missing.add(href)
        self.assertEqual(missing, set())


class FixPointsTest(unittest.TestCase):
    """2026-12-27 検収指摘の3点(同名施設の区別・駐車台数の折り返し)。setUpClass は使わない。"""

    @staticmethod
    def _fac(key, name, dirs, road_slug="seisho-bypass"):
        return {"key": key, "name": name, "road_slug": road_slug,
                "sides": [{"dir_label": d, "detail": {}} for d in dirs]}

    def test_same_name_single_direction_gets_label(self):
        facs = [self._fac("c180", "西湘PA", ["上り"]), self._fac("c181", "西湘PA", ["下り"]),
                self._fac("c1", "足柄SA", ["上り", "下り"]), self._fac("x", "西湘PA", ["上り"], road_slug="other")]
        gs.disambiguate_names(facs)
        self.assertEqual([f["name"] for f in facs], ["西湘PA（上り）", "西湘PA（下り）", "足柄SA", "西湘PA"])

    def test_real_data_titles_unique(self):
        stores = gs.load_all(ROOT / "data")
        slugs = json.loads((ROOT / "data" / "slugs.json").read_text(encoding="utf-8"))
        gs.COMPANIES.clear()
        for mod in gs.load_companies():
            gs.COMPANIES[mod.COMPANY["slug"]] = dict(mod.COMPANY)
        facs = gs.build_facilities(stores, slugs)
        names = {f["key"]: f["name"] for f in facs}
        self.assertEqual((names["c180"], names["c181"]), ("西湘PA（上り）", "西湘PA（下り）"))
        self.assertEqual({f["path"] for f in facs if f["key"] in ("c180", "c181")},
                         {"seisho-bypass/seisho-pa/", "seisho-bypass/seisho-kudari-pa/"})  # URL は変えない
        titles = [(f["road_slug"], f["name"]) for f in facs]
        self.assertEqual(len(titles), len(set(titles)))

    def test_real_data_no_self_service_brand(self):
        d = json.loads((ROOT / "data" / "sapa" / "east.json").read_text(encoding="utf-8"))
        brands = [((v.get("detail") or {}).get("gs") or {}).get("brand") or "" for v in d["pages"].values()]
        self.assertFalse([b for b in brands if "セルフ" in b])

    def test_parking_cell_does_not_break_inside_item(self):
        rec = {"detail": {"parking": {"large": 61, "small": 72}}}
        self.assertEqual(gs.parking_short_html(rec),
                         '<span class="nw">大型61</span>・<span class="nw">小型72</span>')
        self.assertIn("table.list .nw { white-space: nowrap; }", Path(gs.__file__).read_text(encoding="utf-8"))
        self.assertEqual(gs.parking_short_html({"detail": {"parking": {}}}), '<span class="nw">未確認</span>')


if __name__ == "__main__":
    unittest.main()
