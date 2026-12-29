"""
symbol_resolver.py — Yahoo Finance ticker search and resolution.

Improvements over previous version:
  • Extended exchange-code → country mapping (TYO, OSA, TWO, etc.)
  • Symbol-suffix country inference (.T/.OS = JP, .L = GB, .HK = HK, etc.)
    so stocks like 7817.T are recognised even when the exchange code is unknown
  • When query contains a country suffix (.T, .L, …), also search the bare
    base code (e.g. "7817") for broader coverage
  • The "." fallback appending is skipped when the query already has a "."
    (avoids nonsense queries like "7817.T.")
"""

from __future__ import annotations

import re
import sys
import threading
import time
import unicodedata
import requests
import streamlit as st
import yfinance as yf
from bs4 import BeautifulSoup
from edinet_codelist import (has_japanese, search_jp_names, jp_name_for, listed_company,
                             companies_named, codes_in)

# ── Constants ──────────────────────────────────────────────────────────────────
YAHOO_SEARCH_URL = "https://query2.finance.yahoo.com/v1/finance/search"
HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json",
    "Accept-Language": "en-US,en;q=0.9",
}
REQUEST_INTERVAL = 0.2

# ── Exchange code → country ───────────────────────────────────────────────────
_EXCH_TO_COUNTRY: dict[str, str] = {
    # Japan
    "JPX": "JP", "TSE": "JP", "TYO": "JP", "OSA": "JP",
    "SAP": "JP", "FKA": "JP", "NGO": "JP",
    # US
    "NMS": "US", "NYQ": "US", "NGM": "US", "PCX": "US",
    "BTS": "US", "ASE": "US",
    # HK
    "HKG": "HK",
    # UK
    "LSE": "GB", "IOB": "GB",
    # Germany
    "XETRA": "DE", "FRA": "DE", "GER": "DE", "HAM": "DE",
    # France
    "PAR": "FR",
    # China
    "SHH": "CN", "SHZ": "CN",
    # India
    "NSI": "IN", "BSE": "IN",
    # Taiwan
    "TWO": "TW", "TAI": "TW",
    # Korea
    "KSC": "KR", "KOE": "KR",
    # Australia
    "ASX": "AU",
    # Canada
    "TRT": "CA", "TRV": "CA",
    # Singapore
    "SES": "SG",
}

# ── Symbol suffix → country ───────────────────────────────────────────────────
_SUFFIX_TO_COUNTRY: dict[str, str] = {
    ".T":   "JP",
    ".OS":  "JP",
    ".FK":  "JP",
    ".L":   "GB",
    ".HK":  "HK",
    ".SS":  "CN",
    ".SZ":  "CN",
    ".DE":  "DE",
    ".F":   "DE",
    ".PA":  "FR",
    ".AS":  "NL",
    ".BR":  "BE",
    ".MC":  "ES",
    ".MI":  "IT",
    ".ST":  "SE",
    ".OL":  "NO",
    ".CO":  "DK",
    ".HE":  "FI",
    ".WA":  "PL",
    ".TW":  "TW",
    ".TWO": "TW",
    ".KS":  "KR",
    ".KQ":  "KR",
    ".AX":  "AU",
    ".TO":  "CA",
    ".V":   "CA",
    ".SI":  "SG",
    ".NS":  "IN",
    ".BO":  "IN",
}


# ── Country → candidate suffixes to try when search fails ───────────────────
# Used as a 4th search strategy in search_suggestions()
_COUNTRY_SUFFIXES: dict[str, list[str]] = {   # Japan: see _search_jp
    "GB": [".L"],
    "HK": [".HK"],
    "DE": [".DE", ".F"],
    "FR": [".PA"],
    "CN": [".SS", ".SZ"],
    "IN": [".NS", ".BO"],
    "TW": [".TW", ".TWO"],
    "KR": [".KS", ".KQ"],
    "AU": [".AX"],
    "CA": [".TO"],
    "SG": [".SI"],
    "NL": [".AS"],
    "SE": [".ST"],
    "NO": [".OL"],
    "DK": [".CO"],
}


