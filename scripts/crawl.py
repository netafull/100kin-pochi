#!/usr/bin/env python3
"""ダイソー「話題の新商品」の日次巡回と、データ(data/items/<投稿ID>.json)の更新。

日次の巡回(既定):
  1. REST を掲載日の新しい順に per_page 件(既定20)取る。これで新規と、最近の投稿の修正(modified)を検知する。
  2. 週に1回(config の modified_check_weekday)だけ、修正日時の新しい順にも per_page 件取り、古い投稿の修正を拾う。
  3. 取った20件がすべて未知(取り逃しの可能性)なら、次のページを gap_pages_max まで取りに行く。
  リクエストの間隔は request_interval 秒(既定7秒)。401・403・429・チャレンジ画面は即停止して失敗にする。

歯止め(どれかに当たったらデータを1件も書き換えずに失敗(終了コード1)で止める):
  - 取得0件 / 応答がリストでない / 必須項目が欠けた投稿がある
  - 件数が min_items 未満(REST の総数が min_items 以上あるのに)
  - REST の総数(X-WP-Total)が、記録済みの件数の total_drop_ratio 未満に減った
  - 今回取った投稿のうち、価格もJANも取れなかった割合が max_parse_fail_ratio を超えた
修正で事実(価格・JAN)が全部消えた投稿は、前の事実を残して警告する(書式変更での取りこぼしで既存データを壊さないため)。

ほかのモード:
  --import-raw DIR   backfill.py が保存した生JSON(ページごと)を取り込む(初期データ作成用。ネットワークは使わない)
  --offline FILE     REST の応答を保存したJSONファイルを、取得結果の代わりに使う(テスト・手元確認用)
"""

from __future__ import annotations

import argparse
import datetime
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import daiso_parse as dp  # noqa: E402
from fetch import BlockedError, fetch_json  # noqa: E402
from fileio import atomic_write_text  # noqa: E402

JST = datetime.timezone(datetime.timedelta(hours=9))
API = "https://www.daiso-sangyo.co.jp/wp-json/wp/v2/item"
FIELDS = "id,date,modified,link,title,content"
OFFICIAL_PREFIX = "https://www.daiso-sangyo.co.jp/item/"
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))


class CrawlAbort(Exception):
    """歯止めに当たった。データは書き換えない。"""


# ---------------------------------------------------------------------------
# 保存
# ---------------------------------------------------------------------------

class Store:
    def __init__(self, data_dir: Path):
        self.dir = Path(data_dir) / "items"

    def path(self, post_id: int) -> Path:
        return self.dir / f"{int(post_id)}.json"

    def load(self, post_id: int) -> dict | None:
        p = self.path(post_id)
        if not p.exists():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            # 壊れたJSONを黙って空にしない
            raise ValueError(f"データJSONが読めません: {p} ({e})") from e

    def ids(self) -> set[int]:
        return {int(p.stem) for p in self.dir.glob("*.json")} if self.dir.is_dir() else set()

    def save(self, item: dict) -> None:
        atomic_write_text(self.path(item["id"]), json.dumps(item, ensure_ascii=False, indent=1) + "\n")


def load_all(data_dir: Path) -> list[dict]:
    store = Store(data_dir)
    return [store.load(i) for i in sorted(store.ids())]


# ---------------------------------------------------------------------------
# 1件の投稿 → 保存形式
# ---------------------------------------------------------------------------

REQUIRED = ("id", "date", "modified", "title", "content")


def validate_post(post) -> str | None:
    if not isinstance(post, dict):
        return "投稿がdictではない"
    for k in REQUIRED:
        if k not in post:
            return f"{k} が無い"
    if not isinstance(post["id"], int):
        return "id が整数ではない"
    if not isinstance(post.get("title"), dict) or not isinstance(post.get("content"), dict):
        return "title/content の形が違う"
    try:
        datetime.datetime.fromisoformat(post["date"])
        datetime.datetime.fromisoformat(post["modified"])
    except (TypeError, ValueError):
        return "日付が読めない"
    return None


def official_link(post: dict) -> str:
    link = post.get("link") or ""
    return link if link.startswith(OFFICIAL_PREFIX) else f"{OFFICIAL_PREFIX}{post['id']}"


