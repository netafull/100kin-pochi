"""本文パーサー(scripts/daiso_parse.py)のテスト。

フィクスチャは実際の投稿の「商品詳細」欄の書式を写したもの。公式の説明文は入れず「（説明文）」に置き換えている。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import daiso_parse as dp  # noqa: E402

FOOT = ("<p>&lt;&lt;在庫検索はアプリで！&gt;&gt;<br>アプリストアで「DAISO」で検索<br>"
        "※店舗によって品揃えが異なり、状況により売り切れの場合がございます。</p>")


def post(detail: str, desc: str = "<p>（説明文）<br>（説明文）</p>") -> str:
    """現行の書式: 説明 → ———- → ＜商品詳細＞ → 行 → ———- → 在庫検索の注意。"""
    body = "<br>".join(detail.strip().split("\n"))
    return f"{desc}\n<p>&#8212;&#8212;&#8212;-<br>＜商品詳細＞<br>{body}<br>&#8212;&#8212;&#8212;-</p>\n{FOOT}"


def labels(parsed):
    return [(p["jan"], dp.price_label(p["price"]) if p["price"] else None) for p in parsed["products"]]


class TestBasic(unittest.TestCase):
    def test_series_with_kakushu_price(self):
        r = dp.parse_content(post("""〇バブルキング
4573630330701　恐竜 Vol.1
4573630330718　日本の昆虫 Vol.1
4573630330725　シマエナガ
各種300円（税込330円）"""))
        self.assertTrue(r["has_detail"])
        self.assertEqual(labels(r), [("4573630330701", "税込330円"), ("4573630330718", "税込330円"),
                                     ("4573630330725", "税込330円")])
        self.assertEqual(r["products"][0]["group"], "バブルキング")
        self.assertEqual(r["products"][0]["name"], "恐竜 Vol.1")
        self.assertEqual(r["prices"][0]["excl_min"], 300)
        self.assertEqual(dp.summarize(r)["label"], "税込330円")

    def test_detail_mark_on_same_line_as_header(self):
        html = "<p>（説明）<br>&#8212;&#8212;&#8212;-<br>＜商品詳細＞ 〇バブルキング<br>4573630330701　恐竜<br>各種300円（税込330円）<br>&#8212;&#8212;&#8212;-&nbsp;</p>"
        r = dp.parse_content(html)
        self.assertEqual(r["products"][0]["group"], "バブルキング")
        self.assertEqual(labels(r), [("4573630330701", "税込330円")])

    def test_multiple_price_lines_apply_to_preceding_jans(self):
        r = dp.parse_content(post("""〇リコリス・リコイル
4580841642769　アクリルスタンド
4580841642752　アクリルキーホルダー
各種100円（税込110円）
4580841642776　アクリルブロック
4580841643490　刺繍缶バッジ
各種300円（税込330円）
4580841642783　フェイスぬいぐるみキーホルダー
500円（税込550円）"""))
        self.assertEqual([x[1] for x in labels(r)], ["税込110円", "税込110円", "税込330円", "税込330円", "税込550円"])
        self.assertEqual(dp.summarize(r)["label"], "税込110円・330円・550円")
        self.assertEqual((dp.summarize(r)["incl_min"], dp.summarize(r)["incl_max"]), (110, 550))

    def test_inline_jan_and_price(self):
        r = dp.parse_content(post("〇4980209343800　アライドコーポレーション　料理しびれ王　カップ麻辣湯　31.5g 100円（税込108円）"))
        self.assertEqual(labels(r), [("4980209343800", "税込108円")])
        self.assertEqual(r["products"][0]["name"], "アライドコーポレーション 料理しびれ王 カップ麻辣湯 31.5g")
        self.assertEqual(r["products"][0]["group"], "")

    def test_weight_prefix_price_line_settles_pending(self):
        r = dp.parse_content(post("〇4904621059781　ダイショー　韓国風辛旨スパイス　\n20g 100円（税込108円）"))
        self.assertEqual(labels(r), [("4904621059781", "税込108円")])

    def test_halfwidth_parens_and_space_and_comma(self):
        r = dp.parse_content(post("〇4903320169463　東方Project　フィギュア\n1,000円（税込1,100円）"))
        self.assertEqual(labels(r), [("4903320169463", "税込1,100円")])
        r = dp.parse_content(post("各種 200円(税込 220円)"))
        self.assertEqual(dp.summarize(r)["label"], "税込220円")

    def test_missing_closing_paren(self):
        r = dp.parse_content(post("〇TVアニメ\n4525636355332　ラバーストラップ\n200円（税込220円"))
        self.assertEqual(labels(r), [("4525636355332", "税込220円")])

    def test_broken_line_with_next_subheading(self):
        r = dp.parse_content(post("""〇観賞魚アイテム
