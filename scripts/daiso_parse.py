#!/usr/bin/env python3
"""ダイソー「話題の新商品」投稿(WordPress REST の content.rendered)から事実だけを取り出すパーサー。

取り出すもの: JAN(8桁・13桁)と、その商品名(見出し＋バリエーション)・税抜/税込価格、投稿全体の価格表記。
説明文は取り出さない・返さない(保存も表示もしない)。

本文は定型で、「＜商品詳細＞」から「———-」(または「<<在庫検索はアプリで！>>」)までが事実の欄。例:

    ＜商品詳細＞ 〇バブルキング
    4573630330701　恐竜 Vol.1
    4573630330718　日本の昆虫 Vol.1
    各種300円（税込330円）
    ———-

- 「〇」「○」「◯」で始まる行は見出し(シリーズ名など)。「・」で始まる行や、JAN・価格を含まない行は小見出し。
- 価格行は、直前の価格行より後に並んだ「価格がまだ無いJAN」すべてに掛かる(「各種」の有無は問わない)。
- JAN行の末尾に価格が付く書き方(「〇4946763094848　味源　ケチャップライスの素　17g 100円（税込108円）」)にも対応。
- 価格の書式の揺れ: 全角/半角カッコ・閉じカッコ欠落・「税込 220円」の空白・3桁区切りのカンマ・
  幅表記(「各種100～300円(税込110～330円)」「各種100円～(税込110円～)」「各種100～(税込110～)」)・
  個数つき(「各種 2個100円（税込108円）」)。
- 古い書式(2022〜2023年に多い)の「〇商品名 100円(税込110円)」の次の行にJAN(「〈JANコード:…〉」を含む)が
  来る形は、見出しの価格をその下のJANに掛ける。1行にJANが複数並ぶ形は、同じ名前で1件ずつにする。
- 「＜商品詳細＞」が無い投稿は、本文の中で「税込」を含む価格だけの行を拾う。JANが書かれていれば、
  最初のJAN(またはその直前の〇見出し)から終わりまでを商品詳細と同じ規則で読む。
- 税抜と税込が合わない表記(公式の誤記。例「300円(税込33円)」「200円(税込210円)」)は、表記どおり残して
  tax_mismatch を立てる。価格帯への振り分けからは外す。
"""

from __future__ import annotations

import html
import re
import unicodedata

DETAIL_MARK = "商品詳細"
JAN_RE = re.compile(r"(?<!\d)(\d{13}|\d{8})(?!\d)")
NUM = r"\d{1,3}(?:,\d{3})+|\d+"
TILDE = r"[~〜～]"
# 例: 各種 2個100円（税込108円） / 100～500円(税込110～550円) / 各種100円～(税込110円～) / 200円（税込220円
PRICE_RE = re.compile(
    # 2つ目の数字は「～」の後ろにあるときだけ(「No.1 100円」を 1～100円 と読まないため)。数字の途中からは始めない
    rf"(?<![\d,.])(?P<qty>\d+個)?\s*(?P<ex1>{NUM})\s*円?\s*(?:(?P<ex_open>{TILDE})\s*(?:(?P<ex2>{NUM})\s*円?)?)?\s*"
    rf"[（(]\s*税込\s*(?P<in1>{NUM})\s*円?\s*(?:(?P<in_open>{TILDE})\s*(?:(?P<in2>{NUM})\s*円?)?)?\s*[)）]?"
)
HEAD_MARKS = ("〇", "○", "◯")
END_MARKS = ("<<在庫検索", "≪在庫検索", "在庫検索はアプリ")
JAN_LABEL_RE = re.compile(r"[〈<(\[]?\s*JA[NM](?:コード)?\s*[:]?\s*[〉>)\]]?")


def _int(s: str | None) -> int | None:
    return int(s.replace(",", "")) if s else None


def ean_check_ok(code: str) -> bool:
    """JAN(EAN-13/EAN-8)のチェックデジットが正しいか。"""
    if not code.isdigit() or len(code) not in (8, 13):
        return False
    digits = [int(c) for c in code]
    body, check = digits[:-1], digits[-1]
    # 右端(チェックデジットの左隣)から重み3,1,3,1...
    total = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


def html_to_lines(rendered: str) -> list[str]:
    """content.rendered を行のリストにする(タグを落とし、実体参照を戻し、NFKC で全角英数を半角に)。"""
    t = re.sub(r"<br\s*/?>|</p>|</li>|</h\d>|</div>", "\n", rendered or "", flags=re.I)
    t = re.sub(r"<[^>]+>", "", t)
    t = html.unescape(t)
    t = t.replace("​", "").replace("\xa0", " ")
    lines = []
    for raw in t.split("\n"):
        line = unicodedata.normalize("NFKC", raw).strip()
        line = re.sub(r"[ 　\t]+", " ", line)
        if line:
            lines.append(line)
    return lines


