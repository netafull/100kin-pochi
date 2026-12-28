#!/usr/bin/env python3
"""data/items/*.json から docs/ 一式を生成する静的サイトジェネレータ(100均ポチ 100kin.netaful.jp)。

キャンペーンポチ・セールカレンダーポチの骨格(ページ外枠・CSS・広告枠・検索・パンくず・sitemap・robots・feed.json)を踏襲。
ページ: トップ(新着)・掲載月別アーカイブ・個別ページ(/items/<投稿ID>/)・JANコード一覧・価格帯別・検索・このサイトについて。

表示するのは事実(タイトル・掲載日・税込価格・JAN・商品名・公式ページへのリンク)だけ。公式の説明文と画像は載せない
(説明文は保存もしていない)。アイコンは当サイトのドット絵で、カテゴリーは独自の目安(scripts/category.py)。
"""

from __future__ import annotations

import argparse
import datetime
import html
import json
import re
import shutil
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import category  # noqa: E402
import daiso_parse as dp  # noqa: E402
from crawl import load_all  # noqa: E402
from fileio import atomic_write_text  # noqa: E402

CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
JST = datetime.timezone(datetime.timedelta(hours=9))
DOCS = ROOT / "docs"
ICON_SRC = ROOT / "static" / "icons" / "cat"

SERIES_INDEX_HTML = (
    '<nav class="sites"><span class="lbl">ポチシリーズ一覧：</span>\n'
    '<a href="https://pochi.netaful.jp/">ポチフル</a>\n</nav>'
)

AI_TRAINING_BOTS = ["GPTBot", "CCBot", "Google-Extended", "Applebot-Extended", "anthropic-ai", "ClaudeBot",
                    "Bytespider", "meta-externalagent", "cohere-training-data-crawler", "Diffbot", "Omgilibot"]


def esc(s) -> str:
    return html.escape("" if s is None else str(s), quote=True)


def safe_http_url(url) -> str:
    if not isinstance(url, str):
        return ""
    u = url.strip()
    return u if re.match(r"https?://", u, re.I) and not re.search(r"[\x00-\x20]", u) else ""


def site_url() -> str:
    return CONFIG.get("site_url", "")


def has_asset(name: str) -> bool:
    return (DOCS / "assets" / name).is_file()


# ---------------------------------------------------------------------------
# データの見せ方
# ---------------------------------------------------------------------------

def posted_date(item: dict) -> datetime.date:
    return datetime.date.fromisoformat(item["date"][:10])


def jp_date(d: datetime.date) -> str:
    return f"{d.year}年{d.month}月{d.day}日"


def item_path(item: dict) -> str:
    return f"items/{int(item['id'])}/"


def month_key(item: dict) -> str:
    return item["date"][:7]


def month_label(key: str) -> str:
    y, m = key.split("-")
    return f"{int(y)}年{int(m)}月"


def price_text(item: dict) -> str:
    return dp.summarize(item)["label"] or "価格の記載なし"


def product_price_text(p: dict) -> str:
    return dp.price_label(p["price"]) if p.get("price") else "記載なし"


def product_name(p: dict) -> str:
    return " ".join(x for x in (p.get("group"), p.get("name")) if x) or "（名称の記載なし）"


def sort_items(items: list[dict]) -> list[dict]:
    return sorted(items, key=lambda it: (it["date"], it["id"]), reverse=True)


def icon_of(item: dict) -> str:
    return category.guess(item)


def lastmod(item: dict) -> str:
    return max(x for x in (item["date"][:10], item.get("facts_changed_on") or "") if x)


def band_of(value: int) -> dict | None:
    for b in CONFIG["price_bands"]:
        if value >= b["min"] and (b["max"] is None or value <= b["max"]):
            return b
    return None


def exact_values(item: dict) -> list[int]:
    """価格帯に振り分けられる税込価格(幅表記・「～」付きは除く)。"""
    return sorted({p["incl_min"] for p in item.get("prices") or [] if dp.is_exact(p)})


# ---------------------------------------------------------------------------
# CSS・広告・外枠
# ---------------------------------------------------------------------------