def facts_of(post: dict) -> dict:
    """投稿から保存する事実(説明文は含めない)。"""
    parsed = dp.parse_content(post["content"].get("rendered", ""))
    title = dp.html_to_lines(post["title"].get("rendered", ""))
    return {
        "id": post["id"],
        "title": " ".join(title).strip() or f"投稿{post['id']}",
        "date": post["date"],
        "modified": post["modified"],
        "link": official_link(post),
        "has_detail": parsed["has_detail"],
        "products": parsed["products"],
        "prices": parsed["prices"],
        "jan_check_ng": parsed["jan_check_ng"],
    }


def parse_failed(facts: dict) -> bool:
    """価格もJANも取れなかった投稿(「商品詳細」欄の有無を問わない)。"""
    return not facts["prices"] and not facts["products"]


def fact_changes(old: dict, new: dict) -> list[str]:
    ch = []
    if old.get("title") != new["title"]:
        ch.append("タイトル")
    if old.get("date") != new["date"]:
        ch.append("掲載日")
    old_j = [(p["jan"], p.get("price")) for p in old.get("products", [])]
    new_j = [(p["jan"], p.get("price")) for p in new["products"]]
    if [j for j, _ in old_j] != [j for j, _ in new_j]:
        ch.append("JAN")
    if [p for _, p in old_j] != [p for _, p in new_j] or old.get("prices") != new["prices"]:
        ch.append("価格")
    if [(p["name"], p["group"]) for p in old.get("products", [])] != [(p["name"], p["group"]) for p in new["products"]]:
        ch.append("商品名")
    return ch


def merge(old: dict | None, post: dict, today: str, warnings: list[str]) -> dict | None:
    """保存済みの1件と取得した投稿をあわせる。変更が無ければ None。"""
    new = facts_of(post)
    if old is None:
        new.update({"first_seen": today, "facts_changed_on": None, "history": []})
        return new
    if old.get("modified") == new["modified"] and old.get("title") == new["title"] and old.get("date") == new["date"]:
        return None
    if parse_failed(new) and not parse_failed(old):
        warnings.append(f"{post['id']}: 修正後の本文から価格もJANも取れないため、前の事実を残しました")
        return None
    out = dict(old)
    changes = fact_changes(old, new)
    out.update(new)
    if changes:
        out["facts_changed_on"] = today
        out["history"] = list(old.get("history") or []) + [{"date": today, "changes": changes}]
    return out


# ---------------------------------------------------------------------------
# 取得
# ---------------------------------------------------------------------------

def list_url(per_page: int, page: int = 1, orderby: str = "date") -> str:
    return f"{API}?per_page={per_page}&page={page}&orderby={orderby}&order=desc&_fields={FIELDS}"


class Getter:
    """リクエストの間隔と回数の上限を守る取得係。"""

    def __init__(self, interval: float, max_requests: int, user_agent: str):
        self.interval, self.max_requests, self.user_agent = interval, max_requests, user_agent
        self.count = 0
        self._last = 0.0

    def get(self, url: str):
        if self.count >= self.max_requests:
            raise CrawlAbort(f"リクエスト上限({self.max_requests})に達しました")
        wait = self.interval - (time.monotonic() - self._last)
        if self.count and wait > 0:
            time.sleep(wait)
        self.count += 1
        try:
            return fetch_json(url, user_agent=self.user_agent)
        finally:
            self._last = time.monotonic()


def check_batch(posts, total: int | None, known: int, cfg: dict) -> None:
    if not isinstance(posts, list):
        raise CrawlAbort("応答がリストではありません")
    if not posts:
        raise CrawlAbort("取得0件")
    for p in posts:
        err = validate_post(p)
        if err:
            raise CrawlAbort(f"投稿の形が想定と違います({err})")
    min_items = int(cfg.get("min_items", 10))
    if len(posts) < min_items and (total is None or total >= min_items):
        raise CrawlAbort(f"取得件数が少なすぎます({len(posts)}件)")
    ratio = float(cfg.get("total_drop_ratio", 0.9))
    if total is not None and known and total < known * ratio:
        raise CrawlAbort(f"公式の総数({total})が記録済み({known})より大きく減っています")


