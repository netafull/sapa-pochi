"""巡回エンジンのテスト(取得の決まり・歯止め・重複起動・URLの割り当て)。ネットワークなし。"""

import datetime
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import crawl  # noqa: E402
from companies import central, east, west  # noqa: E402
from fetch import BlockedError, NotFoundError  # noqa: E402

F = ROOT / "tests" / "fixtures"
TODAY = datetime.date(2026, 12, 25)
NOW = datetime.datetime(2026, 12, 25, 6, 10, tzinfo=crawl.JST)


def small_min(mod, n=1):
    return mock.patch.dict(mod.COMPANY, {"min_entries": n})


class FakeClock:
    def __init__(self):
        self.t = 0.0
        self.sleeps = []

    def monotonic(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


class GetterTest(unittest.TestCase):
    def test_interval_floor_8_seconds_per_host(self):
        clock = FakeClock()
        calls = []
        g = crawl.Getter(fetcher=lambda u, ua: calls.append(u) or "ok", sleep=clock.sleep, monotonic=clock.monotonic)
        with mock.patch.dict(crawl.CONFIG["crawl"], {"request_interval_seconds": 1}):
            get = g.for_company("east")
            get("https://www.driveplaza.com/a")
            get("https://www.driveplaza.com/b")
        # robots.txt → a → b の3回。2回目以降は8秒(下限)待つ
        self.assertEqual(len(calls), 3)
        self.assertEqual(clock.sleeps, [8.0, 8.0])

    def test_forbidden_host_never_requested(self):
        calls = []
        g = crawl.Getter(fetcher=lambda u, ua: calls.append(u) or "", sleep=lambda s: None)
        with self.assertRaises(crawl.ForbiddenHostError):
            g.for_company("west")("https://www.w-nexco.co.jp/robots.txt")
        with self.assertRaises(crawl.ForbiddenHostError):
            g._request("west", "https://w-nexco.co.jp/sapa/")
        self.assertEqual(calls, [])

    def test_blocked_host_stops_further_requests(self):
        calls = []

        def fetcher(u, ua):
            calls.append(u)
            if u.endswith("/robots.txt"):
                raise NotFoundError("404")
            raise BlockedError("HTTP 429", status=429)
        g = crawl.Getter(fetcher=fetcher, sleep=lambda s: None)
        get = g.for_company("east")
        with self.assertRaises(BlockedError):
            get("https://www.driveplaza.com/a")
        with self.assertRaises(BlockedError):
            get("https://www.driveplaza.com/b")
        self.assertEqual(len(calls), 2)  # robots.txt と a だけ。b は送らない

    def test_robots_403_blocks(self):
        def fetcher(u, ua):
            raise BlockedError("HTTP 403", status=403)
        g = crawl.Getter(fetcher=fetcher, sleep=lambda s: None)
        with self.assertRaises(BlockedError):
            g.for_company("east")("https://www.driveplaza.com/a")

    def test_robots_html_error_page_is_ignored_and_disallow_respected(self):
        g = crawl.Getter(fetcher=lambda u, ua: "<!DOCTYPE html><html>error</html>" if u.endswith("robots.txt") else "x",
                         sleep=lambda s: None)
        self.assertEqual(g.for_company("central")("https://sapa.c-nexco.co.jp/a"), "x")
        g2 = crawl.Getter(fetcher=lambda u, ua: "User-agent: *\nDisallow: /private" if u.endswith("robots.txt") else "x",
                          sleep=lambda s: None)
        with self.assertRaises(crawl.RobotsDisallowedError):
            g2.for_company("east")("https://www.driveplaza.com/private/x")

    def test_user_agent_is_honest(self):
        seen = []
        g = crawl.Getter(fetcher=lambda u, ua: seen.append(ua) or "", sleep=lambda s: None)
        g.for_company("east")("https://www.driveplaza.com/a")
        self.assertTrue(all(ua.startswith("SapaPochi/") for ua in seen))


class ResumeTest(unittest.TestCase):
    def test_resume_uses_saved_and_known_404_without_network(self):
        clock = FakeClock()
        calls = []
        with tempfile.TemporaryDirectory() as d:
            saved = "https://www.driveplaza.com/sapa/1/2/1/shisetsu_service.html"
            gone = "https://www.driveplaza.com/sapa/1/2/2/shisetsu_service.html"
            (Path(d) / crawl.cache_name(saved)).write_text("saved body", encoding="utf-8")
            g = crawl.Getter(fetcher=lambda u, ua: calls.append(u) or "live", sleep=clock.sleep,
                             monotonic=clock.monotonic, resume_dir=d,
                             known_404={gone, "https://www.driveplaza.com/robots.txt"})
            get = g.for_company("east")
            self.assertEqual(get(saved), "saved body")
            with self.assertRaises(NotFoundError):
                get(gone)
            self.assertEqual(calls, [])  # robots.txt も前回404なので出ない
            self.assertEqual(get("https://www.driveplaza.com/new"), "live")
        self.assertEqual(calls, ["https://www.driveplaza.com/new"])
        self.assertEqual(g.counts["east"], 1)
        self.assertEqual(g.reused["east"], 3)
        self.assertEqual(clock.sleeps, [])  # 再利用分は間隔の計算に入らない

    def test_resume_still_refuses_forbidden_host(self):
        with tempfile.TemporaryDirectory() as d:
            url = "https://www.w-nexco.co.jp/robots.txt"
            (Path(d) / crawl.cache_name(url)).write_text("x", encoding="utf-8")
            g = crawl.Getter(fetcher=lambda u, ua: "", sleep=lambda s: None, resume_dir=d)
            with self.assertRaises(crawl.ForbiddenHostError):
                g._request("west", url)

    def test_read_404_log(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.log"
            p.write_text("2026-12-25T14:53:40+09:00 east 404 https://x/a\n"
                         "2026-12-25T14:53:41+09:00 east ok https://x/b\n"
                         "2026-12-25 14:50:51 central /search/name\n", encoding="utf-8")
            self.assertEqual(crawl.read_404_log(p), {"https://x/a"})


class RunCompanyTest(unittest.TestCase):
    def offline(self, mods):
        return crawl.OfflineGetter(F, mods)

    def test_east_new_pages_and_fallback(self):
        g = self.offline([east])
        with small_min(east):
            r = crawl.run_company(east, g.for_company("east"), {"pages": {}}, "list", TODAY, log=lambda m: None)
        pages = r["store"]["pages"]
        self.assertEqual(len(r["new"]), 6)
        self.assertEqual(pages["1400036-1"]["detail"]["address"], "茨城県つくば市新牧田263-2")
        self.assertEqual(pages["1400036-1"]["checked"], "2026-12-25")
        # 1400036-2 は施設・サービスページが無い(404)ので、トップページで代用して出典もそちらにする
        self.assertEqual(pages["1400036-2"]["detail_source"], "https://www.driveplaza.com/sapa/1400/1400036/2/")
        self.assertIsNone(pages["1040021-1"]["detail"])  # 保存ページが無いものは未取得のまま
        self.assertTrue(any("1040021-1" in x for x in r["detail_failed"]))

    def test_zero_entries_aborts(self):
        with self.assertRaises(crawl.CrawlAbort):
            crawl.run_company(east, lambda u: "<html></html>", {"pages": {}}, "list", TODAY, log=lambda m: None)

    def test_min_entries_aborts(self):
        g = self.offline([east])
        with self.assertRaises(crawl.CrawlAbort):  # 本番の min_entries(250) は fixture の6件より多い
            crawl.run_company(east, g.for_company("east"), {"pages": {}}, "list", TODAY, log=lambda m: None)

    def test_sharp_drop_aborts(self):
        g = self.offline([east])
        old = {"pages": {f"X{i}-1": {"page_id": f"X{i}-1", "facility_key": f"eX{i}"} for i in range(40)}}
        with small_min(east), self.assertRaises(crawl.CrawlAbort):
            crawl.run_company(east, g.for_company("east"), old, "list", TODAY, log=lambda m: None)

    def test_unreadable_ratio_aborts(self):
        pages = west.parse_list((F / "west-list.json").read_text(encoding="utf-8"))
        text = (F / "west-list.json").read_text(encoding="utf-8")

        def get(u):
            return text if u.endswith(".json") else "<html>メンテナンス中</html>"
        with small_min(west), self.assertRaises(crawl.CrawlAbort):
            crawl.run_company(west, get, {"pages": {}}, "list", TODAY, log=lambda m: None)
        self.assertEqual(len(pages), 10)

    def test_missing_page_kept_with_marker_and_numbers_not_lost(self):
        g = self.offline([east])
        with small_min(east):
            r1 = crawl.run_company(east, g.for_company("east"), {"pages": {}}, "list", TODAY, log=lambda m: None)
            store = r1["store"]
            store["pages"]["GONE-1"] = {"page_id": "GONE-1", "facility_key": "eGONE", "checked": "2026-12-01",
                                       "detail": {"parking": {"large": 1}}}
            r2 = crawl.run_company(east, g.for_company("east"), store, "list", TODAY + datetime.timedelta(days=7),
                                   log=lambda m: None)
        self.assertEqual(r2["missing"], ["GONE-1"])
        self.assertEqual(r2["store"]["pages"]["GONE-1"]["missing_since"], "2027-01-01")
        self.assertEqual(r2["store"]["pages"]["1400036-1"]["detail"]["parking"]["large"], 33)

    def test_list_mode_only_reads_needed_details(self):
        g = self.offline([east])
        with small_min(east):
            r1 = crawl.run_company(east, g.for_company("east"), {"pages": {}}, "list", TODAY, log=lambda m: None)
            g.counts.clear()
            r2 = crawl.run_company(east, g.for_company("east"), r1["store"], "list", TODAY, log=lambda m: None)
        # 2回目は「まだ個別を読めていない」ページだけ(読めた 1400036-1/-2 は読まない)
        self.assertEqual(r2["new"], [])
        self.assertLess(g.counts["east"], 1 + 6 * 2)

    def test_detail_mode_refresh_days(self):
        g = self.offline([east])
        with small_min(east):
            r1 = crawl.run_company(east, g.for_company("east"), {"pages": {}}, "list", TODAY, log=lambda m: None)
            later = TODAY + datetime.timedelta(days=30)
            r2 = crawl.run_company(east, g.for_company("east"), r1["store"], "detail", later, log=lambda m: None)
        self.assertEqual(r2["store"]["pages"]["1400036-1"]["checked"], later.isoformat())

    def test_block_mid_details_keeps_already_read(self):
        list_text = (F / "east-list.html").read_text(encoding="utf-8")
        det = (F / "east-1400036-1.html").read_text(encoding="utf-8")
        n = {"c": 0}

        def get(u):
            if "SAPAServRes" in u:
                return list_text
            n["c"] += 1
            if n["c"] >= 3:
                raise BlockedError("HTTP 403", status=403)
            return det
        with small_min(east):
            r = crawl.run_company(east, get, {"pages": {}}, "list", TODAY, log=lambda m: None)
        self.assertTrue(r["blocked"])
        self.assertEqual(r["detail_ok"], 2)


class RunTest(unittest.TestCase):
    def test_full_offline_run_and_duplicate_dispatch(self):
        with tempfile.TemporaryDirectory() as d, small_min(east), small_min(central), small_min(west):
            mods = [east, central, west]
            s = crawl.run(Path(d), "list", crawl.OfflineGetter(F, mods), mods, TODAY, now=NOW, parallel=False,
                          log=lambda m: None)
            self.assertEqual({k: v["status"] for k, v in s["companies"].items()},
                             {"east": "ok", "central": "ok", "west": "ok"})
            slugs = json.loads((Path(d) / "slugs.json").read_text(encoding="utf-8"))
            self.assertEqual(slugs["e1400036"], "joban/yatabehigashi-pa")
            self.assertEqual(slugs["c9"], "tomei/ebina-sa")
            self.assertEqual(slugs["w10010"], "sanyo/ougo-pa")
            # central は路線図に ID の無い厚木PAを名称検索で補う
            cstore = json.loads((Path(d) / "sapa" / "central.json").read_text(encoding="utf-8"))
            self.assertIn("203", cstore["pages"])
            # 1時間後の重複起動は何もしない
            s2 = crawl.run(Path(d), "list", crawl.OfflineGetter(F, mods), mods, TODAY,
                           now=NOW + datetime.timedelta(hours=1), parallel=False, log=lambda m: None)
            self.assertIn("skipped", s2)
            # --force なら走る
            s3 = crawl.run(Path(d), "list", crawl.OfflineGetter(F, mods), mods, TODAY, force=True,
                           now=NOW + datetime.timedelta(hours=1), parallel=False, log=lambda m: None)
            self.assertNotIn("skipped", s3)
            # detail は list とは別に数える
            s4 = crawl.run(Path(d), "detail", crawl.OfflineGetter(F, mods), mods, TODAY,
                           now=NOW + datetime.timedelta(hours=2), parallel=False, log=lambda m: None)
            self.assertNotIn("skipped", s4)

    def test_failed_company_data_untouched(self):
        with tempfile.TemporaryDirectory() as d, small_min(east):
            p = Path(d) / "sapa" / "east.json"
            p.parent.mkdir(parents=True)
            p.write_text('{"company": "east", "pages": {"A-1": {"page_id": "A-1", "facility_key": "eA"}}}', encoding="utf-8")
            before = p.read_text(encoding="utf-8")

            class Empty:
                counts = {}

                def for_company(self, slug):
                    return lambda u: "<html></html>"
            s = crawl.run(Path(d), "list", Empty(), [east], TODAY, now=NOW, log=lambda m: None)
            self.assertEqual(s["companies"]["east"]["status"], "aborted")
            self.assertEqual(p.read_text(encoding="utf-8"), before)
            st = json.loads((Path(d) / "status.json").read_text(encoding="utf-8"))
            self.assertEqual(st["companies"]["east"]["fail_streak"], 1)
            self.assertNotIn("list", st.get("runs", {}))  # 失敗した回は「前回の成功」に数えない

    def test_broken_json_is_not_silently_emptied(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sapa" / "east.json"
            p.parent.mkdir(parents=True)
            p.write_text("{broken", encoding="utf-8")
            with self.assertRaises(json.JSONDecodeError):
                crawl.load_company(Path(d), "east")


class SlugTest(unittest.TestCase):
    def test_existing_slugs_kept_and_unique(self):
        stores = {"east": {"pages": {
            "A-1": {"page_id": "A-1", "facility_key": "eA", "road": "東北自動車道", "official_name": "蓮田SA(上)",
                    "detail": {"reading": "はすだ"}},
            "B-1": {"page_id": "B-1", "facility_key": "eB", "road": "東北自動車道", "official_name": "蓮田PA(上)",
                    "detail": {"reading": "はすだ"}},
            "C-1": {"page_id": "C-1", "facility_key": "eC", "road": "東北自動車道", "official_name": "X PA(上)",
                    "detail": None}}}}
        out = crawl.assign_slugs(stores, {"eA": "tohoku/old-sa"})
        self.assertEqual(out["eA"], "tohoku/old-sa")
        self.assertEqual(out["eB"], "tohoku/hasuda-pa")
        self.assertNotIn("eC", out)  # 個別ページを読むまで決めない

    def test_collision_suffix(self):
        stores = {"west": {"pages": {
            "1": {"page_id": "1", "facility_key": "w1", "road": "E2 山陽自動車道", "official_name": "A PA",
                  "detail": {"image_key": "same"}},
            "2": {"page_id": "2", "facility_key": "w2", "road": "E2 山陽自動車道", "official_name": "B PA",
                  "detail": {"image_key": "same"}}}}}
        out = crawl.assign_slugs(stores, {})
        self.assertEqual(sorted(out.values()), ["sanyo/same-pa", "sanyo/same-pa-2"])


if __name__ == "__main__":
    unittest.main()