def _infer_country_from_symbol(symbol: str) -> str | None:
    sym = symbol.upper()
    # a 4-digit code on ".F" / ".S" is Fukuoka / Sapporo (Frankfurt symbols are not all digits)
    if re.match(r"^[0-9]{4}\.(F|S)$", sym):
        return "JP"
    for suffix in sorted(_SUFFIX_TO_COUNTRY, key=len, reverse=True):
        if sym.endswith(suffix.upper()):
            return _SUFFIX_TO_COUNTRY[suffix]
    return None


# ── Raw search (cached per session) ───────────────────────────────────────────

_last_ask = [0.0]
_ask_lock = threading.Lock()


def _take_turn() -> None:
    """At most one search question every REQUEST_INTERVAL seconds, whoever asks."""
    with _ask_lock:
        wait = _last_ask[0] + REQUEST_INTERVAL - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_ask[0] = time.monotonic()


class NoAnswerError(Exception):
    """Yahoo did not answer a search (which does not mean that there is no such stock)."""


# The three lookups below raise when Yahoo does not answer: an exception is not kept in the
# cache, so the next try asks again instead of repeating "not found" for 5 minutes.
@st.cache_data(ttl=300, show_spinner=False)
def _yahoo_search_cached(query: str, count: int = 20) -> list[dict]:
    for wait in (1.0, 2.0, 0.0):   # up to three tries
        _take_turn()
        try:
            r = requests.get(
                YAHOO_SEARCH_URL,
                params={"q": query, "quotesCount": count, "newsCount": 0},
                headers=HEADERS,
                timeout=6,
            )
            r.raise_for_status()
            return r.json().get("quotes") or []
        except requests.RequestException as e:
            error = e
            time.sleep(wait)
    raise NoAnswerError(f"{query}: {error}")


def _log_no_answer(e: Exception) -> None:
    print(f"[symbol_resolver] Yahoo から答えがない: {type(e).__name__} {e}", file=sys.stderr)


# Yahoo search writes Fukuoka / Sapporo listings as "9942@F.T" / "2218@S.T", but their
# prices are under "9942.F" / "2218.S" (the "@" symbols have no price data)
_JP_REGIONAL_RE = re.compile(r"^([0-9][0-9A-Z]{3})@(F|S)\.T$")
_JP_REGIONAL_EXCH = {"F": "FKA", "S": "SAP"}


def _extract_equities(quotes: list[dict], exact: str = "") -> list[dict]:
    """Stocks only; of the other kinds (ETF, index), just the symbol `exact`."""
    out = []
    for q in quotes:
        sym  = q.get("symbol") or ""
        if q.get("quoteType") != "EQUITY" and sym.upper() != exact:
            continue
        exch = (q.get("exchange") or "").upper()
        m = _JP_REGIONAL_RE.match(sym.upper())
        if m:
            sym, exch = f"{m.group(1)}.{m.group(2)}", _JP_REGIONAL_EXCH[m.group(2)]
        out.append({"symbol": sym, "name": q.get("shortname") or q.get("longname") or "",
                    "exchange": exch})
    return out


def _score_candidates(candidates: list[dict], preferred_country: str) -> list[dict]:
    scored = []
    for c in candidates:
        symbol  = c.get("symbol", "")
        country = _EXCH_TO_COUNTRY.get(c["exchange"])
        if not country:
            country = _infer_country_from_symbol(symbol)
        score = 0 if country == preferred_country else 10
        scored.append({**c, "country": country or "", "score": score})
    return sorted(scored, key=lambda x: x["score"])


def _merge(base: list[dict], extra: list[dict]) -> list[dict]:
    seen = {c["symbol"] for c in base}
    out  = list(base)
    for c in extra:
        if c["symbol"] not in seen:
            out.append(c)
            seen.add(c["symbol"])
    return sorted(out, key=lambda x: x["score"])


# ── Public API ─────────────────────────────────────────────────────────────────

