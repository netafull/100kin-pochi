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


def section(h: str, heading: str) -> str:
    """見出し heading の h2 から次の h2(なければ末尾)までを切り出す。"""
    start = h.index(f"<h2>{heading}")
    nxt = h.find("<h2>", start + 4)
    return h[start:nxt if nxt != -1 else len(h)]


class TestInternalLinks(GenBase):
    def test_item_page_same_month_and_list_links(self):
        self.build()
        h = self.read("items/101/index.html")
        same = section(h, "同じ月（2026年12月）に掲載された商品")
        for pid in (102, 103, 105):
            self.assertIn(f'href="/items/{pid}/"', same)
        self.assertNotIn('href="/items/106/"', same)   # 別の月は出さない
        self.assertLess(same.index('/items/102/'), same.index('/items/105/'))  # 新しい順
        self.assertNotIn('href="/items/101/"', h)      # 自分自身へはリンクしない
        lists = section(h, "一覧から探す")
        self.assertIn('href="/archive/2026-12/">2026年12月に掲載された商品の一覧<span class="n">4件</span>', lists)
        self.assertIn('href="/jan/2026/">2026年掲載のJANコード一覧', lists)
        self.assertIn('href="/price/110/">税込110円以下の商品一覧', lists)
        self.assertIn("古い掲載：カップ麺", h)          # 既存の前後リンクは残す

    def test_item_page_links_only_where_they_apply(self):
        self.build()
        h103 = self.read("items/103/index.html")      # 幅表記だけ → 価格帯リンクなし
        self.assertNotIn('href="/price/', section(h103, "一覧から探す"))
        self.assertIn('href="/jan/2026/"', h103)
        h105 = self.read("items/105/index.html")      # JANなし → JAN年リンクなし
        self.assertNotIn('href="/jan/2026/"', h105)
        h104 = self.read("items/104/index.html")      # 誤記は価格帯に振り分けない
        self.assertNotIn('href="/price/', section(h104, "一覧から探す"))
        h106 = self.read("items/106/index.html")      # 同月にほかの掲載がない → 出さない
        self.assertNotIn("同じ月", h106)
        self.assertIn('href="/price/550/">税込550円以上の商品一覧', h106)

    def test_same_month_picks_limit_and_order(self):
        base = {"id": 0, "date": "2026-12-15T12:00:00"}
        others = [{"id": i, "date": f"2026-12-{i:02d}T12:00:00"} for i in range(1, 29) if i != 15]
        picks = gs.same_month_picks(base, [base] + others)
        self.assertEqual([p["id"] for p in picks], [18, 17, 16, 14, 13, 12])  # 近い6件を新しい順に

    def test_month_pages_heading_and_neighbors(self):
        self.build()
        dec = self.read("archive/2026-12/index.html")
        self.assertIn("<h2>2026年12月に掲載された商品（4件）</h2>", dec)
        self.assertIn('href="/archive/2026-11/">前の月：2026年11月の掲載（1件）', dec)
        self.assertNotIn("次の月", dec)
        nov = self.read("archive/2026-11/index.html")
        self.assertIn('href="/archive/2026-12/">← 次の月：2026年12月の掲載', nov)
        self.assertIn('href="/archive/2025-06/">前の月：2025年6月の掲載', nov)  # 記録のある月へ飛ぶ
        idx = self.read("archive/index.html")
        self.assertIn("<h2>2026年の掲載（5件）</h2>", idx)
        self.assertIn("<h2>2025年の掲載（1件）</h2>", idx)
        self.assertLess(idx.index("2026年の掲載"), idx.index("2025年の掲載"))

    def test_jan_pages_heading_and_other_years(self):
        self.build()
        y = self.read("jan/2026/index.html")
        self.assertIn("<h2>2026年に掲載された商品のJANコード（4件）</h2>", y)
        self.assertIn('href="/jan/2025/">2025年掲載のJANコード', y)
        self.assertNotIn('href="/jan/2026/"', y)
        self.assertIn("<h2>掲載年ごとのJANコード一覧</h2>", self.read("jan/index.html"))

    def test_price_pages_heading_and_other_bands(self):
        self.build()
        b = self.read("price/110/index.html")
        self.assertIn("<h2>税込110円以下で掲載された商品（2件）</h2>", b)
        other = section(b, "ほかの価格帯から探す")
        for slug in ("220", "330", "440", "550"):
            self.assertIn(f'href="/price/{slug}/"', other)
        self.assertIn('税込550円以上の商品<span class="n">1件</span>', other)
        self.assertNotIn('href="/price/110/"', b)
        self.assertIn("<h2>税込価格の帯から探す</h2>", self.read("price/index.html"))

    def test_top_has_month_and_band_sections(self):
        self.build()
        h = self.read("index.html")
        months = section(h, "掲載月から探す")
        self.assertIn('href="/archive/2026-12/">2026年12月の掲載<span class="n">4件</span>', months)
        self.assertIn('href="/archive/2025-06/"', months)
        self.assertIn('href="/archive/"', months)
        bands = section(h, "価格帯から探す")
        self.assertIn('href="/price/110/">税込110円以下<span class="n">2件</span>', bands)
        self.assertIn('href="/price/550/"', bands)
        self.assertLess(h.index("<h2>新着"), h.index("<h2>掲載月から探す"))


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