CSS = """
:root { --bg: #f7f8f7; --card: #ffffff; --text: #1d1f1e; --muted: #626a67; --accent: __ACCENT__; --line: #e0e5e3; }
@media (prefers-color-scheme: dark) {
  :root { --bg: #121614; --card: #1b201e; --text: #e8ecea; --muted: #9aa39f; --line: #313936; --accent: __ACCENT_DARK__; }
}
* { box-sizing: border-box; margin: 0; padding: 0; }
body { background: var(--bg); color: var(--text); font-family: "Hiragino Sans", "Noto Sans JP", sans-serif; line-height: 1.6; }
a { color: inherit; }
header { padding: 24px 16px 12px; max-width: 980px; margin: 0 auto; }
header h1 a, header .site-title a { text-decoration: none; font-size: 22px; display: inline-flex; align-items: center; gap: 8px; }
header h1 img, header .site-title img { width: 44px; height: 44px; }
header .site-title { font-size: 2em; font-weight: 700; }
header p { color: var(--muted); font-size: 13px; margin-top: 4px; }
nav.gnav { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 10px; }
nav.gnav a { text-decoration: none; padding: 5px 12px; border-radius: 999px; border: 1px solid var(--line);
  background: var(--card); font-size: 13px; }
nav.gnav a:hover { border-color: var(--accent); }
nav.crumbs { font-size: 12px; color: var(--muted); margin-top: 8px; }
nav.crumbs a { text-decoration: none; color: var(--accent); }
.sites { margin-top: 10px; display: flex; gap: 8px; flex-wrap: wrap; align-items: baseline; }
.sites .lbl { font-size: 12px; color: var(--muted); }
.sites a { font-size: 12px; padding: 3px 10px; border-radius: 999px; border: 1px solid var(--line);
  background: var(--card); text-decoration: none; }
main { max-width: 980px; margin: 0 auto; padding: 8px 16px 48px; }
h2, h1.pt { font-size: 18px; padding-left: 10px; border-left: 4px solid var(--accent); margin: 24px 0 12px; }
.lead { color: var(--muted); font-size: 13px; margin: 4px 0 10px; }
.grid { display: grid; gap: 10px; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); }
.item { display: grid; grid-template-columns: auto minmax(0, 1fr); column-gap: 10px; align-items: start;
  background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 12px; text-decoration: none; }
.item:hover { border-color: var(--accent); }
.item-body { min-width: 0; }
.item .t { font-size: 14px; font-weight: 600; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical;
  overflow: hidden; }
.item .price { margin-top: 4px; font-size: 13px; font-weight: 700; color: var(--accent); }
.item .meta { font-size: 11px; color: var(--muted); }
.cat-icon { width: 48px; height: 48px; flex-shrink: 0; image-rendering: pixelated; }
.more { margin: 14px 0; font-size: 14px; }
.more a { color: var(--accent); }
.monthlist { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 12px; }
.monthlist a { text-decoration: none; padding: 8px 12px; background: var(--card); border: 1px solid var(--line);
  border-radius: 8px; font-size: 13px; }
.monthlist a:hover { border-color: var(--accent); }
.monthlist .n { color: var(--muted); font-size: 12px; margin-left: 6px; }
.tablewrap { overflow-x: auto; background: var(--card); border: 1px solid var(--line); border-radius: 10px; }
table.list { width: 100%; border-collapse: collapse; font-size: 13px; }
table.list th, table.list td { border-bottom: 1px solid var(--line); text-align: left; padding: 7px 8px; vertical-align: top; }
table.list th { color: var(--muted); font-weight: 500; white-space: nowrap; background: var(--bg); }
table.list td.num, table.list td.jan, table.list td.d { white-space: nowrap; }
table.list td.jan { font-family: ui-monospace, "SFMono-Regular", Menlo, monospace; }
table.list a { color: var(--accent); text-decoration: none; }
.detail { background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 20px; margin-top: 12px; }
.detail h1 { font-size: 20px; display: flex; align-items: center; gap: 12px; }
.detail h1 .cat-icon { width: 64px; height: 64px; }
.detail h2 { margin: 18px 0 6px; font-size: 15px; padding: 0; border: 0; }
.detail table.facts { border-collapse: collapse; font-size: 13px; margin-top: 10px; max-width: 520px; width: 100%; }
.detail table.facts th, .detail table.facts td { border-bottom: 1px solid var(--line); text-align: left; padding: 6px 4px; }
.detail table.facts th { color: var(--muted); font-weight: 500; width: 35%; }
.detail .note { font-size: 12px; color: var(--muted); margin-top: 8px; }
.detail a { color: var(--accent); }
.detail .tablewrap { border: 0; border-radius: 0; }
.official { display: inline-block; margin-top: 12px; padding: 8px 16px; border-radius: 8px; border: 1px solid var(--accent);
  text-decoration: none; font-size: 14px; }
.searchbox { margin: 12px 0; }
.searchbox input { width: 100%; font-size: 15px; padding: 10px 12px; border-radius: 8px; border: 1px solid var(--line);
  background: var(--card); color: var(--text); font-family: inherit; }
#search-status { font-size: 12px; color: var(--muted); margin: 6px 0; }
.about-body p { margin-top: 10px; font-size: 14px; }
.about-body a { color: var(--accent); }
.about { max-width: 980px; margin: 40px auto 0; padding: 20px 16px 0; border-top: 1px solid var(--line);
  color: var(--muted); font-size: 13px; line-height: 1.9; }
.about h2 { font-size: 14px; border-left-width: 3px; margin-bottom: 8px; color: var(--text); }
.about a { color: var(--accent); }
.empty { color: var(--muted); font-size: 14px; padding: 12px 0; }
footer { max-width: 980px; margin: 0 auto; padding: 16px; color: var(--muted); font-size: 12px; border-top: 1px solid var(--line); }
footer a { color: inherit; }
/* 手動のAdSense広告枠。設定が空の間は何も出力しない(width:100%必須、未充填は畳む) */
.ad-slot { width: 100%; max-width: 960px; margin: 16px auto; background: var(--card); border: 1px solid var(--line);
  border-radius: 10px; padding: 12px; text-align: center; }
.ad-slot:has(ins[data-ad-status="unfilled"]) { display: none; }
.grid > .ad-slot { max-width: none; margin: 0; }
@media (min-width: 700px) { .cat-icon { width: 56px; height: 56px; } }
"""


def build_css() -> str:
    return (CSS.replace("__ACCENT__", CONFIG.get("site_accent") or "#00796B")
            .replace("__ACCENT_DARK__", CONFIG.get("site_accent_dark") or "#80CBC4"))


ADS_EVERY = 12
ADS_MAX_PER_GRID = 3


def render_ad_slot() -> str:
    """手動設置のディスプレイ広告。adsense_client_id / adsense_ad_slot のどちらかが空なら何も出さない。"""
    ad_slot = CONFIG.get("adsense_ad_slot", "")
    adsense_id = CONFIG.get("adsense_client_id", "")
    if not ad_slot or not adsense_id:
        return ""
    return f"""<div class="ad-slot">
<ins class="adsbygoogle" style="display:block" data-ad-client="{esc(adsense_id)}" data-ad-slot="{esc(ad_slot)}"
     data-ad-format="rectangle" data-full-width-responsive="true"></ins>
</div>"""


AD_JS = """
<script>
function syncAds() {
  document.querySelectorAll("ins[data-ad-slot]").forEach(function (ins) {
    if (ins.dataset.pushed) return;
    if (ins.offsetParent === null) { ins.classList.remove("adsbygoogle"); return; }
    ins.classList.add("adsbygoogle");
    ins.dataset.pushed = "1";
    (window.adsbygoogle = window.adsbygoogle || []).push({});
  });
}
syncAds();
</script>
"""