def search_suggestions(query: str, preferred_country: str, count: int = 20) -> list[dict]:
    """_search_suggestions + 日本株には表示用の日本語名（name_ja）を付ける。

    name（Yahoo の名前）は出力用にそのまま残す。
    """
    if preferred_country == "JP":
        results = _search_jp(query)
    else:
        results = _search_suggestions(query, preferred_country, count)
    for c in results:
        c.setdefault("name_ja", jp_name_for(c.get("symbol", "")))
    return results


# ── 対象国が日本のとき ─────────────────────────────────────────────────────────
# 一覧（EDINET）にある会社は、問い合わせずに決まる。ないものだけを Yahoo で探す。

_JP_CODE_RE = re.compile(r"^([0-9][0-9A-Z]{3})(\.[TFS])?$")
# 番号の途中（1〜3 桁）と、複数の銘柄（Enter で 1 行ずつに分かれる）は探さない
_NOT_YET_RE = re.compile(r"^[0-9]{0,3}$|[,;|、。]|^[0-9][0-9A-Z]{3}(\s+[0-9][0-9A-Z]{3})+$")


def _search_jp(query: str) -> list[dict]:
    if has_japanese(query):
        return search_jp_names(query) or [listed_company(c) for c in codes_in(query)]
    # 全角 → 半角、前後の記号を取る（「- 5941」→「5941」）
    q = re.sub(r"^[^\w^]+|\W+$", "", unicodedata.normalize("NFKC", query).upper())
    if _NOT_YET_RE.search(q):
        return []
    if m := _JP_CODE_RE.match(q):
        hit = listed_company(m[1])
        return [hit] if hit else [c for c in _find_unlisted(m[1])
                                  if not m[2] or c["country"] == "JP" or c["symbol"] == q]
    # 社名とまったく同じ英字（「MTG」など）。違えば検索（英字の社名の一部、海外の銘柄など）
    hits = companies_named(q) or _search_suggestions(q, "JP")
    if any(c["country"] == "JP" or c["symbol"].upper() == q for c in hits):
        return hits
    return (companies_named(q, start=True) + hits)[:8]   # 「ANA」→ ANAホールディングス


def _find_unlisted(code: str) -> list[dict]:
    """一覧にない証券コード（ETF、REIT、上場したばかりの会社など）。問い合わせは 2 回まで。"""
    same = []
    try:   # 東京・福岡・札幌・海外を 1 回でまとめて探せる
        same = [c for c in _score_candidates(_extract_equities(_yahoo_search_cached(code)), "JP")
                if c["symbol"].startswith(code + ".")]
        if jp := [c for c in same if c["country"] == "JP"]:
            return jp[:1]
    except NoAnswerError as e:
        _log_no_answer(e)
    try:
        if hit := _yahoo_jp_lookup(code):
            return [hit]
    except requests.RequestException as e:
        _log_no_answer(e)
    return same   # 日本になければ、同じ番号の海外の銘柄（「0700」→ 0700.HK）


