#!/usr/bin/env python3
"""過去分の一括取得(初期データ作成用。日次の巡回では使わない)。

REST の全ページを id の昇順で取り、生のJSONを --raw-dir(リポジトリの外)にページごとに保存する。
生のJSONには公式の説明文が含まれるため、リポジトリには入れない。取り込みは crawl.py --import-raw で行う。

- リクエストの間隔は --interval 秒(既定7秒。6秒以上を守る)。
- 401・403・429・チャレンジ画面が出たら即停止する(取得済みのページはそのまま残る)。
- 既に保存済みのページは取り直さない(途中で止まっても続きから再開できる)。
"""

from __future__ import annotations

import argparse
import datetime
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fetch import BlockedError, fetch_json  # noqa: E402
from fileio import atomic_write_text  # noqa: E402

API = "https://www.daiso-sangyo.co.jp/wp-json/wp/v2/item"
FIELDS = "id,date,modified,link,title,content"


def page_url(page: int, per_page: int) -> str:
    return f"{API}?per_page={per_page}&page={page}&orderby=id&order=asc&_fields={FIELDS}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="ダイソー「話題の新商品」の過去分を取得する(初期データ用)")
    ap.add_argument("--raw-dir", required=True, help="生JSONの保存先(リポジトリの外)")
    ap.add_argument("--per-page", type=int, default=100)
    ap.add_argument("--interval", type=float, default=7.0)
    ap.add_argument("--user-agent", default="PochiSurvey/1.0 (+https://netaful.jp/)")
    ap.add_argument("--max-pages", type=int, default=40, help="安全上限")
    args = ap.parse_args(argv)
    if args.interval < 6:
        ap.error("--interval は6秒以上")
    raw = Path(args.raw_dir)
    raw.mkdir(parents=True, exist_ok=True)
    log = raw / "access.log"

    def note(msg: str) -> None:
        line = f"{datetime.datetime.now().isoformat(timespec='seconds')} {msg}"
        print(line, flush=True)
        with log.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    total_pages = None
    page = 1
    requests = 0
    while page <= args.max_pages and (total_pages is None or page <= total_pages):
        out = raw / f"page-{page:03d}.json"
        if out.exists() and total_pages is not None:
            page += 1
            continue
        url = page_url(page, args.per_page)
        if requests:
            time.sleep(args.interval)
        requests += 1
        try:
            data, headers = fetch_json(url, user_agent=args.user_agent, retries=0)
        except BlockedError as e:
            note(f"STOP blocked status={e.status} {url}")
            return 2
        except Exception as e:  # noqa: BLE001
            note(f"STOP error {type(e).__name__}: {e} {url}")
            return 1
        total_pages = int(headers.get("x-wp-totalpages") or 0) or total_pages
        note(f"200 page={page} items={len(data)} total={headers.get('x-wp-total')} pages={total_pages} {url}")
        atomic_write_text(out, json.dumps(data, ensure_ascii=False))
        page += 1
    note(f"done requests={requests}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