def disclosure_text() -> str:
    """フッター開示文(ポチ共通の統一文。2026-11-23)。実際に使っているものだけを書く。"""
    ads = bool(CONFIG.get("adsense_client_id"))
    ga = bool(CONFIG.get("ga_measurement_id"))
    if ads and ga:
        return "当サイトはGoogle AdSenseを掲載し、Googleアナリティクスを使っています。いずれもCookieを使うことがあります。"
    if ga:
        return "Googleアナリティクス（Cookie）を利用しています。"
    if ads:
        return "当サイトはGoogle AdSenseを掲載しています。Cookieを使うことがあります。"
    return ""


GNAV = ('<nav class="gnav"><a href="/">新着</a><a href="/archive/">掲載月別</a><a href="/price/">価格帯別</a>'
        '<a href="/jan/">JANコード一覧</a><a href="/search/">検索</a><a href="/about/">このサイトについて</a></nav>')


def page_shell(title: str, description: str, body: str, path: str, extra_head: str = "",
               header_ad: bool = False, is_top: bool = False) -> str:
    canonical = site_url() + path
    page_title = (f'{esc(title)}｜{esc(CONFIG["site_title"])}' if title != CONFIG["site_title"]
                  else esc(CONFIG.get("top_title") or title))
    ga_id = CONFIG.get("ga_measurement_id")
    ga_tag = ""
    if ga_id:  # 未設定(空)の間はタグを出さない
        ga_tag = (f'<script async src="https://www.googletagmanager.com/gtag/js?id={esc(ga_id)}"></script>\n'
                  "<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}"
                  f"gtag('js',new Date());gtag('config','{esc(ga_id)}');</script>")
    adsense_id = CONFIG.get("adsense_client_id", "")
    adsense_tag = ('<script async src="https://pagead2.googlesyndication.com/pagead/js/'
                   f'adsbygoogle.js?client={esc(adsense_id)}" crossorigin="anonymous"></script>' if adsense_id else "")
    ad_js = AD_JS if adsense_id and CONFIG.get("adsense_ad_slot") else ""
    header_ad_html = render_ad_slot() if header_ad else ""

    logo_img = '<img src="/assets/logo.png" alt="" width="44" height="44">' if has_asset("logo.png") else ""
    icon_tags = []
    if has_asset("favicon.png"):
        icon_tags.append('<link rel="icon" type="image/png" sizes="96x96" href="/assets/favicon.png">')
    if has_asset("apple-touch-icon.png"):
        icon_tags.append('<link rel="apple-touch-icon" href="/assets/apple-touch-icon.png">')
    ogp_tags = []
    if has_asset("ogp.jpg"):
        ogp_tags = [f'<meta property="og:image" content="{esc(site_url())}assets/ogp.jpg">',
                    '<meta property="og:image:width" content="1200">', '<meta property="og:image:height" content="630">',
                    '<meta name="twitter:card" content="summary_large_image">']

    related = CONFIG.get("related_sites") or []
    links = "\n".join(f'<a href="{esc(s["url"])}">{esc(s["name"])}'
                      + (f'<span class="lbl"> {esc(s["desc"])}</span>' if s.get("desc") else "") + "</a>"
                      for s in related)
    related_html = f'<nav class="sites"><span class="lbl">関連サイト</span>\n{links}\n</nav>' if related else ""
    disclosure = disclosure_text()
    site_name = f'<a href="/">{logo_img}{esc(CONFIG["site_title"])}</a>'
    site_head = f"<h1>{site_name}</h1>" if is_top else f'<div class="site-title">{site_name}</div>'

    out = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{page_title}</title>
<meta name="description" content="{esc(description)}">
<link rel="canonical" href="{esc(canonical)}">
{ga_tag}
{adsense_tag}
{chr(10).join(icon_tags)}
<meta property="og:type" content="website">
<meta property="og:title" content="{page_title}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:url" content="{esc(canonical)}">
<meta property="og:site_name" content="{esc(CONFIG['site_title'])}">
<meta property="og:locale" content="ja_JP">
{chr(10).join(ogp_tags)}
<style>{build_css()}</style>
{extra_head}
</head>
<body>
<header>
{site_head}
<p>{esc(CONFIG["site_tagline"])}</p>
{GNAV}
</header>
{header_ad_html}
<main>
{body}
</main>
<footer>
掲載の日付は公式サイトへの掲載日で、発売日ではありません。価格・内容は取得した時点のものです。店舗によって品揃えが異なり、売り切れや変更があります。最新の情報は公式サイトでご確認ください。
当サイトは{esc(CONFIG.get("company_name", ""))}（ダイソー）とは関係のない非公式サイトです。
{disclosure}
｜ <a href="/about/">このサイトについて</a>
{related_html}
{SERIES_INDEX_HTML}
</footer>
{ad_js}
</body>
</html>
"""
    if adsense_id:
        out = re.sub(r'<a (?![^>]*data-google-vignette)', '<a data-google-vignette="false" ', out)
    return out


def breadcrumb_ld(crumbs: list[tuple[str, str]]) -> str:
    data = {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [{"@type": "ListItem", "position": i, "name": n, "item": site_url() + p}
                                for i, (n, p) in enumerate(crumbs, 1)]}
    return ('<script type="application/ld+json">' + json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
            + "</script>")


def breadcrumb_nav(crumbs: list[tuple[str, str]]) -> str:
    parts = [f'<a href="/{esc(p)}">{esc(n)}</a>' for n, p in crumbs[:-1]]
    if crumbs:
        parts.append(f'<span aria-current="page">{esc(crumbs[-1][0])}</span>')
    return '<nav class="crumbs" aria-label="パンくずリスト">' + " &gt; ".join(parts) + "</nav>"


def list_page(title: str, h1: str, description: str, path: str, crumbs, body: str, lead: str = "") -> str:
    lead_html = f'<p class="lead">{esc(lead)}</p>' if lead else ""
    inner = f'<h1 class="pt">{esc(h1)}</h1>\n{breadcrumb_nav(crumbs)}\n{lead_html}\n{body}'
    return page_shell(title, description, inner, path, extra_head=breadcrumb_ld(crumbs), header_ad=True)


# ---------------------------------------------------------------------------
# 部品
# ---------------------------------------------------------------------------

def icon_img(item: dict, cls: str = "cat-icon") -> str:
    return f'<img class="{cls}" src="/icons/cat/{icon_of(item)}.svg" alt="" width="48" height="48" loading="lazy">'


def render_card(item: dict) -> str:
    n = len(item.get("products") or [])
    jan = f"・JAN {n}件" if n else ""
    return f"""<a class="item" href="/{item_path(item)}">{icon_img(item)}<div class="item-body">
