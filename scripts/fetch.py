#!/usr/bin/env python3
"""HTTP取得の共通部分(展覧会ポチ・キャンペーンポチの fetch.py と同じ方針)。

正直なUser-Agentで、タイムアウトとリトライ(1回まで)を入れる。ブロック(401・403・429・チャレンジ画面)は
UA偽装などの回避策に切り替えず、BlockedError として呼び出し側に伝えて止める。回避するかどうかは運営者が判断する。
"""

from __future__ import annotations

import http.client
import os
import subprocess
import time
import urllib.error
import urllib.request

TIMEOUT = 30


class BlockedError(Exception):
    """明確にブロックされたと判断できる応答。status は 401・403・429、チャレンジ画面は None。"""

    def __init__(self, message: str = "", status: int | None = None):
        super().__init__(message)
        self.status = status


class NotFoundError(Exception):
    """404・410。ページの削除・URL変更。リトライしても無駄。"""


def _looks_like_challenge(body: bytes) -> bool:
    low = body[:4000].lower()
    return any(s in low for s in (b"just a moment", b"cf-chl", b"incapsula", b"_incap_",
                                  b"request unsuccessful", b"request blocked", b"imperva"))


def _decode(body: bytes, content_type: str) -> str:
    enc = "utf-8"
    if "charset=" in content_type.lower():
        enc = content_type.lower().split("charset=")[-1].split(";")[0].strip() or "utf-8"
    try:
        return body.decode(enc)
    except (LookupError, UnicodeDecodeError):
        return body.decode("utf-8", "replace")


def fetch(url: str, user_agent: str, retries: int = 1) -> str:
    """1回リクエストし、失敗したら retries 回までやり直す。403・429 やチャレンジ画面は即 BlockedError。"""
    req = urllib.request.Request(url, headers={"User-Agent": user_agent})
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as res:
                body = res.read()
                ctype = res.headers.get("content-type", "")
            if _looks_like_challenge(body):
                raise BlockedError(f"challenge page detected: {url}")
            return _decode(body, ctype)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 429):
                raise BlockedError(f"HTTP {e.code}: {url}", status=e.code) from e
            if e.code in (404, 410):
                raise NotFoundError(f"HTTP {e.code}: {url}") from e
            last_err = e
        except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as e:
            # HTTPException は途中で切れた応答(IncompleteRead)など。1回だけやり直す
            last_err = e
        if attempt < retries:
            time.sleep(10 * (attempt + 1))
    raise last_err or RuntimeError(f"fetch failed: {url}")


def fetch_curl(url: str, user_agent: str, retries: int = 1) -> str:
    """curl で取る版(取得の決まりは fetch と同じ)。マルのVMのプロキシ経由では urllib が chunked 応答を途中で切られることが
    あるため(展覧会ポチで実証)、手元での初期取り込みに使う。環境変数 SAPA_FETCHER=curl で切り替える。"""
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            r = subprocess.run(["curl", "-sS", "-L", "--max-time", str(TIMEOUT), "-A", user_agent, "-o", "-",
                                "-w", "\n%{http_code} %{content_type}", url], capture_output=True, timeout=TIMEOUT + 15)
            if r.returncode != 0:
                raise OSError(f"curl exit {r.returncode}: {r.stderr.decode('utf-8', 'replace')[:200]}")
            body, _, tail = r.stdout.rpartition(b"\n")
            code_s, _, ctype = tail.decode("ascii", "replace").partition(" ")
            code = int(code_s or 0)
            if code in (401, 403, 429):
                raise BlockedError(f"HTTP {code}: {url}", status=code)
            if code in (404, 410):
                raise NotFoundError(f"HTTP {code}: {url}")
            if code >= 400 or code == 0:
                raise OSError(f"HTTP {code}: {url}")
            if _looks_like_challenge(body):
                raise BlockedError(f"challenge page detected: {url}")
            return _decode(body, ctype)
        except (BlockedError, NotFoundError):
            raise
        except (OSError, subprocess.TimeoutExpired, ValueError) as e:
            last_err = e
        if attempt < retries:
            time.sleep(10 * (attempt + 1))
    raise last_err or RuntimeError(f"fetch failed: {url}")


def default_fetcher():
    return fetch_curl if os.environ.get("SAPA_FETCHER") == "curl" else fetch
