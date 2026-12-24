#!/usr/bin/env python3
"""ntfy (https://ntfy.sh/) で、更新の失敗を運営者に知らせる(姉妹サイトと同じ型)。

トピック名は GitHub Secrets (NTFY_TOPIC) で管理し、リポジトリには書かない
(公開リポジトリなので、トピック名が漏れると誰でも通知を送りつけられる)。

使い方:
  python3 scripts/notify.py --failure   更新が失敗したことを知らせる

必要な環境変数:
  NTFY_TOPIC : ntfyのトピック名 (未設定なら何もしない)
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

SITE_NAME = "100均ポチ"


def send(topic: str, title: str, message: str, click: str = "") -> None:
    payload: dict = {"topic": topic, "title": title, "message": message}
    if click:
        payload["click"] = click
    req = urllib.request.Request(
        "https://ntfy.sh/",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=10):
        pass


def _run_click() -> str:
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    return f"{server}/{repo}/actions/runs/{run_id}" if repo and run_id else ""


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args != ["--failure"]:
        print("usage: notify.py --failure", file=sys.stderr)
        return 1
    topic = os.environ.get("NTFY_TOPIC", "")
    if not topic:
        print("NTFY_TOPIC未設定のため通知はスキップします")
        return 0
    try:
        send(topic, f"{SITE_NAME}: 更新に失敗しました",
             "本日の更新が失敗しました。サイトは前回の内容のままです。実行ログを確認してください。", _run_click())
        print("失敗を通知しました")
    except (urllib.error.URLError, OSError) as e:
        print(f"[warn] ntfy通知に失敗しました: {type(e).__name__}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
