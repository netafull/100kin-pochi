"""巡回(scripts/crawl.py)のテスト: 新規・修正の検知と、歯止め(データを壊さず止める)。ネットワークは使わない。"""

from __future__ import annotations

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
from fetch import BlockedError  # noqa: E402

CFG = {"per_page": 20, "request_interval": 0, "max_requests": 7, "gap_pages_max": 2, "modified_check_weekday": 6,
       "min_items": 10, "total_drop_ratio": 0.9, "max_parse_fail_ratio": 0.5, "parse_fail_min_posts": 10}
THU = datetime.date(2026, 12, 24)  # 木曜(修正日時順の確認はしない)
SUN = datetime.date(2026, 12, 27)


def mkpost(pid: int, price: str = "100円（税込110円）", modified: str = "2026-12-20T10:00:00",
           date: str = "2026-12-20T12:00:00", detail: bool = True, title: str | None = None) -> dict:
    body = (f"<p>DESCMARKER説明文<br>———-<br>＜商品詳細＞<br>〇テスト商品{pid}<br>49010000{pid:05d}　A<br>{price}<br>———-</p>"
            if detail else "<p>DESCMARKER説明だけで価格もJANも無い</p>")
    return {"id": pid, "date": date, "modified": modified, "link": f"https://www.daiso-sangyo.co.jp/item/{pid}",
            "title": {"rendered": title or f"テスト{pid}"}, "content": {"rendered": body}}


class FakeGetter:
    """URL の orderby/page に応じて決まった応答を返す。"""

    def __init__(self, pages: dict, total: int | None = None):
        self.pages, self.total, self.count, self.urls = pages, total, 0, []

    def get(self, url):
        self.count += 1
        self.urls.append(url)
        key = ("modified" if "orderby=modified" in url else "date", int(re.search(r"[?&]page=(\d+)", url).group(1)))
        data = self.pages.get(key, [])
        return data, {"x-wp-total": str(self.total if self.total is not None else len(data))}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = crawl.Store(Path(self.tmp.name) / "data")

    def tearDown(self):
        self.tmp.cleanup()

    def seed(self, posts, day="2026-12-20"):
        crawl.apply(posts, self.store, datetime.date.fromisoformat(day), CFG)

    def snapshot(self):
        return {p.name: p.read_text(encoding="utf-8") for p in sorted(self.store.dir.glob("*.json"))}


class TestApply(Base):
    def test_new_items_are_saved_with_facts_only(self):
        r = crawl.apply([mkpost(i) for i in range(1, 21)], self.store, THU, CFG)
        self.assertEqual(len(r["new"]), 20)
        it = self.store.load(5)
        self.assertEqual(it["first_seen"], "2026-12-24")
        self.assertEqual(it["products"][0]["jan"], "4901000000005")
        self.assertEqual(it["link"], "https://www.daiso-sangyo.co.jp/item/5")
        self.assertNotIn("content", it)
        self.assertNotIn("DESCMARKER", json.dumps(it, ensure_ascii=False))

    def test_unchanged_is_not_rewritten(self):
        self.seed([mkpost(i) for i in range(1, 21)])
        before = self.snapshot()
        r = crawl.apply([mkpost(i) for i in range(1, 21)], self.store, THU, CFG)
        self.assertEqual((r["new"], r["updated"]), ([], []))
        self.assertEqual(before, self.snapshot())

    def test_price_change_records_history(self):
        self.seed([mkpost(i) for i in range(1, 21)])
        posts = [mkpost(i) for i in range(1, 21)]
        posts[2] = mkpost(3, price="200円（税込220円）", modified="2026-12-23T09:00:00")
        r = crawl.apply(posts, self.store, THU, CFG)
        self.assertEqual(r["updated"], [3])
        it = self.store.load(3)
        self.assertEqual(it["prices"][0]["incl_min"], 220)
        self.assertEqual(it["facts_changed_on"], "2026-12-24")
        self.assertEqual(it["history"], [{"date": "2026-12-24", "changes": ["価格"]}])
        self.assertEqual(it["first_seen"], "2026-12-20")

    def test_modified_only_updates_without_history(self):
        self.seed([mkpost(i) for i in range(1, 21)])
        posts = [mkpost(i) for i in range(1, 21)]
        posts[0] = mkpost(1, modified="2026-12-23T09:00:00")
        r = crawl.apply(posts, self.store, THU, CFG)
        self.assertEqual(r["updated"], [1])
        it = self.store.load(1)
        self.assertEqual(it["modified"], "2026-12-23T09:00:00")
        self.assertEqual(it["history"], [])
        self.assertIsNone(it["facts_changed_on"])

    def test_update_that_loses_all_facts_keeps_old(self):
        self.seed([mkpost(i) for i in range(1, 21)])
        posts = [mkpost(i) for i in range(1, 21)]
        posts[4] = mkpost(5, modified="2026-12-23T09:00:00", detail=False)
        r = crawl.apply(posts, self.store, THU, CFG)
        self.assertEqual(r["updated"], [])
        self.assertEqual(len(r["warnings"]), 1)
        self.assertEqual(self.store.load(5)["products"][0]["jan"], "4901000000005")

    def test_high_parse_failure_rate_aborts_without_writing(self):
        self.seed([mkpost(i) for i in range(1, 21)])
        before = self.snapshot()
        posts = [mkpost(i, detail=False, modified="2026-12-23T09:00:00") for i in range(1, 15)]
        posts += [mkpost(i) for i in range(100, 106)]  # 新規も含む
        with self.assertRaises(crawl.CrawlAbort):
            crawl.apply(posts, self.store, THU, CFG)
        self.assertEqual(before, self.snapshot())
        self.assertIsNone(self.store.load(100))

    def test_some_failures_below_threshold_are_ok(self):
        posts = [mkpost(i) for i in range(1, 16)] + [mkpost(i, detail=False) for i in range(16, 21)]
        r = crawl.apply(posts, self.store, THU, CFG)
        self.assertEqual(len(r["new"]), 20)
        self.assertEqual(r["parse_failed"], [16, 17, 18, 19, 20])

    def test_broken_json_is_not_silently_emptied(self):
        self.seed([mkpost(1)] * 1)
        self.store.path(1).write_text("{broken", encoding="utf-8")
        with self.assertRaises(ValueError):
            crawl.apply([mkpost(1, modified="2026-12-23T00:00:00")], self.store, THU, CFG)