def _search_suggestions(query: str, preferred_country: str, count: int = 20) -> list[dict]:
    """
    Search Yahoo Finance and return a prioritised list of equity candidates.

    Four strategies tried in order, stopping when preferred-country hit found:
      1. Query as-is
      2. Strip country suffix  ("7817.T" → "7817")
      3. Append "."           ("7817"   → "7817.")  — only when no "." in query
      4. Try country suffixes ("7817"   → "7817.T", "7817.OS", ...)
         This covers stocks not indexed in Yahoo Finance search by bare code.
    """
    if not query:
        return []

    # 0. 日本語の銘柄名 → EDINET コードリストで検索（Yahoo 検索は日本語不可）
    if has_japanese(query):
        return search_jp_names(query)

    prioritized: list[dict] = []
    no_answer = False

    def _add(q: str) -> bool:
        """Search q, merge results, return True if preferred-country hit found.
        Once Yahoo does not answer, the other spellings are not asked either."""
        nonlocal prioritized, no_answer
        if no_answer:
            return False
        try:
            quotes = _yahoo_search_cached(q, count)
        except NoAnswerError as e:
            _log_no_answer(e)
            no_answer = True
            return False
        exact = query.upper() if preferred_country == "JP" else ""
        extra = _score_candidates(_extract_equities(quotes, exact), preferred_country)
        prioritized = _merge(prioritized, extra)
        return any(c["country"] == preferred_country for c in prioritized)

    # 1. As-is
    found = _add(query)
    if "." in query:   # exchange suffix typed (e.g. "2330.TW"): the exact symbol comes first
        exact = [c for c in prioritized if c["symbol"].upper() == query.strip().upper()]
        if exact:
            return (exact + [c for c in prioritized if c not in exact])[:8]
    if found:
        return prioritized[:8]

    # 2. Strip suffix  (e.g. "7817.T" → "7817")
    bare = re.sub(r'\.[A-Za-z]+$', '', query)
    if bare != query:
        if _add(bare):
            return prioritized[:8]

    # 3. Append "."  (e.g. "7817" → "7817.")  — skip when "." already present
    if "." not in query:
        if _add(query + "."):
            return prioritized[:8]

    # 4. Country-specific suffixes  (e.g. "7817" → "7817.T", "7817.OS", ...)
    base = bare if bare != query else query
    for suffix in _COUNTRY_SUFFIXES.get(preferred_country, []):
        candidate = base + suffix
        if candidate != query:           # avoid re-searching same string
            if _add(candidate):
                return prioritized[:8]

    # 5. 汎用フォールバック — yfinance 直接検索（日本以外）
    #    上記すべてで preferred_country の候補が見つからない場合に試みる
    if preferred_country != "JP" and not any(c["country"] == preferred_country for c in prioritized):
        base6 = bare if bare != query else query
        already = {c["symbol"] for c in prioritized}
        to_try: list[str] = []
        for suffix in _COUNTRY_SUFFIXES.get(preferred_country, []):
            candidate = base6 + suffix
            if candidate not in already:
                to_try.append(candidate)
        if "." not in base6:
            to_try.append(base6)

        for sym in to_try:
            try:
                hit = _yf_direct_lookup(sym)
            except Exception as e:   # the next symbols would not get an answer either
                _log_no_answer(e)
                break
            if hit:
                country = (_EXCH_TO_COUNTRY.get(hit["exchange"])
                           or _infer_country_from_symbol(sym) or "")
                hit["country"] = country
                hit["score"] = 0 if country == preferred_country else 10
                prioritized = _merge(prioritized, [hit])
                if any(c["country"] == preferred_country for c in prioritized):
                    break

    return prioritized[:8]


@st.cache_data(ttl=300, show_spinner=False)
def _yahoo_jp_lookup(code: str) -> dict | None:
    """finance.yahoo.co.jp の HTML で JP 株を検証し候補 dict を返す（答えがなければ例外）。"""
    base   = re.sub(r"\.[A-Za-z]+$", "", code)
    ticker = f"{base}.T"
    r = requests.get(
        f"https://finance.yahoo.co.jp/quote/{ticker}",
        headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "ja"},
        timeout=8,
    )
    if r.status_code == 404:  # 銘柄がない
        return None
    r.raise_for_status()
    # 複数パターンで銘柄名を抽出（サイト側の形式変更に対応）
    name = None
    for pattern in [
        r"<title>(.+?)【",           # 旧形式: "銘柄名【7817.T】..."
        r"<title>(.+?)\s*[-|｜]",   # 新形式: "銘柄名 - Yahoo ファイナンス"
        r"<title>(.+?)[\s（(]",      # 括弧形式
    ]:
        m = re.search(pattern, r.text)
        if m and m.group(1).strip():
            name = m.group(1).strip()
            break
    # 名前が取れなくても 200 が返れば ticker を候補として返す
    if name is None:
        name = ticker
    return {"symbol": ticker, "name": name, "exchange": "JPX", "country": "JP", "score": 0}