def _is_end(line: str) -> bool:
    return line.startswith(("———", "--", "—", "ーーー")) or any(m in line for m in END_MARKS)


def detail_block(lines: list[str]) -> list[str] | None:
    """「商品詳細」から終わりの区切りまでの行。見つからなければ None。"""
    start = None
    for i, line in enumerate(lines):
        if DETAIL_MARK in line:
            start = i
            break
    if start is None:
        return None
    first = lines[start].split(DETAIL_MARK, 1)[1].lstrip(">＞ 】]")
    out = [first] if first else []
    for line in lines[start + 1:]:
        if _is_end(line):
            break
        out.append(line)
    return out


def parse_price(m: re.Match) -> dict:
    ex1, ex2, in1, in2 = (_int(m.group(k)) for k in ("ex1", "ex2", "in1", "in2"))
    open_ended = bool(m.group("in_open") and not in2) or bool(m.group("ex_open") and not ex2)
    p = {
        "excl_min": ex1, "excl_max": ex2 or ex1,
        "incl_min": in1, "incl_max": in2 or in1,
        "open_ended": open_ended,            # 「110円～」のように上限が書かれていない
        "qty": m.group("qty") or "",          # 「2個」など(その個数でこの価格)
    }
    if not (tax_ok(p["excl_min"], p["incl_min"]) and tax_ok(p["excl_max"], p["incl_max"])):
        p["tax_mismatch"] = True             # 公式の表記どおり残すが、価格帯には振り分けない
    return p


def tax_ok(excl: int | None, incl: int | None) -> bool:
    """税抜→税込が10%か8%(端数は切り捨て・四捨五入・切り上げのどれか)で説明できるか。"""
    if excl is None or incl is None:
        return True
    return any(abs(incl - excl * r) < 1 for r in (1.10, 1.08))


def price_label(p: dict) -> str:
    """表示用の税込価格(例: 「税込330円」「税込110～550円」「税込110円～」「2個 税込108円」)。"""
    lo, hi = p["incl_min"], p["incl_max"]
    s = f"税込{lo:,}円" if lo == hi else f"税込{lo:,}～{hi:,}円"
    if p.get("open_ended"):
        s += "～"
    if p.get("qty"):
        s = f"{p['qty']} {s}"
    return s


def is_exact(p: dict) -> bool:
    """価格帯に振り分けてよい1点の価格(幅表記・「～」付き・税抜と合わない表記は除く)。"""
    return p["incl_min"] == p["incl_max"] and not p.get("open_ended") and not p.get("tax_mismatch")


def _clean_name(s: str) -> str:
    s = s.strip(" 　・")
    s = re.sub(r"^[〇○◯]\s*", "", s)
    s = JAN_LABEL_RE.sub(" ", s)
    s = re.sub(r"[(\[〈<]\s*[)\]〉>]", " ", s).strip(" 　・")
    return re.sub(r"\s+", " ", s).strip()


def join_broken(block: list[str]) -> list[str]:
    """行の途中で改行された価格・名前をつなぐ(「100円(」+「税込110円)」、「100」+「円(税込110円)」、
    「(約12インチ、4個、ハロ」+「ウィン)」)。JAN・見出し・価格を含む行は、カッコの閉じ忘れではつながない。"""
    out: list[str] = []
    for line in block:
        if out:
            prev = out[-1]
            if re.search(r"[(（]\s*$|\d\s*$|円\s*$", prev) and re.match(r"(税込|円|[(（]\s*税込)", line):
                out[-1] = prev + line
                continue
            unclosed = prev.count("(") > prev.count(")")
            if (unclosed and not JAN_RE.search(prev) and not PRICE_RE.search(prev) and len(line) <= 30
                    and not JAN_RE.search(line) and not line.startswith(HEAD_MARKS)):
                sep = " " if re.search(r"[A-Za-z0-9]$", prev) and re.match(r"[A-Za-z0-9]", line) else ""
                out[-1] = prev + sep + line
                continue
        out.append(line)
    return out


def is_named_price_line(line: str, m: re.Match) -> bool:
    """「〇商品名 100円(税込110円)」「三角屋水産 鰹だし塩 17g 100円(税込108円)」のように、
    価格の前に商品名がある行(見出しに価格が付いた古い書式)。「各種」「※」や「20g」だけの前置きは商品名とみなさない。"""
    prefix = line[:m.start()].replace("各種", "").replace("※", "").strip(" ・")
    if line.startswith(HEAD_MARKS):
        return bool(_clean_name(prefix))
    return len(prefix) >= 2 and bool(re.search(r"[^\x00-\x7f]", prefix))