class TestFetchPosts(Base):
    def test_one_request_on_normal_day(self):
        self.seed([mkpost(i) for i in range(1, 21)])
        g = FakeGetter({("date", 1): [mkpost(i) for i in range(2, 22)]}, total=21)
        posts = crawl.fetch_posts(g, self.store, THU, CFG)
        self.assertEqual(g.count, 1)
        self.assertIn("per_page=20", g.urls[0])
        self.assertIn("orderby=date", g.urls[0])
        self.assertEqual(len(posts), 20)

    def test_weekly_modified_check(self):
        self.seed([mkpost(i) for i in range(1, 41)])
        g = FakeGetter({("date", 1): [mkpost(i) for i in range(21, 41)],
                        ("modified", 1): [mkpost(3, modified="2026-12-26T00:00:00")]}, total=40)
        posts = crawl.fetch_posts(g, self.store, SUN, CFG)
        self.assertEqual(g.count, 2)
        self.assertIn(3, {p["id"] for p in posts})

    def test_gap_fill_when_all_unknown(self):
        self.seed([mkpost(i) for i in range(1, 21)])
        g = FakeGetter({("date", 1): [mkpost(i) for i in range(41, 61)],
                        ("date", 2): [mkpost(i) for i in range(21, 41)],
                        ("date", 3): [mkpost(i) for i in range(1, 21)]}, total=60)
        posts = crawl.fetch_posts(g, self.store, THU, CFG)
        self.assertEqual(g.count, 3)
        self.assertEqual(len(posts), 60)

    def test_zero_items_aborts(self):
        g = FakeGetter({("date", 1): []}, total=0)
        with self.assertRaises(crawl.CrawlAbort):
            crawl.fetch_posts(g, self.store, THU, CFG)

    def test_too_few_items_aborts(self):
        g = FakeGetter({("date", 1): [mkpost(1), mkpost(2)]}, total=2340)
        with self.assertRaises(crawl.CrawlAbort):
            crawl.fetch_posts(g, self.store, THU, CFG)

    def test_total_drop_aborts(self):
        self.seed([mkpost(i) for i in range(1, 101)])
        g = FakeGetter({("date", 1): [mkpost(i) for i in range(81, 101)]}, total=50)
        with self.assertRaises(crawl.CrawlAbort):
            crawl.fetch_posts(g, self.store, THU, CFG)

    def test_malformed_post_aborts(self):
        bad = [mkpost(i) for i in range(1, 21)]
        del bad[3]["modified"]
        g = FakeGetter({("date", 1): bad}, total=20)
        with self.assertRaises(crawl.CrawlAbort):
            crawl.fetch_posts(g, self.store, THU, CFG)

    def test_non_list_aborts(self):
        g = FakeGetter({("date", 1): {"code": "rest_no_route"}}, total=None)
        with self.assertRaises(crawl.CrawlAbort):
            crawl.fetch_posts(g, self.store, THU, CFG)


class TestMain(Base):
    def test_blocked_exits_1_and_keeps_data(self):
        self.seed([mkpost(i) for i in range(1, 21)])
        before = self.snapshot()
        with mock.patch.object(crawl, "fetch_json", side_effect=BlockedError("HTTP 429", status=429)), \
                mock.patch.dict(crawl.CONFIG["crawl"], {"request_interval": 0}):
            rc = crawl.main(["--data-dir", str(self.store.dir.parent), "--today", "2026-12-24"])
        self.assertEqual(rc, 1)
        self.assertEqual(before, self.snapshot())

    def test_offline_run(self):
        f = Path(self.tmp.name) / "resp.json"
        f.write_text(json.dumps([mkpost(i) for i in range(1, 21)], ensure_ascii=False), encoding="utf-8")
        rc = crawl.main(["--data-dir", str(self.store.dir.parent), "--offline", str(f), "--today", "2026-12-24"])
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.store.ids()), 20)

    def test_getter_enforces_request_cap(self):
        g = crawl.Getter(0, 1, "UA")
        with mock.patch.object(crawl, "fetch_json", return_value=([], {})):
            g.get("https://example.test/a")
            with self.assertRaises(crawl.CrawlAbort):
                g.get("https://example.test/b")


if __name__ == "__main__":
    unittest.main()
