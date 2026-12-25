#!/usr/bin/env python3
"""ntfy (https://ntfy.sh/) で巡回の要約・失敗を知らせる(展覧会ポチ・ガチャポチの notify.py と同じ方針)。

  ・全社が失敗してワークフローが失敗したら毎回鳴らす(--failure)
  ・成功して、新しく出てきたSA・PA・一覧から消えたSA・PA・止まった会社・個別ページの読み取り失敗があれば要約を送る(--summary)
    会社ごとの失敗(ブロック・歯止め)はワークフローを失敗にしないので、ここで知らせる。
  ・重複起動として何もしなかった回は鳴らさない。

「今回の結果」は crawl.py が実行ごとに書く data/run_summary.json(gitには入れない)から読む。
トピック名は GitHub Secrets (NTFY_TOPIC) で管理し、リポジトリには書かない。

使い方:
  python3 scripts/notify.py --summary
  python3 scripts/notify.py --failure
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

SITE_NAME = "SA・PAポチ"
ROOT = Path(__file__).resolve().parent.parent
RUN_SUMMARY = ROOT / "data" / "run_summary.json"
NAMES = {"east": "東日本", "central": "中日本", "west": "西日本"}


def send(topic: str, title: str, message: str, click: str = "", priority: int = 0) -> None:
    payload: dict = {"topic": topic, "title": title, "message": message}
    if click:
        payload["click"] = click
    if priority:
        payload["priority"] = priority
    req = urllib.request.Request("https://ntfy.sh/", data=json.dumps(payload).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10):
        pass


def _run_click() -> str:
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    return f"{server}/{repo}/actions/runs/{run_id}" if repo and run_id else ""


def read_run_summary(path: Path | None = None) -> dict:
    try:
        data = json.loads((path or RUN_SUMMARY).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    out = {"skipped": bool(data.get("skipped")), "mode": data.get("mode"), "new": {}, "missing": {}, "detail_failed": 0,
           "pending": 0, "failed": []}
    for slug, r in (data.get("companies") or {}).items():
        if not isinstance(r, dict):
            continue
        name = NAMES.get(slug, slug)
        if r.get("status") == "ok" or (r.get("status") == "blocked" and "new" in r):
            if r.get("new"):
                out["new"][name] = len(r["new"])
            if r.get("missing"):
                out["missing"][name] = len(r["missing"])
            out["detail_failed"] += len(r.get("detail_failed") or [])
            out["pending"] += int(r.get("pending") or 0)
        if r.get("status") != "ok":
            streak = r.get("fail_streak") or 1
            out["failed"].append(f"{name}({r.get('status')}・{streak}回連続): {str(r.get('error') or '')[:80]}")
    return out


def build_message(s: dict) -> tuple[str, str] | None:
    if s["skipped"]:
        return None
    n_new, n_miss = sum(s["new"].values()), sum(s["missing"].values())
    if not (n_new or n_miss or s["failed"] or s["detail_failed"]):
        return None
    head, parts = [], []
    if n_new:
        head.append(f"新しいページ {n_new}件")
        parts.append("一覧に新しく出てきた上り・下り別ページ: " + " / ".join(f"{k} {v}件" for k, v in s["new"].items()))
    if n_miss:
        head.append(f"一覧から消えた {n_miss}件")
        parts.append("一覧から消えたページ(データは残し、画面からは外した): " + " / ".join(f"{k} {v}件" for k, v in s["missing"].items()))
    if s["detail_failed"]:
        head.append(f"個別ページ失敗 {s['detail_failed']}件")
        parts.append(f"個別ページの取得・読み取りに失敗 {s['detail_failed']}件(前回の値のまま。次回再試行)")
    if s["pending"]:
        parts.append(f"今回読みきれなかった個別ページ {s['pending']}件(次回以降)")
    if s["failed"]:
        head.append(f"止まった会社 {len(s['failed'])}")
        parts.append("止まった会社(データは前回のまま。回避せず運営者が判断): " + " / ".join(s["failed"]))
    return f"{SITE_NAME}: " + "・".join(head), f"今回の巡回({s.get('mode')})の結果。" + "　".join(parts)


def main() -> int:
    args = sys.argv[1:]
    topic = os.environ.get("NTFY_TOPIC", "")
    if not topic:
        print("NTFY_TOPIC未設定のため通知はスキップします")
        return 0
    if "--summary" in args:
        msg = build_message(read_run_summary())
        if msg is None:
            print("知らせることが無いため通知はスキップします")
            return 0
        try:
            send(topic, msg[0], msg[1], _run_click(), 4 if "止まった会社" in msg[0] else 0)
            print(f"要約を通知しました: {msg[0]}")
        except (urllib.error.URLError, OSError) as e:
            print(f"[warn] ntfy通知に失敗しました: {e}", file=sys.stderr)
        return 0
    if "--failure" in args:
        try:
            send(topic, f"{SITE_NAME}: 更新に失敗しました",
                 "巡回・サイト生成が失敗しました。サイトは前回の内容のままです。実行ログを確認してください"
                 "(ブロック・歯止めで止まった場合は回避せず運営者が判断します)。", _run_click(), 4)
            print("失敗を通知しました")
        except (urllib.error.URLError, OSError) as e:
            print(f"[warn] ntfy通知に失敗しました: {e}", file=sys.stderr)
        return 0
    print("usage: notify.py --summary|--failure", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
