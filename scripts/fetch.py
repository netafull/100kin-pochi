#!/usr/bin/env python3
"""HTTP取得の共通部分(キャンペーンポチの fetch.py と同じ方針)。

正直なUser-Agentで、タイムアウトとリトライ(1回まで)を入れる。ブロック(401・403・429・チャレンジ画面)は
UA偽装などの回避策に切り替えず、BlockedError として呼び出し側に伝えて止める。回避するかどうかは運営者が判断する。
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

# 日次巡回のUA(既存ポチの流儀: <サイト名>/1.0 (+サイトURL))。偽装UAは使わない
USER_AGENT = "HyakkinPochi/1.0 (+https://100kin.netaful.jp/)"
TIMEOUT = 30


class BlockedError(Exception):
    """明確にブロックされたと判断できる応答。status は 401・403・429、チャレンジ画面は None。"""

    def __init__(self, message: str = "", status: int | None = None):
        super().__init__(message)
        self.status = status


def _looks_like_challenge(body: bytes) -> bool:
    low = body[:4000].lower()
    return any(s in low for s in (b"just a moment", b"cf-chl", b"incapsula", b"_incap_",
                                  b"request unsuccessful", b"access denied", b"request blocked"))


def fetch_json(url: str, user_agent: str = USER_AGENT, retries: int = 1):
    """JSONを1回取得する(失敗時は retries 回までやり直す)。戻り値は (本体, ヘッダーのdict)。"""
    req = urllib.request.Request(url, headers={"User-Agent": user_agent, "Accept": "application/json"})
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as res:
                body = res.read()
                headers = {k.lower(): v for k, v in res.headers.items()}
            if _looks_like_challenge(body):
                raise BlockedError(f"challenge page detected: {url}")
            return json.loads(body.decode("utf-8")), headers
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 429):
                raise BlockedError(f"HTTP {e.code}: {url}", status=e.code) from e
            last_err = e
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as e:
            last_err = e
        if attempt < retries:
            time.sleep(10 * (attempt + 1))
    raise last_err or RuntimeError(f"fetch failed: {url}")
