#!/usr/bin/env python3
"""SA・PAポチの巡回エンジン。NEXCO東日本・中日本・西日本の公式サイトから、SA・PAの事実(台数・設備・時間)を取る。

データは data/sapa/<会社>.json に「上り・下り別のページ」単位で持つ(画面では施設＝上下まとめて1ページ)。

モード(--mode):
  list    週1想定。各社の一覧(東日本の全国検索・中日本の路線図・西日本のJSON)を取り、差分を見る。
          新しく出てきたページ・一覧の数字(台数・設備)が変わったページ・まだ個別を読んでいないページだけ、
          個別ページを会社ごとに crawl.list_detail_cap 件まで取る(残りは次回)。
  detail  月1想定。一覧を取ったうえで、個別ページを読んでから crawl.refresh_days 日以上たったページを
          会社ごとに crawl.detail_cap 件まで読み直す(全件で東日本約333・中日本約210・西日本約310)。

歯止め(会社ごと。当たったらその会社のデータを1件も書き換えずに失敗):
  ・一覧が0件、または会社ごとの min_entries 未満
  ・一覧の件数が前回の drop_ratio(0.8)未満に減った
  ・個別ページを10件以上読んだうちで、読めなかった割合が max_unreadable_ratio(0.3)を超えた
  個別ページ1件が読めない・前回あった台数が消えた → そのページだけ前回の値を残す(警告)。
  一覧から消えたページは消さずに missing_since を付け、画面からは外す(一覧に戻れば元に戻る)。

取得の決まり:
  ・同じホストへの間隔は crawl.request_interval_seconds(下限8秒をコードで固定)。会社ごとにホストが違うので、3社は並行して進める。
  ・UA は config.json の crawl.user_agent だけ。偽装UAは使わない。robots.txt をホストごとに確認する。
  ・401・403・429・チャレンジ画面が出たら、その会社は即停止(回避しない・別経路を試さない)。それまでに読めた個別ページは保存する。
    robots.txt 自体が401・403・429のときも止める。
  ・www.w-nexco.co.jp(西日本の本体サイト)には一切アクセスしない(2026-12-25 の下調べで robots.txt が403。オーナー指示)。

重複起動対策: 同じモードの前回の成功から crawl.min_hours_between_runs 時間たっていなければ何もせずに終わる(--force で無視)。
Cloud Scheduler の二重発火・手動の重ね打ちで公式サイトへのリクエストが倍にならないようにするため。

ほかのオプション:
  --offline DIR   保存ページで回す(ネットワークなし)。各社の FIXTURE_MAP、無ければ cache_name(url) のファイル名で探す
  --save-raw DIR  取った応答を DIR に保存する(初期取り込みでパーサーを手元で直すため。git には入れない)
  --only a,b      会社を絞る(east,central,west)
  --initial       件数の上限を外す(初期取り込み用。再実行は所有者の確認を取る)
"""

from __future__ import annotations

import argparse
import datetime
import importlib
import json
import re
import sys
import threading
import time
import urllib.parse
import urllib.robotparser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from common import facility_kind, romaji  # noqa: E402
from fetch import BlockedError, NotFoundError, default_fetcher  # noqa: E402
from fileio import atomic_write_text  # noqa: E402
from roads import road_slug  # noqa: E402

CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
JST = datetime.timezone(datetime.timedelta(hours=9))
MIN_INTERVAL = 8.0
COMPANY_SLUGS = ("east", "central", "west")
FORBIDDEN_HOSTS = ("w-nexco.co.jp",)
PAGE_ID_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z_-]{0,40}$")


def crawl_cfg() -> dict:
    return CONFIG.get("crawl", {})


def user_agent() -> str:
    return crawl_cfg().get("user_agent") or "SapaPochi/1.0 (+https://sapa.netaful.jp/)"


def load_companies(only: list[str] | None = None):
    mods = [importlib.import_module(f"companies.{s}") for s in COMPANY_SLUGS if not only or s in only]
    return sorted(mods, key=lambda m: m.COMPANY["order"])


class CrawlAbort(Exception):
    """歯止めに当たった。その会社のデータは書き換えない。"""


class RobotsDisallowedError(Exception):
    pass