def parse_content(rendered: str) -> dict:
    """投稿本文から事実を取り出す。

    戻り値:
      products: [{jan, name, group, price}]  price は parse_price の dict か None
      prices:   投稿内に出てきた価格表記(重複除去済み、出現順)
      has_detail: 「商品詳細」欄があったか
      jan_check_ng: チェックデジットが合わないJAN(そのまま products にも入れる。公式の表記どおり)
    """
    lines = html_to_lines(rendered)
    block = detail_block(lines)
    has_detail = block is not None
    products: list[dict] = []
    prices: list[dict] = []

    def add_price(p: dict) -> None:
        if p not in prices:
            prices.append(p)

    if block is None:
        jan_at = next((i for i, line in enumerate(lines) if JAN_RE.search(line)), None)
        if jan_at is None:
            # 商品詳細欄もJANも無い投稿: 「税込」を含み、ほぼ価格だけの行を拾う(説明文中の価格は拾わない)
            for line in (seg for ln in lines for seg in ln.split("※")):
                m = PRICE_RE.search(line)
                if m and len(PRICE_RE.sub("", line).replace("各種", "").replace("※", "").strip()) <= 12:
                    add_price(parse_price(m))
            return {"products": [], "prices": prices, "has_detail": False, "jan_check_ng": []}
        start = jan_at - 1 if jan_at and lines[jan_at - 1].startswith(HEAD_MARKS) else jan_at
        block = []
        for line in lines[start:]:
            if _is_end(line) or line.startswith("※店舗"):
                break
            block.append(line)

    group, sub = "", ""
    group_price = None        # 「〇商品名 100円(税込110円)」のように見出しに付いた価格
    pending: list[dict] = []  # 価格がまだ決まっていないJAN

    def settle(price: dict) -> None:
        nonlocal pending
        add_price(price)
        for p in pending:
            p["price"] = price
        pending = []

    for line in join_broken(block):
        m_price = PRICE_RE.search(line)
        price = parse_price(m_price) if m_price else None
        jans = JAN_RE.findall(PRICE_RE.sub(" ", line) if m_price else line)
        if jans:
            # JAN行。行頭の〇はそのJAN自身の名前(見出しを兼ねる)。1行に複数のJANは同じ名前で1件ずつ
            head = line.lstrip().startswith(HEAD_MARKS)
            rest = line
            if m_price:
                rest = rest[:m_price.start()] + rest[m_price.end():]
            for code in jans:
                rest = rest.replace(code, " ", 1)
            name = _clean_name(rest)
            if head:
                group, sub, group_price = "", "", None
            for code in jans:
                prod = {"jan": code, "name": name, "group": " ".join(x for x in (group, sub) if x), "price": None}
                products.append(prod)
                if price is None and group_price is not None:
                    prod["price"] = group_price
                else:
                    pending.append(prod)
            if price:
                settle(price)
            continue
        if price:
            if is_named_price_line(line, m_price):
                # 見出しに価格が付いた古い書式。この見出しの下のJANに掛ける(それより前の未決のJANには掛けない)
                add_price(price)
                group, sub, group_price = _clean_name(line[:m_price.start()]), "", price
                continue
            settle(price)
            # 価格の後ろに次の小見出しが続く崩れた行(「…（税込110円 ・水槽用LEDライト（防滴）」)
            tail = line[m_price.end():].strip()
            if tail.startswith("・"):
                sub = _clean_name(tail)
            continue
        if line.startswith(HEAD_MARKS):
            group, sub, group_price = _clean_name(line), "", None
        else:
            sub = _clean_name(line)

    for p in products:
        if not p["group"]:
            p["group"] = ""
    ng = [p["jan"] for p in products if not ean_check_ok(p["jan"])]
    return {"products": products, "prices": prices, "has_detail": has_detail, "jan_check_ng": ng}


def _single(p: dict) -> bool:
    return p["incl_min"] == p["incl_max"] and not p.get("open_ended")


def summarize(parsed: dict) -> dict:
    """投稿単位の要約: 税込の最小・最大と、表示用ラベル(公式の表記どおり。誤記もそのまま)。"""
    prices = parsed["prices"]
    if not prices:
        return {"incl_min": None, "incl_max": None, "label": ""}
    lo = min(p["incl_min"] for p in prices)
    hi = max(p["incl_max"] for p in prices)
    if all(_single(p) and not p.get("qty") for p in prices):
        label = "税込" + "・".join(f"{v:,}円" for v in sorted({p["incl_min"] for p in prices}))
    elif len(prices) == 1:
        label = price_label(prices[0])
    else:
        label = f"税込{lo:,}～{hi:,}円"
        if any(p.get("open_ended") and p["incl_max"] == hi for p in prices):
            label += "～"
    return {"incl_min": lo, "incl_max": hi, "label": label}