<div class="meta">掲載日 {esc(jp_date(posted_date(item)))}{jan}</div>
<div class="t">{esc(item['title'])}</div>
<div class="price">{esc(price_text(item))}</div></div></a>"""


def render_grid(items: list[dict]) -> str:
    parts, ads = [], 0
    for i, it in enumerate(items):
        if i and i % ADS_EVERY == 0 and ads < ADS_MAX_PER_GRID:
            slot = render_ad_slot()
            if slot:
                parts.append(slot)
                ads += 1
        parts.append(render_card(it))
    return '<div class="grid">\n' + "\n".join(parts) + "\n</div>"


def jan_rows(items: list[dict]) -> list[tuple[dict, dict]]:
    return [(it, p) for it in sort_items(items) for p in it.get("products") or []]


def render_jan_table(rows: list[tuple[dict, dict]]) -> str:
    trs = "\n".join(
        f'<tr><td><a href="/{item_path(it)}">{esc(product_name(p))}</a></td><td class="jan">{esc(p["jan"])}</td>'
        f'<td class="num">{esc(product_price_text(p))}</td><td class="d">{esc(it["date"][:10])}</td></tr>'
        for it, p in rows)
    return ('<div class="tablewrap"><table class="list"><thead><tr><th>商品名</th><th>JANコード</th><th>税込価格</th>'
            f'<th>掲載日</th></tr></thead>\n<tbody>\n{trs}\n</tbody></table></div>')


def month_counts(items: list[dict]) -> list[tuple[str, int]]:
    c: dict[str, int] = defaultdict(int)
    for it in items:
        c[month_key(it)] += 1
    return sorted(c.items(), reverse=True)


def link_list(links: list[tuple[str, str, str]]) -> str:
    """(パス, 文言, 件数の文言) の並びを既存の .monthlist の見た目で出す。件数が空なら付けない。"""
    return ('<div class="monthlist">'
            + "\n".join(f'<a href="/{esc(p)}">{esc(t)}' + (f'<span class="n">{esc(n)}</span>' if n else "") + "</a>"
                        for p, t, n in links)
            + "</div>")


def bands_of(item: dict) -> list[dict]:
    """この掲載が出る価格帯(band_entries と同じ振り分け。正確な税込価格だけ)。"""
    slugs = {b["slug"] for b in (band_of(v) for v in exact_values(item)) if b}
    return [b for b in CONFIG["price_bands"] if b["slug"] in slugs]


def posted_at(item: dict) -> datetime.datetime:
    return datetime.datetime.fromisoformat(item["date"][:19])


def same_month_picks(item: dict, month_items: list[dict], limit: int = 6) -> list[dict]:
    """同じ月の自分以外の掲載から、掲載日時の近いものを limit 件選び、新しい順に並べる。"""
    me = posted_at(item)
    others = [o for o in month_items if o["id"] != item["id"]]
    near = sorted(others, key=lambda o: (abs((posted_at(o) - me).total_seconds()), -posted_at(o).timestamp(), o["id"]))
    return sort_items(near[:limit])


# ---------------------------------------------------------------------------
# 各ページ
# ---------------------------------------------------------------------------

SEARCH_JS = """
<script>
(function () {
  var box = document.getElementById('search-input');
  var results = document.getElementById('search-results');
  var status = document.getElementById('search-status');
  if (!box || !results) return;
  var index = null;
  function esc(v) {
    return String(v == null ? '' : v).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function norm(s) { return String(s || '').normalize('NFKC').toLowerCase(); }
  function run() {
    var q = norm(box.value.trim());
    if (!q) { results.innerHTML = ''; status.textContent = ''; return; }
    if (!index) {
      status.textContent = '読み込み中…';
      fetch('/search-index.json').then(function (r) { return r.json(); }).then(function (data) {
        index = data.map(function (it) { it.k = norm(it.t + ' ' + it.n + ' ' + it.j); return it; }); run();
      }).catch(function () { status.textContent = '検索データを読み込めませんでした'; });
      return;
    }
    var words = q.split(/\\s+/);
    var hits = index.filter(function (it) {
      return words.every(function (w) { return it.k.indexOf(w) !== -1; });
    });
    status.textContent = hits.length + '件' + (hits.length > 100 ? '（新しい順に100件まで表示）' : '');
    results.innerHTML = hits.slice(0, 100).map(function (it) {
      return '<a class="item" href="/items/' + encodeURIComponent(it.i) + '/"><img class="cat-icon" src="/icons/cat/' +
        esc(it.c) + '.svg" alt="" width="48" height="48"><div class="item-body"><div class="meta">掲載日 ' + esc(it.d) +
        '</div><div class="t">' + esc(it.t) + '</div><div class="price">' + esc(it.p) + '</div></div></a>';
    }).join('');
  }
  box.addEventListener('input', run);
  var q0 = new URLSearchParams(location.search).get('q');
  if (q0) { box.value = q0; run(); }
})();
</script>
"""


def render_search_box(autofocus: bool = False) -> str:
    return (f'<form class="searchbox" action="/search/" role="search"><input id="search-input" name="q" type="search"'
            f'{" autofocus" if autofocus else ""} placeholder="商品名・JANコードで検索（例: アクリルスタンド、4550480、収納）">'
            '</form>')


def build_search_index(items: list[dict]) -> list[dict]:
    return [{"i": it["id"], "t": it["title"], "d": jp_date(posted_date(it)), "p": price_text(it), "c": icon_of(it),
             "n": " ".join(product_name(p) for p in it.get("products") or []),
             "j": " ".join(p["jan"] for p in it.get("products") or [])}
            for it in sort_items(items)]


def render_about_block() -> str:
    paras = "\n".join(f"<p>{esc(x)}</p>" for x in CONFIG.get("about") or [])
    return f'<section class="about"><h2>{esc(CONFIG["site_title"])}について</h2>\n{paras}\n<p><a href="/about/">詳しく</a></p></section>'


def render_top(items: list[dict], now: datetime.datetime, entries=None) -> str:
    entries = entries if entries is not None else band_entries(items)
    recent = sort_items(items)[:int(CONFIG.get("top_recent", 60))]
    months = month_counts(items)[:6]
    month_links = [(f"archive/{k}/", f"{month_label(k)}の掲載", f"{n:,}件") for k, n in months]
    band_links = [(f"price/{b['slug']}/", f"税込{b['label']}", f"{len(entries[b['slug']]):,}件")
                  for b in CONFIG["price_bands"]]
    latest = posted_date(recent[0]) if recent else None
    updated = f"最終更新: {now.strftime('%Y年%m月%d日 %H:%M')}"
    body = [
        render_search_box(),
        f'<h2>新着（掲載日順）</h2><p class="lead">{esc(CONFIG["source_name"])}の掲載日の新しい順。'
        f'記録 {len(items):,}件{("・最新の掲載日 " + jp_date(latest)) if latest else ""}。{esc(updated)}</p>',
        render_grid(recent) if recent else '<p class="empty">まだ記録がありません。</p>',
        ('<h2>掲載月から探す</h2>' + link_list(month_links)
         + '<p class="more"><a href="/archive/">すべての掲載月を見る（掲載月別の一覧）</a></p>') if months else "",
        '<h2>価格帯から探す</h2>' + link_list(band_links)
        + '<p class="more"><a href="/price/">価格帯別の一覧</a> ｜ <a href="/jan/">JANコード一覧</a></p>',
        render_about_block(),
    ]
    return page_shell(CONFIG["site_title"], CONFIG["site_description"], "\n".join(body), "", header_ad=True, is_top=True)


def render_archive_index(items: list[dict]) -> str:
    by_year: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for k, n in month_counts(items):
        by_year[k[:4]].append((k, n))
    body = "\n".join(
        f'<h2>{int(y)}年の掲載（{sum(n for _, n in ms):,}件）</h2>'
        + link_list([(f"archive/{k}/", month_label(k), f"{n}件") for k, n in ms])
        for y, ms in sorted(by_year.items(), reverse=True))
    crumbs = [("トップ", ""), ("掲載月別", "archive/")]
    return list_page("掲載月別の一覧", "掲載月別の一覧", "ダイソー公式「話題の新商品」の掲載を月別にまとめた一覧。",
                     "archive/", crumbs, body,
                     lead="公式サイトへの掲載日で分けています（発売日ではありません）。")


def month_nav(key: str, counts: list[tuple[str, int]]) -> str:
    """前後の月(記録のある月だけ)へのリンク。counts は month_counts の結果(新しい順)。"""
    keys = [k for k, _ in counts]
    n = dict(counts)
    if key not in keys:
        return ""
    i = keys.index(key)
    nav = []
    if i > 0:
        nav.append(f'<a href="/archive/{keys[i - 1]}/">← 次の月：{esc(month_label(keys[i - 1]))}の掲載（{n[keys[i - 1]]}件）</a>')
    if i + 1 < len(keys):
        nav.append(f'<a href="/archive/{keys[i + 1]}/">前の月：{esc(month_label(keys[i + 1]))}の掲載（{n[keys[i + 1]]}件） →</a>')
    return '<p class="more">' + " ｜ ".join(nav) + "</p>" if nav else ""


def render_archive_month(key: str, items: list[dict], counts: list[tuple[str, int]] | None = None) -> str:
    label = month_label(key)
    crumbs = [("トップ", ""), ("掲載月別", "archive/"), (label, f"archive/{key}/")]
    nav = month_nav(key, counts or [])
    body = (f'<h2>{esc(label)}に掲載された商品（{len(items)}件）</h2>\n{nav}\n{render_grid(sort_items(items))}\n{nav}'
            '\n<p class="more"><a href="/archive/">掲載月別の一覧へ</a></p>')
    return list_page(f"{label}に掲載されたダイソーの新商品", f"{label}の掲載（{len(items)}件）",
                     f"{label}にダイソー公式「話題の新商品」へ掲載された{len(items)}件。税込価格とJANコードつき。",
                     f"archive/{key}/", crumbs, body)


def render_item_page(item: dict, prev_next: tuple[dict | None, dict | None],
                     month_items: list[dict] | None = None) -> str:
    d = posted_date(item)
    products = item.get("products") or []
    official = safe_http_url(item.get("link"))
    rows = [("掲載日", jp_date(d) + "（公式サイトへの掲載日）"), ("価格", price_text(item))]
    if products:
        rows.append(("JANコード", f"{len(products)}件"))
    facts = "".join(f"<tr><th>{esc(k)}</th><td>{esc(v)}</td></tr>" for k, v in rows)
    parts = [f'<div class="detail"><h1>{icon_img(item)}<span>{esc(item["title"])}</span></h1>',
             breadcrumb_nav(crumbs := [("トップ", ""), (month_label(month_key(item)), f"archive/{month_key(item)}/"),
                                       (item["title"], item_path(item))]),
             f'<table class="facts">{facts}</table>']
    if products:
        trs = "\n".join(f'<tr><td>{esc(product_name(p))}</td><td class="jan">{esc(p["jan"])}</td>'
                        f'<td class="num">{esc(product_price_text(p))}</td></tr>' for p in products)
        parts.append('<h2>商品とJANコード</h2><div class="tablewrap"><table class="list"><thead><tr><th>商品名</th>'
                     f'<th>JANコード</th><th>税込価格</th></tr></thead><tbody>\n{trs}\n</tbody></table></div>')
    elif item.get("prices"):
        parts.append('<p class="note">この掲載には個別のJANコードの記載がありません（特集・シリーズ単位の掲載）。</p>')
    else:
        parts.append('<p class="note">この掲載には価格・JANコードの記載がありません。</p>')
    hist = item.get("history") or []
    if hist:
        lis = "".join(f"<li>{esc(h['date'])}：{esc('・'.join(h['changes']))}の変更を記録</li>" for h in hist)
        parts.append(f'<h2>記録の更新</h2><ul class="note">{lis}</ul>')
    if official:
        parts.append(f'<a class="official" href="{esc(official)}" target="_blank" rel="noopener">公式サイトで見る（説明・画像）</a>')
    parts.append('<p class="note">商品名・価格・JANコードは公式サイトの掲載から取り出したものです。説明文と画像は公式サイトでご覧ください。'
                 '店舗によって品揃えが異なり、売り切れの場合があります。</p></div>')
    prev, nxt = prev_next
    nav = []
    if nxt:
        nav.append(f'<a href="/{item_path(nxt)}">← 新しい掲載：{esc(nxt["title"])}</a>')
    if prev:
        nav.append(f'<a href="/{item_path(prev)}">古い掲載：{esc(prev["title"])} →</a>')
    if nav:
        parts.append('<p class="more">' + " ｜ ".join(nav) + "</p>")
    month_items = month_items if month_items is not None else [item]
    mlabel = month_label(month_key(item))
    picks = same_month_picks(item, month_items)
    if picks:
        parts.append(f'<h2>同じ月（{esc(mlabel)}）に掲載された商品</h2>\n<div class="grid">\n'
                     + "\n".join(render_card(o) for o in picks) + "\n</div>")
    links = [(f"archive/{month_key(item)}/", f"{mlabel}に掲載された商品の一覧", f"{len(month_items)}件")]
    if products:
        links.append((f"jan/{d.year}/", f"{d.year}年掲載のJANコード一覧", ""))
    links += [(f"price/{b['slug']}/", f"税込{b['label']}の商品一覧", "") for b in bands_of(item)]
    parts.append("<h2>一覧から探す</h2>\n" + link_list(links))
    desc_bits = [f"{jp_date(d)}にダイソー公式「話題の新商品」へ掲載。{price_text(item)}。"]
    if products:
        desc_bits.append(f"JANコード{len(products)}件：" + "、".join(product_name(p) for p in products[:3])
                         + ("ほか" if len(products) > 3 else ""))
    return page_shell(f"{item['title']}（ダイソー・{jp_date(d)}掲載）", "".join(desc_bits)[:160], "\n".join(parts),
                      item_path(item), extra_head=breadcrumb_ld(crumbs), header_ad=True)


def render_jan_index(items: list[dict]) -> str:
    rows = jan_rows(items)
    top_n = int(CONFIG.get("jan_top_rows", 200))
    years = sorted({it["date"][:4] for it, _ in rows}, reverse=True)
    ycount = {y: sum(1 for it, _ in rows if it["date"][:4] == y) for y in years}
    ylinks = "\n".join(f'<a href="/jan/{y}/">{y}年<span class="n">{ycount[y]:,}件</span></a>' for y in years)
    body = (f'<h2>掲載年ごとのJANコード一覧</h2>\n<div class="monthlist">{ylinks}</div>\n<h2>最近のJANコード（新しい{min(top_n, len(rows))}件）</h2>\n'
            + render_jan_table(rows[:top_n]))
    crumbs = [("トップ", ""), ("JANコード一覧", "jan/")]
    return list_page("JANコード一覧", "JANコード一覧", "ダイソー公式「話題の新商品」に掲載されたJANコードと商品名・税込価格の一覧。",
                     "jan/", crumbs, body,
                     lead=f"JANコードの記載がある商品 {len(rows):,}件。年ごとの全件は上のリンクから。価格は公式の掲載どおり（記載が無いものは「記載なし」）。")


def render_jan_year(year: str, items: list[dict]) -> str:
    all_rows = jan_rows(items)
    rows = [(it, p) for it, p in all_rows if it["date"][:4] == year]
    ycount: dict[str, int] = defaultdict(int)
    for it, _ in all_rows:
        ycount[it["date"][:4]] += 1
    others = [(f"jan/{y}/", f"{y}年掲載のJANコード", f"{n:,}件") for y, n in sorted(ycount.items(), reverse=True)
              if y != year]
    other_html = ("<h2>ほかの年のJANコード一覧</h2>\n" + link_list(others)) if others else ""
    body = (f'<h2>{esc(year)}年に掲載された商品のJANコード（{len(rows):,}件）</h2>\n{render_jan_table(rows)}\n'
            f'{other_html}\n<p class="more"><a href="/jan/">JANコード一覧のトップへ</a></p>')
    crumbs = [("トップ", ""), ("JANコード一覧", "jan/"), (f"{year}年", f"jan/{year}/")]
    return list_page(f"{year}年掲載のJANコード一覧", f"{year}年掲載のJANコード（{len(rows):,}件）",
                     f"{year}年にダイソー公式「話題の新商品」へ掲載されたJANコードと商品名・税込価格の一覧。",
                     f"jan/{year}/", crumbs, body)


def band_entries(items: list[dict]) -> dict[str, list[tuple[dict, list[int], int]]]:
    out: dict[str, list] = {b["slug"]: [] for b in CONFIG["price_bands"]}
    for it in sort_items(items):
        by_band: dict[str, list[int]] = defaultdict(list)
        for v in exact_values(it):
            b = band_of(v)
            if b:
                by_band[b["slug"]].append(v)
        for slug, vals in by_band.items():
            n = sum(1 for p in it.get("products") or []
                    if p.get("price") and dp.is_exact(p["price"]) and p["price"]["incl_min"] in vals)
            out[slug].append((it, vals, n))
    return out


def render_price_index(items: list[dict], entries) -> str:
    ranged = sum(1 for it in items if it.get("prices") and not exact_values(it))
    links = "\n".join(f'<a href="/price/{b["slug"]}/">{esc(b["label"])}<span class="n">{len(entries[b["slug"]]):,}件</span></a>'
                      for b in CONFIG["price_bands"])
    crumbs = [("トップ", ""), ("価格帯別", "price/")]
    return list_page("価格帯別の一覧", "価格帯別の一覧", "ダイソー公式「話題の新商品」の掲載を税込価格の帯で分けた一覧。",
                     "price/", crumbs, f'<h2>税込価格の帯から探す</h2>\n<div class="monthlist">{links}</div>',
                     lead=("税込価格で分けています。1件の掲載に複数の価格があるときは、それぞれの価格帯に出ます。"
                           f"「各種110～330円」のような幅のある表記だけの掲載（{ranged:,}件）は価格帯に振り分けず、"
                           "新着・月別・検索から探せます。"))


def render_price_band(band: dict, rows, entries=None) -> str:
    trs = "\n".join(
        f'<tr><td class="d">{esc(it["date"][:10])}</td><td><a href="/{item_path(it)}">{esc(it["title"])}</a></td>'
        f'<td class="num">{esc("・".join(f"{v:,}円" for v in vals))}</td><td class="num">{n if n else "－"}</td></tr>'
        for it, vals, n in rows)
    table = ('<div class="tablewrap"><table class="list"><thead><tr><th>掲載日</th><th>掲載タイトル</th><th>税込価格</th>'
             f'<th>この価格のJAN</th></tr></thead>\n<tbody>\n{trs}\n</tbody></table></div>') if rows else \
        '<p class="empty">この価格帯の掲載はまだありません。</p>'
    crumbs = [("トップ", ""), ("価格帯別", "price/"), (band["label"], f"price/{band['slug']}/")]
    note = f"（{band['note']}）" if band.get("note") else ""
    others = [(f"price/{b['slug']}/", f"税込{b['label']}の商品",
               f"{len(entries[b['slug']]):,}件" if entries is not None else "")
              for b in CONFIG["price_bands"] if b["slug"] != band["slug"]]
    body = (f'<h2>税込{esc(band["label"])}で掲載された商品（{len(rows):,}件）</h2>\n{table}\n'
            f'<h2>ほかの価格帯から探す</h2>\n{link_list(others)}\n'
            '<p class="more"><a href="/price/">価格帯別の一覧へ</a></p>')
    return list_page(f"税込{band['label']}のダイソー新商品", f"税込{band['label']}{note}（{len(rows):,}件）",
                     f"ダイソー公式「話題の新商品」に掲載された、税込{band['label']}の商品の一覧。掲載日・JANコード件数つき。",
                     f"price/{band['slug']}/", crumbs, body)


def render_search_page() -> str:
    body = (render_search_box(autofocus=True) + '<p id="search-status"></p><div class="grid" id="search-results"></div>'
            + '<p class="lead">商品名・掲載タイトル・JANコード（一部でも可）で探せます。スペースで区切ると、すべてを含むものに絞ります。</p>'
            + SEARCH_JS)
    crumbs = [("トップ", ""), ("検索", "search/")]
    return list_page("検索", "検索", "ダイソー公式「話題の新商品」の掲載を、商品名・JANコードで検索。", "search/", crumbs, body)


def render_about_page(items: list[dict]) -> str:
    paras = "".join(f"<p>{esc(x)}</p>" for x in CONFIG.get("about") or [])
    src = safe_http_url(CONFIG.get("source_url"))
    extra = (f'<p>出典：<a href="{esc(src)}" target="_blank" rel="noopener">{esc(CONFIG["source_name"])}</a>'
             f'（{esc(CONFIG.get("company_name", ""))}）。毎朝1回、公式サイトの新しい掲載を確認しています。</p>'
             f'<p>当サイトは{esc(CONFIG.get("company_name", ""))}とは関係のない非公式サイトです。掲載内容についての'
             'お問い合わせを公式サイトへなさらないようお願いします。</p>'
             f'<p>記録している掲載は{len(items):,}件です。</p>')
    crumbs = [("トップ", ""), ("このサイトについて", "about/")]
    return list_page("このサイトについて", "このサイトについて", "100均ポチについて。出典・掲載している情報・非公式である旨。",
                     "about/", crumbs, f'<div class="about-body">{paras}{extra}</div>')


def generate_robots() -> str:
    lines = [f"User-agent: {bot}" for bot in AI_TRAINING_BOTS]
    lines += ["Disallow: /", "", "User-agent: *", "Allow: /", "", f"Sitemap: {site_url()}sitemap.xml", ""]
    return "\n".join(lines)


def generate_sitemap(items: list[dict], entries) -> str:
    base = site_url()
    latest = max((lastmod(it) for it in items), default=None)
    urls = [(base, latest), (base + "archive/", latest), (base + "jan/", latest), (base + "price/", latest),
            (base + "search/", None), (base + "about/", None)]
    by_month: dict[str, list] = defaultdict(list)
    for it in items:
        by_month[month_key(it)].append(it)
    for k, its in sorted(by_month.items(), reverse=True):
        urls.append((f"{base}archive/{k}/", max(lastmod(i) for i in its)))
    for y in sorted({it["date"][:4] for it in items if it.get("products")}, reverse=True):
        urls.append((f"{base}jan/{y}/", max(lastmod(i) for i in items if i["date"][:4] == y and i.get("products"))))
    for b in CONFIG["price_bands"]:
        rows = entries[b["slug"]]
        urls.append((f"{base}price/{b['slug']}/", max((lastmod(it) for it, _, _ in rows), default=None)))
    for it in sort_items(items):
        urls.append((base + item_path(it), lastmod(it)))
    body = "\n".join(f"<url><loc>{esc(u)}</loc>" + (f"<lastmod>{d}</lastmod>" if d else "") + "</url>" for u, d in urls)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{body}\n</urlset>\n'


def generate_feed(items: list[dict], today: datetime.date, now: datetime.datetime) -> dict:
    """ポチフル連携用の feed.json(ポチフルの feed 仕様 v1)。掲載日が直近 feed_days 日以内の投稿を新しい順に最大 feed_max_items 件。
    画像は無し(公式画像は使わない)。icon に当サイトのカテゴリーアイコン、brand に「ダイソー」。"""
    days = int(CONFIG.get("feed_days", 3))
    out = []
    for it in sort_items(items):
        d = posted_date(it)
        if not 0 <= (today - d).days <= days:
            continue
        n = len(it.get("products") or [])
        note = price_text(it) + (f"・JAN {n}件" if n else "")
        out.append({"id": f"hyakkin:{it['id']}", "title": it["title"], "url": site_url() + item_path(it),
                    "date": d.isoformat(), "note": note, "brand": "ダイソー", "source": "hyakkin",
                    "source_name": CONFIG["site_title"], "icon": f"{site_url()}icons/cat/{icon_of(it)}.svg"})
    return {"version": 1, "site": "hyakkin", "site_name": CONFIG["site_title"], "site_url": site_url(),
            "generated": now.isoformat(timespec="seconds"), "items": out[:int(CONFIG.get("feed_max_items", 20))]}


# ---------------------------------------------------------------------------
# 書き出し
# ---------------------------------------------------------------------------

def write(path: Path, text: str) -> None:
    atomic_write_text(path, text)


def generate(data_dir: Path, docs_dir: Path, today: datetime.date, now: datetime.datetime | None = None) -> dict:
    global DOCS
    DOCS = Path(docs_dir)
    now = now or datetime.datetime.now(JST)
    items = load_all(Path(data_dir))
    DOCS.mkdir(parents=True, exist_ok=True)
    ordered = sort_items(items)
    entries = band_entries(items)

    write(DOCS / "index.html", render_top(items, now, entries))
    write(DOCS / "archive" / "index.html", render_archive_index(items))
    by_month: dict[str, list] = defaultdict(list)
    for it in items:
        by_month[month_key(it)].append(it)
    counts = month_counts(items)
    for k, its in by_month.items():
        write(DOCS / "archive" / k / "index.html", render_archive_month(k, its, counts))
    for i, it in enumerate(ordered):
        prev = ordered[i + 1] if i + 1 < len(ordered) else None
        nxt = ordered[i - 1] if i > 0 else None
        write(DOCS / item_path(it) / "index.html", render_item_page(it, (prev, nxt), by_month[month_key(it)]))
    write(DOCS / "jan" / "index.html", render_jan_index(items))
    for y in {it["date"][:4] for it in items if it.get("products")}:
        write(DOCS / "jan" / y / "index.html", render_jan_year(y, items))
    write(DOCS / "price" / "index.html", render_price_index(items, entries))
    for b in CONFIG["price_bands"]:
        write(DOCS / "price" / b["slug"] / "index.html", render_price_band(b, entries[b["slug"]], entries))
    write(DOCS / "search" / "index.html", render_search_page())
    write(DOCS / "about" / "index.html", render_about_page(items))

    # 消えた投稿・月のページを片付ける(データから消えたもの。通常は起きない)
    stale = 0
    valid_items = {str(it["id"]) for it in items}
    for d in (DOCS / "items").glob("*/") if (DOCS / "items").is_dir() else []:
        if d.is_dir() and d.name not in valid_items:
            shutil.rmtree(d)
            stale += 1

    icons_out = DOCS / "icons" / "cat"
    icons_out.mkdir(parents=True, exist_ok=True)
    for f in ICON_SRC.glob("*.svg"):
        target = icons_out / f.name
        if not target.exists() or target.read_bytes() != f.read_bytes():
            shutil.copyfile(f, target)

    write(DOCS / "search-index.json", json.dumps(build_search_index(items), ensure_ascii=False, separators=(",", ":")))
    write(DOCS / "sitemap.xml", generate_sitemap(items, entries))
    write(DOCS / "robots.txt", generate_robots())
    write(DOCS / "feed.json", json.dumps(generate_feed(items, today, now), ensure_ascii=False, indent=1) + "\n")
    write(DOCS / "CNAME", site_url().replace("https://", "").strip("/") + "\n")
    write(DOCS / ".nojekyll", "")
    return {"items": len(items), "months": len(by_month), "stale_removed": stale}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="100均ポチの静的サイト生成")
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--docs-dir", default=str(ROOT / "docs"))
    ap.add_argument("--today", help="今日の日付(YYYY-MM-DD。テスト・ローカル確認用)")
    args = ap.parse_args(argv)
    today = datetime.date.fromisoformat(args.today) if args.today else datetime.datetime.now(JST).date()
    r = generate(Path(args.data_dir), Path(args.docs_dir), today)
    print(f"generated: {r['items']} item pages, {r['months']} month pages, jan/price/search/about, sitemap.xml, "
          "search-index.json, feed.json" + (f" / removed {r['stale_removed']} stale pages" if r["stale_removed"] else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