class ForbiddenHostError(Exception):
    pass


def cache_name(url: str) -> str:
    """URL → 保存ファイル名(--save-raw / --offline 共通)。"""
    s = re.sub(r"^https?://", "", url)
    return re.sub(r"[^A-Za-z0-9.-]+", "_", s).strip("_")[:180]


class Getter:
    """会社ごとに get(url)->str を作る。同じホストへの間隔・robots.txt(ホストごとに1回)・禁止ホストをここで守る。"""

    def __init__(self, fetcher=None, sleep=time.sleep, monotonic=time.monotonic, save_raw: Path | None = None,
                 log=None, resume_dir: Path | None = None, known_404: set[str] | None = None):
        self.fetcher = fetcher or default_fetcher()
        self.sleep, self.monotonic = sleep, monotonic
        self.last: dict[str, float] = {}
        self.counts: dict[str, int] = {}
        self.reused: dict[str, int] = {}
        self.robots: dict[str, urllib.robotparser.RobotFileParser] = {}
        self.blocked_hosts: dict[str, str] = {}
        self.save_raw = Path(save_raw) if save_raw else None
        # 途中で止まった初期取り込みの再開用: 保存済みの応答と、前回404だったURLはネットワークに出さない
        self.resume_dir = Path(resume_dir) if resume_dir else None
        self.known_404 = set(known_404 or ())
        self.log = log
        self.lock = threading.Lock()

    def _reuse(self, slug: str, url: str) -> str | None:
        if self.resume_dir and (self.resume_dir / cache_name(url)).exists():
            with self.lock:
                self.reused[slug] = self.reused.get(slug, 0) + 1
            return (self.resume_dir / cache_name(url)).read_text(encoding="utf-8")
        if url in self.known_404:
            with self.lock:
                self.reused[slug] = self.reused.get(slug, 0) + 1
            raise NotFoundError(f"前回の取得で404(再取得しない): {url}")
        return None

    def _request(self, slug: str, url: str) -> str:
        host = urllib.parse.urlsplit(url).netloc
        if any(host == h or host.endswith("." + h) for h in FORBIDDEN_HOSTS):
            raise ForbiddenHostError(f"アクセスしない決まりのホストです: {host}")
        reused = self._reuse(slug, url)
        if reused is not None:
            return reused
        if host in self.blocked_hosts:
            raise BlockedError(f"このホスト({host})は今回ブロックされたためアクセスしません: {self.blocked_hosts[host]}")
        interval = max(float(crawl_cfg().get("request_interval_seconds", 8)), MIN_INTERVAL)
        last = self.last.get(host)
        if last is not None:
            wait = interval - (self.monotonic() - last)
            if wait > 0:
                self.sleep(wait)
        with self.lock:
            self.counts[slug] = self.counts.get(slug, 0) + 1
        status = "ok"
        try:
            text = self.fetcher(url, user_agent())
            if self.save_raw:
                atomic_write_text(self.save_raw / cache_name(url), text)
            return text
        except BlockedError as e:
            self.blocked_hosts[host] = f"{slug}: {e}"
            status = f"blocked {e}"
            raise
        except NotFoundError:
            status = "404"
            raise
        except Exception as e:
            status = f"error {type(e).__name__}"
            raise
        finally:
            self.last[host] = self.monotonic()
            if self.log:
                self.log(f"{datetime.datetime.now(JST).isoformat(timespec='seconds')} {slug} {status} {url}")

    def _robots(self, slug: str, url: str) -> urllib.robotparser.RobotFileParser:
        p = urllib.parse.urlsplit(url)
        base = f"{p.scheme}://{p.netloc}"
        rp = self.robots.get(base)
        if rp is None:
            text = None
            try:
                text = self._request(slug, base + "/robots.txt")
            except NotFoundError:
                pass
            # 401・403・429・チャレンジ画面は BlockedError のまま上げて止める(「全許可」とはみなさない)
            if text and re.search(r"<\s*(html|!doctype)", text[:1000], re.I):
                text = None  # robots.txt の代わりにエラーページ(HTML)を返すサイト(SAPA INFO)
            rp = urllib.robotparser.RobotFileParser()
            rp.parse((text or "User-agent: *\nAllow: /").splitlines())
            self.robots[base] = rp
        return rp

    def for_company(self, slug: str):
        def get(url: str) -> str:
            if not self._robots(slug, url).can_fetch(user_agent(), url):
                raise RobotsDisallowedError(f"robots.txt で許可されていません: {url}")
            return self._request(slug, url)
        return get


