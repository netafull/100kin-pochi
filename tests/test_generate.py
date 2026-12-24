"""サイト生成(scripts/generate_site.py)とカテゴリー推定のテスト。一時フォルダに生成する。"""

from __future__ import annotations

import datetime
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import category  # noqa: E402
import crawl  # noqa: E402
import generate_site as gs  # noqa: E402
from test_crawl import mkpost  # noqa: E402

TODAY = datetime.date(2026, 12, 24)
NOW = datetime.datetime(2026, 12, 24, 7, 50, tzinfo=gs.JST)


class GenBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.data, self.docs = base / "data", base / "docs"
        store = crawl.Store(self.data)
        posts = [
            mkpost(101, date="2026-12-23T12:00:00", title="アクリルスタンド特集",
                   price="各種100円（税込110円）"),
            mkpost(102, date="2026-12-22T18:00:00", title="カップ麺", price="100円（税込108円）"),
            mkpost(103, date="2026-12-10T12:00:00", title="お正月の飾り", price="各種100～500円(税込110～550円)"),
            mkpost(104, date="2025-06-01T12:00:00", title="誤記の投稿", price="各種300円(税込33円)"),
            mkpost(105, date="2026-12-15T12:00:00", title="価格なし", detail=False),
            mkpost(106, date="2026-11-01T12:00:00", title="ビッグアクリルスタンド", price="500円（税込550円）"),
        ]
        crawl.apply(posts, store, TODAY, {"parse_fail_min_posts": 100})
        self.items = crawl.load_all(self.data)

    def tearDown(self):
        self.tmp.cleanup()

    def build(self, **cfg):
        with mock.patch.dict(gs.CONFIG, cfg):
            gs.generate(self.data, self.docs, TODAY, NOW)

    def read(self, rel: str) -> str:
        return (self.docs / rel).read_text(encoding="utf-8")


class TestPages(GenBase):
    def test_all_pages_exist(self):
        self.build()
        for rel in ["index.html", "archive/index.html", "archive/2026-12/index.html", "archive/2025-06/index.html",
                    "items/101/index.html", "items/105/index.html", "jan/index.html", "jan/2026/index.html",
                    "price/index.html", "price/110/index.html", "price/550/index.html", "search/index.html",
                    "about/index.html", "feed.json", "sitemap.xml", "robots.txt", "CNAME", ".nojekyll",
                    "search-index.json", "icons/cat/other.svg", "icons/cat/food.svg"]:
            self.assertTrue((self.docs / rel).exists(), rel)
        self.assertEqual(self.read("CNAME"), "100kin.netaful.jp\n")

    def test_item_page_facts(self):
        self.build()
        h = self.read("items/101/index.html")
        self.assertIn("2026年12月23日（公式サイトへの掲載日）", h)
        self.assertIn("税込110円", h)
        self.assertIn("4901000000101", h)
        self.assertIn('href="https://www.daiso-sangyo.co.jp/item/101"', h)
        self.assertIn('<link rel="canonical" href="https://100kin.netaful.jp/items/101/">', h)
        self.assertNotIn("DESCMARKER", h)
        self.assertNotIn("発売日：", h)

    def test_no_description_anywhere(self):
        self.build()
        for f in self.docs.rglob("*"):
            if f.is_file() and f.suffix in (".html", ".json", ".xml"):
                self.assertNotIn("DESCMARKER", f.read_text(encoding="utf-8"), f)

    def test_price_bands_exclude_ranges_and_mismatch(self):
        self.build()
        b110 = self.read("price/110/index.html")
        self.assertIn("アクリルスタンド特集", b110)
        self.assertIn("カップ麺", b110)          # 108円は110円以下
        self.assertNotIn("お正月の飾り", b110)    # 幅表記は振り分けない
        self.assertNotIn("誤記の投稿", b110)      # 税抜と合わない表記は振り分けない
        self.assertIn("ビッグアクリルスタンド", self.read("price/550/index.html"))
        self.assertIn("誤記の投稿", self.read("items/104/index.html"))  # 個別ページには表記どおり出る

    def test_jan_list(self):
        self.build()
        h = self.read("jan/index.html")
        self.assertIn("4901000000101", h)
        self.assertIn('href="/items/101/"', h)
        self.assertIn("4901000000104", self.read("jan/2025/index.html"))

    def test_top_order_is_by_posted_date(self):
        self.build()
        h = self.read("index.html")
        self.assertLess(h.index("アクリルスタンド特集"), h.index("カップ麺"))
        self.assertLess(h.index("カップ麺"), h.index("価格なし"))
        self.assertIn("最終更新: 2026年12月24日 07:50", h)

    def test_unofficial_notice_and_series_link(self):
        self.build()
        h = self.read("items/101/index.html")
        self.assertIn("株式会社大創産業（ダイソー）とは関係のない非公式サイト", h)
        self.assertIn('href="https://pochi.netaful.jp/"', h)
        self.assertIn("掲載の日付は公式サイトへの掲載日で、発売日ではありません", h)