4550746019973　メダカのエサ
各種100円（税込110円 ・水槽用ＬＥＤライト（防滴）
4550746008755　長方形
各種500円（税込550円））"""))
        self.assertEqual(labels(r), [("4550746019973", "税込110円"), ("4550746008755", "税込550円")])
        self.assertEqual(r["products"][1]["group"], "観賞魚アイテム 水槽用LEDライト(防滴)")

    def test_subheadings_join_names(self):
        r = dp.parse_content(post("""〇コード収納アイテム
4550480403120　ベルト付コードフック（粘着、３個）
・コードホルダー
4550480556642　回転タイプ、１セット
各種100円（税込110円）"""))
        self.assertEqual(r["products"][0]["group"], "コード収納アイテム")
        self.assertEqual(r["products"][0]["name"], "ベルト付コードフック(粘着、3個)")  # NFKCで全角英数は半角
        self.assertEqual(r["products"][1]["group"], "コード収納アイテム コードホルダー")

    def test_quantity_price(self):
        r = dp.parse_content(post("〇日清　お椀で食べるカップヌードル\n4902105119341　麺　28g\n各種 2個100円（税込108円）"))
        self.assertEqual(labels(r), [("4902105119341", "2個 税込108円")])
        self.assertEqual(r["prices"][0]["qty"], "2個")

    def test_no_price_keeps_jans(self):
        r = dp.parse_content(post("〇ダイショー　韓国系スパイスシリーズ\n4904621059460　プリンクルパウダー 20g"))
        self.assertEqual(labels(r), [("4904621059460", None)])
        self.assertEqual(dp.summarize(r)["label"], "")


class TestRanges(unittest.TestCase):
    def test_open_ended_with_yen(self):
        r = dp.parse_content(post("各種100円～(税込110円～)"))
        p = r["prices"][0]
        self.assertTrue(p["open_ended"])
        self.assertEqual(dp.summarize(r)["label"], "税込110円～")
        self.assertFalse(dp.is_exact(p))

    def test_open_ended_without_yen(self):
        r = dp.parse_content(post("各種100～(税込110～)"))
        self.assertEqual(dp.summarize(r)["label"], "税込110円～")

    def test_closed_range(self):
        r = dp.parse_content(post("お正月飾り各種\n100～500円(税込110～550円)"))
        p = r["prices"][0]
        self.assertEqual((p["excl_min"], p["excl_max"], p["incl_min"], p["incl_max"]), (100, 500, 110, 550))
        self.assertEqual(dp.summarize(r)["label"], "税込110～550円")
        r = dp.parse_content(post("各種100円～200円（税込110円～220円）"))
        self.assertEqual(dp.summarize(r)["label"], "税込110～220円")
        r = dp.parse_content(post("各種 200～1,000円（税込220～1,100円）"))
        self.assertEqual(dp.summarize(r)["label"], "税込220～1,100円")

    def test_number_before_price_is_not_range(self):
        # 「No.1 100円」を 1～100円 と読まない
        r = dp.parse_content(post("目尻用つけまつげ No.1 100円(税込110円)\n〈JANコード:4974012058747〉"))
        p = r["prices"][0]
        self.assertEqual((p["excl_min"], p["excl_max"]), (100, 100))
        self.assertNotIn("tax_mismatch", p)


class TestOldFormats(unittest.TestCase):
    def test_header_with_price_then_jan_label(self):
        r = dp.parse_content(post("""〇ねんど用カッター 100円(税込110円)