class OfflineGetter:
    """ネットワークに触れない取得器。FIXTURE_MAP({URL: ファイル名})か cache_name(url) のファイルを dir から読む。"""

    def __init__(self, fixtures_dir, mods):
        self.dir = Path(fixtures_dir)
        self.maps = {m.COMPANY["slug"]: dict(getattr(m, "FIXTURE_MAP", {}) or {}) for m in mods}
        self.counts: dict[str, int] = {}
        self.blocked_hosts: dict[str, str] = {}

    def for_company(self, slug: str):
        def get(url: str) -> str:
            self.counts[slug] = self.counts.get(slug, 0) + 1
            for name in (self.maps.get(slug, {}).get(url), cache_name(url)):
                if name and (self.dir / name).exists():
                    return (self.dir / name).read_text(encoding="utf-8")
            raise NotFoundError(f"オフライン: 保存ページが無いURL: {url}")
        return get


# ---------------------------------------------------------------------------
# 保存
# ---------------------------------------------------------------------------

def load_json(path: Path, default):
    """ファイルが無いときだけ既定値。あるのに読めないときは止める(黙って空にしない)。"""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return default
    return json.loads(text)


def dump_json(path: Path, data) -> None:
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n")


def company_file(data_dir: Path, slug: str) -> Path:
    return Path(data_dir) / "sapa" / f"{slug}.json"


def load_company(data_dir: Path, slug: str) -> dict:
    d = load_json(company_file(data_dir, slug), {"company": slug, "pages": {}})
    d.setdefault("pages", {})
    return d


def load_all(data_dir: Path) -> dict[str, dict]:
    return {s: load_company(data_dir, s) for s in COMPANY_SLUGS}


# ---------------------------------------------------------------------------
# 1社の巡回
# ---------------------------------------------------------------------------

LIST_KEYS = ("facility_key", "road", "road_number", "name", "official_name", "dir", "dir_label", "direction_to",
             "detail_url", "source_url", "list")


def list_sig(page: dict) -> str:
    """一覧から読める事実の指紋(変わったら個別ページを読み直す)。"""
    return json.dumps({"n": page.get("official_name"), "r": page.get("road"), "l": page.get("list")},
                      ensure_ascii=False, sort_keys=True)


def validate_list(pages: list[dict], m, prev_count: int) -> None:
    c = m.COMPANY
    if not pages:
        raise CrawlAbort("一覧が0件です(書式の変更か取得の失敗)")
    ids = [p["page_id"] for p in pages]
    bad = [i for i in ids if not PAGE_ID_RE.match(i)]
    if bad:
        raise CrawlAbort(f"ページIDの形が不正です: {bad[:3]}")
    if len(set(ids)) != len(ids):
        raise CrawlAbort("ページIDが重複しています")
    if len(pages) < int(c.get("min_entries", 1)):
        raise CrawlAbort(f"一覧の件数が少なすぎます({len(pages)}件 < {c['min_entries']}件)")
    ratio = float(crawl_cfg().get("drop_ratio", 0.8))
    if prev_count >= 10 and len(pages) < prev_count * ratio:
        raise CrawlAbort(f"一覧の件数が急に減りました(前回{prev_count}件 → {len(pages)}件)")


def has_numbers(detail: dict | None) -> bool:
    if not detail:
        return False
    p = detail.get("parking") or {}
    return p.get("large") is not None or p.get("small") is not None