class TestAdsAndAnalytics(GenBase):
    def test_empty_ids_produce_no_tags_and_no_disclosure(self):
        self.build(ga_measurement_id="", adsense_client_id="", adsense_ad_slot="")
        h = self.read("index.html")
        self.assertNotIn("googletagmanager", h)
        self.assertNotIn("adsbygoogle", h)
        self.assertNotIn("Cookie", h)

    def test_ga_only(self):
        self.build(ga_measurement_id="G-TEST123", adsense_client_id="", adsense_ad_slot="")
        h = self.read("index.html")
        self.assertIn("gtag/js?id=G-TEST123", h)
        self.assertIn("Googleアナリティクス（Cookie）を利用しています。", h)
        self.assertNotIn("adsbygoogle", h)

    def test_ga_and_ads(self):
        self.build(ga_measurement_id="G-TEST123", adsense_client_id="ca-pub-1", adsense_ad_slot="999")
        h = self.read("items/101/index.html")
        self.assertIn("adsbygoogle.js?client=ca-pub-1", h)
        self.assertIn('data-ad-slot="999"', h)
        self.assertIn("当サイトはGoogle AdSenseを掲載し、Googleアナリティクスを使っています。いずれもCookieを使うことがあります。", h)
        self.assertIn('data-google-vignette="false"', h)


class TestFeedSitemap(GenBase):
    def test_feed_format(self):
        self.build()
        f = json.loads(self.read("feed.json"))
        self.assertEqual((f["version"], f["site"], f["site_url"]), (1, "hyakkin", "https://100kin.netaful.jp/"))
        ids = [it["id"] for it in f["items"]]
        self.assertEqual(ids, ["hyakkin:101", "hyakkin:102"])  # 掲載日が3日以内だけ、新しい順
        it = f["items"][0]
        for k in ("id", "title", "url", "date", "source", "source_name"):
            self.assertTrue(it[k], k)
        self.assertEqual(it["url"], "https://100kin.netaful.jp/items/101/")
        self.assertEqual(it["brand"], "ダイソー")
        self.assertTrue(it["icon"].startswith("https://100kin.netaful.jp/icons/cat/"))
        self.assertNotIn("image", it)

    def test_sitemap_and_robots(self):
        self.build()
        sm = self.read("sitemap.xml")
        self.assertIn("<loc>https://100kin.netaful.jp/items/101/</loc><lastmod>2026-12-23</lastmod>", sm)
        self.assertIn("<loc>https://100kin.netaful.jp/archive/2026-12/</loc>", sm)
        rb = self.read("robots.txt")
        self.assertIn("Sitemap: https://100kin.netaful.jp/sitemap.xml", rb)
        self.assertIn("User-agent: GPTBot", rb)

    def test_search_index(self):
        self.build()
        idx = json.loads(self.read("search-index.json"))
        self.assertEqual(idx[0]["i"], 101)
        self.assertIn("4901000000101", idx[0]["j"])

    def test_stale_item_pages_are_removed(self):
        self.build()
        (self.data / "items" / "106.json").unlink()
        self.build()
        self.assertFalse((self.docs / "items" / "106").exists())


class TestCategory(unittest.TestCase):
    def test_food_by_reduced_tax(self):
        self.assertEqual(category.guess({"title": "なにか", "prices": [{"excl_min": 100, "incl_min": 108}]}), "food")

    def test_keywords(self):
        self.assertEqual(category.guess({"title": "お正月の飾り"}), "season")
        self.assertEqual(category.guess({"title": "コード収納アイテム"}), "storage")
        self.assertEqual(category.guess({"title": "謎の新商品"}), "other")
        self.assertEqual(category.guess({"title": "謎", "products": [{"group": "", "name": "アクリルスタンド"}]}),
                         "character")

    def test_every_category_has_an_icon(self):
        for slug in category.ORDER:
            self.assertTrue((ROOT / "static" / "icons" / "cat" / f"{slug}.svg").is_file(), slug)


if __name__ == "__main__":
    unittest.main()