〈JANコード:4550480263809〉
〇ねんど用ローラー(丸型) 200円(税込220円)
〈JANコード:4550480263915〉"""))
        self.assertEqual(labels(r), [("4550480263809", "税込110円"), ("4550480263915", "税込220円")])
        self.assertEqual(r["products"][0]["group"], "ねんど用カッター")
        self.assertEqual(r["products"][0]["name"], "")

    def test_unmarked_header_with_price(self):
        r = dp.parse_content(post("三角屋水産 鰹だし塩 17g 100円(税込108円)\n〈JANコード:4526625014230 〉"))
        self.assertEqual(labels(r), [("4526625014230", "税込108円")])
        self.assertEqual(r["products"][0]["group"], "三角屋水産 鰹だし塩 17g")

    def test_price_split_across_lines(self):
        r = dp.parse_content(post("""〇フラワーリースワッペン(ローズ、ミモザ) 100円(
税込110円)
〈JANコード:4550480212593〉
〇フラワーリースワッペン(ガーベラ、スズラン) 100
円(税込110円)
〈JANコード:4550480212586〉"""))
        self.assertEqual(labels(r), [("4550480212593", "税込110円"), ("4550480212586", "税込110円")])

    def test_name_split_across_lines(self):
        r = dp.parse_content(post("""〇メッセージバルーン(HAPPY
HALLOWEEN) 300円(税込330円)
4550480317373"""))
        self.assertEqual(labels(r), [("4550480317373", "税込330円")])
        self.assertEqual(r["products"][0]["group"], "メッセージバルーン(HAPPY HALLOWEEN)")

    def test_jan_label_inside_name(self):
        html = "<p>（説明）</p><p>○ビーズ(アクセサリー)ケース8マス(JAN:4550480064215)<br>各種100円(税込110円)</p>"
        r = dp.parse_content(html)
        self.assertFalse(r["has_detail"])
        self.assertEqual(labels(r), [("4550480064215", "税込110円")])
        self.assertEqual(r["products"][0]["name"], "ビーズ(アクセサリー)ケース8マス")

    def test_no_detail_price_only(self):
        html = "<p>（説明文）<br>（説明文）<br>※各種100円(税込110円)<br>※店舗によって品揃えが異なり、在庫がない場合がございます</p>"
        r = dp.parse_content(html)
        self.assertFalse(r["has_detail"])
        self.assertEqual(dp.summarize(r)["label"], "税込110円")

    def test_no_detail_single_line_with_notes(self):
        html = "<p>（説明文）。※各種100円(税込110円) ※店舗によって品揃えが異なり ※画像はイメージです</p>"
        self.assertEqual(dp.summarize(dp.parse_content(html))["label"], "税込110円")

    def test_price_in_description_sentence_is_ignored(self):
        html = "<p>今なら100円(税込110円)で買える便利なアイテムをたくさん紹介しています。ぜひ店頭でチェック！</p>"
        self.assertEqual(dp.parse_content(html)["prices"], [])

    def test_multiple_jans_on_one_line(self):
        r = dp.parse_content(post("〇ノート\nセミB5ノート、A罫 4550480797960 4550480797953\n各種100円(税込110円)"))
        self.assertEqual([p["jan"] for p in r["products"]], ["4550480797960", "4550480797953"])
        self.assertEqual({p["name"] for p in r["products"]}, {"セミB5ノート、A罫"})


class TestChecks(unittest.TestCase):
    def test_tax_mismatch_is_kept_but_flagged(self):
        r = dp.parse_content(post("〇ウマ娘\n4550480000002　ぬいぐるみ\n各種300円(税込33円)"))
        p = r["prices"][0]
        self.assertTrue(p["tax_mismatch"])
        self.assertFalse(dp.is_exact(p))
        self.assertEqual(dp.summarize(r)["label"], "税込33円")  # 表示は公式の表記どおり

    def test_tax_rates(self):
        self.assertTrue(dp.tax_ok(100, 110))
        self.assertTrue(dp.tax_ok(100, 108))
        self.assertTrue(dp.tax_ok(150, 165))
        self.assertTrue(dp.tax_ok(1000, 1100))
        self.assertFalse(dp.tax_ok(200, 210))

    def test_ean_check_digit(self):
        self.assertTrue(dp.ean_check_ok("4573630330701"))
        self.assertTrue(dp.ean_check_ok("96385074"))  # EAN-8
        self.assertFalse(dp.ean_check_ok("4573630330702"))
        r = dp.parse_content(post("〇x\n4573630330702　y\n100円（税込110円）"))
        self.assertEqual(r["jan_check_ng"], ["4573630330702"])
        self.assertEqual(len(r["products"]), 1)  # 公式の表記どおり残す

    def test_description_text_is_not_returned(self):
        r = dp.parse_content(post("〇バブルキング\n4573630330701　恐竜\n各種300円（税込330円）",
                                  desc="<p>ひみつの説明文です<br>もうひとつの説明</p>"))
        blob = repr(r)
        self.assertNotIn("ひみつの説明文", blob)
        self.assertNotIn("在庫検索", blob)


if __name__ == "__main__":
    unittest.main()