def run_company(m, get, store: dict, mode: str, today: datetime.date, initial: bool = False, log=print) -> dict:
    """1社を巡回して store(load_company の戻り値)を更新した新しい dict を返す。歯止めに当たったら CrawlAbort。
    戻り値: {"store": 新しいstore, "new": [...], "changed": [...], "missing": [...], "detail_ok": n, "detail_failed": [...]}"""
    slug = m.COMPANY["slug"]
    cfg = crawl_cfg()
    old_pages = store.get("pages", {})
    pages = m.list_pages(get)
    prev_count = sum(1 for p in old_pages.values() if not p.get("missing_since"))
    validate_list(pages, m, prev_count)

    iso = today.isoformat()
    new_pages: dict[str, dict] = {}
    result = {"new": [], "changed": [], "missing": [], "returned": [], "detail_ok": 0, "detail_failed": []}
    need: list[str] = []
    for order, p in enumerate(pages):
        pid = p["page_id"]
        old = old_pages.get(pid)
        rec = dict(old) if old else {"page_id": pid, "first_seen": iso, "checked": None, "detail": None}
        sig = list_sig(p)
        for k in LIST_KEYS:
            rec[k] = p.get(k)
        rec["list_seen"] = iso
        rec["list_order"] = order
        if old and old.get("missing_since"):
            result["returned"].append(pid)
        rec["missing_since"] = None
        if not old:
            if initial:
                rec["initial"] = True  # 初期取り込み分(feed.json の「新しく載った」には出さない)
            result["new"].append(pid)
            need.append(pid)
        elif old.get("list_sig") != sig:
            result["changed"].append(pid)
            need.append(pid)
        elif not rec.get("checked"):
            need.append(pid)
        rec["list_sig"] = sig
        new_pages[pid] = rec
    for pid, old in old_pages.items():
        if pid not in new_pages:
            rec = dict(old)
            if not rec.get("missing_since"):
                rec["missing_since"] = iso
                result["missing"].append(pid)
            new_pages[pid] = rec

    if mode == "detail":
        refresh = int(cfg.get("refresh_days", 25))
        for pid, rec in new_pages.items():
            if rec.get("missing_since") or pid in need:
                continue
            ch = rec.get("checked")
            if not ch or (today - datetime.date.fromisoformat(ch)).days >= refresh:
                need.append(pid)
        cap = int(cfg.get("detail_cap", 400))
    else:
        cap = int(cfg.get("list_detail_cap", 40))
    if initial:
        cap = 10_000
    targets = need[:cap]
    if len(need) > cap:
        log(f"[{slug}] 個別ページ {len(need)}件のうち {cap}件だけ読みます(残りは次回)")

    blocked: Exception | None = None
    tried = 0
    for i, pid in enumerate(targets, 1):
        rec = new_pages[pid]
        used_fb = None
        try:
            html_text = get(rec["detail_url"])
        except BlockedError as e:
            blocked = e
            break
        except NotFoundError as e:
            fb = m.fallback_url(rec) if hasattr(m, "fallback_url") else None
            try:
                if not fb:
                    raise
                html_text = get(fb)
                used_fb = fb
            except BlockedError as e2:
                blocked = e2
                break
            except Exception:
                result["detail_failed"].append(f"{pid}: {e}")
                continue
        except RobotsDisallowedError as e:
            result["detail_failed"].append(f"{pid}: {e}")
            continue
        except Exception as e:  # 通信エラーなど。そのページだけ飛ばす
            result["detail_failed"].append(f"{pid}: {type(e).__name__}: {e}")
            continue
        tried += 1
        try:
            det = m.parse_detail(html_text, rec)
        except ValueError as e:
            result["detail_failed"].append(f"{pid}: 読み取れません: {e}")
            continue
        if has_numbers(rec.get("detail")) and not has_numbers(det):
            result["detail_failed"].append(f"{pid}: 前回あった駐車台数が読めなくなったため前回の値を残します")
            continue
        rec["detail"] = det
        rec["checked"] = iso
        if used_fb:
            rec["detail_source"] = used_fb
        else:
            rec.pop("detail_source", None)
        result["detail_ok"] += 1
        if i % 25 == 0:
            log(f"[{slug}] 個別ページ {i}/{len(targets)}")
    unreadable = len([x for x in result["detail_failed"] if "読み取れません" in x or "読めなくなった" in x])
    if tried >= 10 and unreadable / tried > float(cfg.get("max_unreadable_ratio", 0.3)):
        raise CrawlAbort(f"個別ページの読み取り失敗が多すぎます({unreadable}/{tried}件)。書式が変わった可能性")
    result["pending"] = max(0, len(need) - len(targets))
    result["store"] = {"company": slug, "name": m.COMPANY["name"], "updated": iso, "pages": new_pages}
    result["blocked"] = str(blocked) if blocked else None
    return result