@st.cache_data(ttl=86400, show_spinner=False)
def _yahoo_jp_monthly_table(ticker: str, start: str, end: str) -> dict:
    """Yahoo Finance Japan の月ごとの時系列（1 ページ 20 か月）を読み {"2026-12-01": 終値} を返す。"""
    closes: dict = {}
    for page in range(1, 20):  # 安全上限 19 ページ（約 30 年分）
        r = requests.get(
            f"https://finance.yahoo.co.jp/quote/{ticker}/history",
            params={"from": start.replace("-", ""), "to": end.replace("-", ""),
                    "timeFrame": "m", "page": page},
            headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "ja"},
            timeout=10,
        )
        if r.status_code == 404:  # 銘柄がない
            break
        r.raise_for_status()      # 断られたら例外にする（空の結果をキャッシュに残さない）

        table = BeautifulSoup(r.text, "html.parser").find("table")
        rows  = 0
        for tr in table.find_all("tr") if table else []:
            cells = [x.get_text(strip=True) for x in tr.find_all(["th", "td"])]
            m = re.match(r"(\d{4})/(\d{1,2})$", cells[0]) if cells else None
            if not m:
                continue
            rows += 1
            try:
                # cells[6] = 調整後終値、cells[4] = 終値（cells[6] が空なら cells[4] を使用）
                closes[f"{m[1]}-{int(m[2]):02d}-01"] = float((cells[6] or cells[4]).replace(",", ""))
            except (ValueError, IndexError):
                continue
        if rows < 20:
            break
        time.sleep(REQUEST_INTERVAL)
    return closes


def _yahoo_jp_fetch_monthly(ticker: str, start: str, end: str) -> "pd.Series":
    """Yahoo Finance Japan の月次 Close Series を返す（取れなければ空）。

    Yahoo Finance 国際 API にない JP 株（例: 9914.T）向けのフォールバック。5 年分で 4 ページ。
    """
    import pandas as pd

    try:
        closes = _yahoo_jp_monthly_table(ticker, start, end)
    except Exception:
        closes = {}
    return pd.Series(list(closes.values()), index=pd.to_datetime(list(closes)), dtype=float).sort_index()


@st.cache_data(ttl=300, show_spinner=False)
def _yf_direct_lookup(symbol: str) -> dict | None:
    """Directly validate a ticker via yfinance when search API returns nothing.
    yfinance raises when Yahoo refuses or cannot be reached, not for an unknown ticker."""
    # info alone has the price, name and exchange (fast_info is deprecated since yfinance 1.9)
    info = yf.Ticker(symbol).get_info() or {}
    if not info.get("regularMarketPrice"):   # missing for invalid tickers
        return None
    name = info.get("shortName") or info.get("longName") or symbol
    exch = info.get("exchange") or ""
    return {"symbol": symbol, "name": name,
            "exchange": exch.upper(), "country": "", "score": 0}


def best_match(query: str, preferred_country: str) -> dict | None:
    """
    Return best match for a query.
    Falls back to direct yfinance lookup (not for Japan, where everything was tried)
    when the Yahoo Finance search API returns nothing.
    """
    candidates = search_suggestions(query, preferred_country)
    if candidates:
        return candidates[0]
    if preferred_country == "JP":
        return None

    # --- Fallback: try yfinance directly ---
    suffixes_for_country = {
        "US": [],
        "GB": [".L"],
        "HK": [".HK"],
        "DE": [".DE", ".F"],
        "FR": [".PA"],
        "CN": [".SS", ".SZ"],
        "IN": [".NS", ".BO"],
    }
    # Build list of symbols to try directly
    to_try: list[str] = []
    bare = re.sub(r'\.[A-Za-z]+$', '', query)

    if "." in query:
        to_try.append(query.upper())        # try as-is first
        to_try.append(bare)                 # then bare code
    else:
        for suf in suffixes_for_country.get(preferred_country, []):
            to_try.append(query.upper() + suf)
        to_try.append(query.upper())

    for sym in to_try:
        try:
            hit = _yf_direct_lookup(sym)
        except Exception as e:   # the next symbols would not get an answer either
            _log_no_answer(e)
            break
        if hit:
            # Infer country from symbol or exchange
            country = _EXCH_TO_COUNTRY.get(hit["exchange"]) \
                      or _infer_country_from_symbol(sym) or ""
            hit["country"] = country
            return hit

    return None