def fetch_posts(getter: Getter, store: Store, today: datetime.date, cfg: dict) -> list[dict]:
    per_page = int(cfg.get("per_page", 20))
    known = store.ids()
    posts, headers = getter.get(list_url(per_page))
    total = int(headers["x-wp-total"]) if str(headers.get("x-wp-total", "")).isdigit() else None
    check_batch(posts, total, len(known), cfg)
    out = {p["id"]: p for p in posts}
    # 取り逃しの穴埋め: 1ページ目がすべて未知なら、既知が出てくるまで次のページへ
    page = 1
    while known and not (set(out) & known) and page < 1 + int(cfg.get("gap_pages_max", 4)):
        page += 1
        more, _ = getter.get(list_url(per_page, page))
        if not isinstance(more, list) or not more:
            break
        for p in more:
            if validate_post(p):
                raise CrawlAbort(f"投稿の形が想定と違います({validate_post(p)})")
            out[p["id"]] = p
    if today.weekday() == int(cfg.get("modified_check_weekday", 6)):
        mod, _ = getter.get(list_url(per_page, orderby="modified"))
        if isinstance(mod, list):
            for p in mod:
                if not validate_post(p):
                    out.setdefault(p["id"], p)
    return list(out.values())


# ---------------------------------------------------------------------------
# 反映
# ---------------------------------------------------------------------------

def apply(posts: list[dict], store: Store, today: datetime.date, cfg: dict) -> dict:
    """取った投稿を反映する。歯止めに当たれば CrawlAbort(書き込み前に判定する)。"""
    facts = [facts_of(p) for p in posts]
    fails = [f["id"] for f in facts if parse_failed(f)]
    min_n = int(cfg.get("parse_fail_min_posts", 10))
    max_ratio = float(cfg.get("max_parse_fail_ratio", 0.5))
    if len(facts) >= min_n and len(fails) / len(facts) > max_ratio:
        raise CrawlAbort(f"価格もJANも取れない投稿が多すぎます({len(fails)}/{len(facts)}件)。本文の書式が変わった可能性")
    warnings: list[str] = []
    updates = []
    new_ids, changed_ids = [], []
    tstr = today.isoformat()
    for p in posts:
        old = store.load(p["id"])
        merged = merge(old, p, tstr, warnings)
        if merged is None:
            continue
        updates.append(merged)
        (new_ids if old is None else changed_ids).append(p["id"])
    for item in updates:
        store.save(item)
    return {"fetched": len(posts), "new": sorted(new_ids), "updated": sorted(changed_ids),
            "parse_failed": sorted(fails), "warnings": warnings}


def import_raw(raw_dir: Path, store: Store, today: datetime.date) -> dict:
    posts = []
    for f in sorted(Path(raw_dir).glob("page-*.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        for p in data:
            err = validate_post(p)
            if err:
                raise CrawlAbort(f"{f.name}: 投稿の形が想定と違います({err})")
            posts.append(p)
    if not posts:
        raise CrawlAbort("生JSONが見つかりません")
    # 初期取り込みは件数が多いので、失敗率の歯止めは同じ基準で全体に掛ける
    return apply(posts, store, today, CONFIG.get("crawl", {}))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="100均ポチ(ダイソー)の巡回")
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--import-raw", help="backfill.py の生JSONフォルダを取り込む")
    ap.add_argument("--offline", help="REST応答を保存したJSONファイルを使う(ネットワークなし)")
    ap.add_argument("--today", help="今日の日付(YYYY-MM-DD。テスト用)")
    ap.add_argument("--user-agent", help="UAの上書き(公開前の手元確認用。偽装UAには使わない)")
    args = ap.parse_args(argv)
    cfg = CONFIG.get("crawl", {})
    store = Store(Path(args.data_dir))
    today = datetime.date.fromisoformat(args.today) if args.today else datetime.datetime.now(JST).date()
    try:
        if args.import_raw:
            result = import_raw(Path(args.import_raw), store, today)
        else:
            if args.offline:
                posts = json.loads(Path(args.offline).read_text(encoding="utf-8"))
                check_batch(posts, None, len(store.ids()), cfg)
            else:
                getter = Getter(float(cfg.get("request_interval", 7)), int(cfg.get("max_requests", 7)),
                                args.user_agent or cfg.get("user_agent") or "HyakkinPochi/1.0 (+https://100kin.netaful.jp/)")
                posts = fetch_posts(getter, store, today, cfg)
                print(f"requests: {getter.count}")
            result = apply(posts, store, today, cfg)
    except BlockedError as e:
        print(f"::error::ブロックされたため停止しました(status={e.status})。回避せず運営者に報告してください: {e}")
        return 1
    except CrawlAbort as e:
        print(f"::error::歯止めで停止しました(データは変更していません): {e}")
        return 1
    for w in result["warnings"]:
        print(f"::warning::{w}")
    print(json.dumps({k: (v if not isinstance(v, list) or len(v) <= 30 else f"{len(v)}件")
                      for k, v in result.items()}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