# ---------------------------------------------------------------------------
# URL(slug)の割り当て。一度付けた URL は変えない(data/slugs.json)
# ---------------------------------------------------------------------------

def facility_groups(stores: dict[str, dict]) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = {}
    for st in stores.values():
        for rec in st.get("pages", {}).values():
            groups.setdefault(rec["facility_key"], []).append(rec)
    return groups


def assign_slugs(stores: dict[str, dict], slugs: dict[str, str]) -> dict[str, str]:
    """facility_key → "路線slug/施設slug"。既にあるものは変えない。読み(ふりがな)が無い施設は西日本の配置図の
    ファイル名(ougo など)、それも無ければ施設キーから作る。"""
    out = dict(slugs)
    used = set(out.values())
    for key, recs in sorted(facility_groups(stores).items()):
        if key in out:
            continue
        recs = sorted(recs, key=lambda r: r["page_id"])
        dets = [r.get("detail") or {} for r in recs]
        reading = next((d.get("reading") for d in dets if d.get("reading")), None)
        stem = romaji(reading) if reading else ""
        if not stem:
            stem = next((d.get("image_key") for d in dets if d.get("image_key")), "") or ""
        if not stem:
            if not any(dets):
                continue  # 個別ページを読むまで決めない
            stem = key.lower()
        kind = facility_kind(recs[0].get("official_name") or recs[0].get("name") or "").lower()
        stem = re.sub(r"[^a-z0-9-]+", "", stem.lower()) or key.lower()
        path = f"{road_slug(recs[0]['road'])}/{stem}-{kind}"
        cand, n = path, 2
        while cand in used:
            cand = f"{path}-{n}"
            n += 1
        out[key] = cand
        used.add(cand)
    return out


# ---------------------------------------------------------------------------
# 全体
# ---------------------------------------------------------------------------

def run(data_dir: Path, mode: str, getter, mods, today: datetime.date, initial: bool = False, force: bool = False,
        now: datetime.datetime | None = None, parallel: bool = True, log=print) -> dict:
    data_dir = Path(data_dir)
    now = now or datetime.datetime.now(JST)
    status = load_json(data_dir / "status.json", {})
    runs = status.setdefault("runs", {})
    min_h = float((crawl_cfg().get("min_hours_between_runs") or {}).get(mode, 0))
    last = runs.get(mode)
    if last and not force and min_h > 0:
        elapsed = (now - datetime.datetime.fromisoformat(last)).total_seconds() / 3600
        if 0 <= elapsed < min_h:
            msg = f"前回の {mode} 実行({last})から {elapsed:.1f} 時間しかたっていないため、重複起動とみなして何もしません"
            log(msg)
            summary = {"mode": mode, "skipped": msg, "companies": {}}
            atomic_write_text(data_dir / "run_summary.json", json.dumps(summary, ensure_ascii=False, indent=1) + "\n")
            return summary

    results: dict[str, dict] = {}

    def one(m):
        slug = m.COMPANY["slug"]
        store = load_company(data_dir, slug)
        try:
            r = run_company(m, getter.for_company(slug), store, mode, today, initial=initial, log=log)
        except BlockedError as e:
            results[slug] = {"status": "blocked", "error": str(e)}
            return
        except CrawlAbort as e:
            results[slug] = {"status": "aborted", "error": str(e)}
            return
        except Exception as e:  # 一覧の取得失敗など
            results[slug] = {"status": "error", "error": f"{type(e).__name__}: {e}"}
            return
        dump_json(company_file(data_dir, slug), r.pop("store"))
        r["status"] = "blocked" if r.get("blocked") else "ok"
        if r.get("blocked"):
            r["error"] = r["blocked"]
        results[slug] = r

    if parallel and len(mods) > 1:
        threads = [threading.Thread(target=one, args=(m,)) for m in mods]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    else:
        for m in mods:
            one(m)

    stores = load_all(data_dir)
    for m in mods:
        slug = m.COMPANY["slug"]
        st = status.setdefault("companies", {}).setdefault(slug, {})
        r = results.get(slug, {})
        if r.get("status") == "ok":
            st["fail_streak"] = 0
            st["last_ok"] = now.isoformat(timespec="seconds")
        else:
            st["fail_streak"] = int(st.get("fail_streak") or 0) + 1
            st["last_error"] = str(r.get("error") or "")[:300]
        st["active_pages"] = sum(1 for p in stores[slug]["pages"].values() if not p.get("missing_since"))
        st["last_list_count"] = st["active_pages"]
        r["fail_streak"] = st["fail_streak"]
        r["requests"] = getter.counts.get(slug, 0)
        r["reused"] = getattr(getter, "reused", {}).get(slug, 0)
    slugs = assign_slugs(stores, load_json(data_dir / "slugs.json", {}))
    dump_json(data_dir / "slugs.json", slugs)

    ok_any = any(r.get("status") == "ok" for r in results.values())
    if ok_any:
        runs[mode] = now.isoformat(timespec="seconds")
    dump_json(data_dir / "status.json", status)
    summary = {"mode": mode, "companies": results}
    atomic_write_text(data_dir / "run_summary.json", json.dumps(summary, ensure_ascii=False, indent=1) + "\n")
    return summary


def read_404_log(path: Path) -> set[str]:
    """--access-log の行「<時刻> <会社> 404 <URL>」から URL を集める。"""
    out = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) == 4 and parts[2] == "404":
            out.add(parts[3])
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="SA・PAポチの巡回")
    ap.add_argument("--mode", choices=("list", "detail"), default="list")
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--offline", help="保存ページのディレクトリ(ネットワークなし)")
    ap.add_argument("--save-raw", help="取った応答を保存するディレクトリ")
    ap.add_argument("--access-log", help="リクエストの記録を追記するファイル")
    ap.add_argument("--only", help="east,central,west のうち対象にする会社")
    ap.add_argument("--initial", action="store_true", help="件数の上限を外す(初期取り込み用)")
    ap.add_argument("--force", action="store_true", help="重複起動の判定を無視する")
    ap.add_argument("--resume-from", help="途中で止まった取り込みの再開: --save-raw で保存した応答をネットワークの代わりに使う")
    ap.add_argument("--resume-404-log", help="途中で止まった取り込みの再開: --access-log の記録で404だったURLを再取得しない")
    ap.add_argument("--today")
    args = ap.parse_args(argv)
    only = [s.strip() for s in args.only.split(",")] if args.only else None
    mods = load_companies(only)
    today = datetime.date.fromisoformat(args.today) if args.today else datetime.datetime.now(JST).date()
    log_lock = threading.Lock()

    def log(msg: str) -> None:
        with log_lock:
            print(msg, flush=True)

    access = None
    if args.access_log:
        def access(line: str) -> None:
            with log_lock:
                with open(args.access_log, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
    if args.offline:
        getter = OfflineGetter(args.offline, mods)
    else:
        known_404 = set()
        if args.resume_404_log:
            known_404 = read_404_log(Path(args.resume_404_log))
        getter = Getter(save_raw=args.save_raw, log=access, resume_dir=args.resume_from, known_404=known_404)
    s = run(Path(args.data_dir), args.mode, getter, mods, today, initial=args.initial, force=args.force, log=log)
    if s.get("skipped"):
        return 0
    failed = 0
    for slug, r in s["companies"].items():
        if r.get("status") == "ok":
            log(f"[{slug}] ok: 新規{len(r['new'])} 変化{len(r['changed'])} 消えた{len(r['missing'])} "
                f"個別OK{r['detail_ok']} 個別失敗{len(r['detail_failed'])} 残り{r.get('pending', 0)} リクエスト{r['requests']} 再利用{r.get('reused', 0)}")
            for x in r["detail_failed"][:10]:
                log(f"  [warn] {x}")
        else:
            failed += 1
            log(f"[{slug}] {r.get('status')}: {r.get('error')} (リクエスト{r.get('requests')})")
    # 全社が失敗したときだけ失敗で終わる(1社の失敗は通知の要約で知らせる)
    return 1 if failed == len(s["companies"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
