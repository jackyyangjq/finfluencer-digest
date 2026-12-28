"""Recent news for one holding from Longbridge, Finnhub, Google News and Yahoo Finance, deduplicated, newest first.

A source that fails or has no key is skipped; the others still count.
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import os
import re
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import yfinance as yf

from ..i18n import t
from ..web import http_get
from . import longbridge as longbridge_api

PER_SOURCE = 8  # items kept per source, so that one busy source cannot crowd out the rest
TIMEOUT = 20  # seconds per request; several run one after the other for every holding
CHINESE = re.compile(r"[\u4e00-\u9fff]")


def _item(date: dt.date, source: str, title: str, summary: str = "", url: str = "") -> dict:
    return {"date": date.isoformat(), "source": source, "title": title.strip(),
            "summary": re.sub(r"\s+", " ", summary or "").strip()[:300], "url": url}


def _as_date(value) -> dt.date:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, (int, float)):
        return dt.datetime.fromtimestamp(value, dt.UTC).date()
    return dt.date.fromisoformat(str(value)[:10])


def _recent(items: list[dict], since: dt.date) -> list[dict]:
    return [x for x in items if x["date"] >= since.isoformat()][:PER_SOURCE]


def from_longbridge(symbol: str, since: dt.date) -> list[dict]:
    """Longbridge news; ``symbol`` in Longbridge format, such as NVDA.US or 700.HK."""
    source = t("news.source.longbridge")
    return _recent([_item(_as_date(n.published_at), source, n.title, n.description, n.url)
                    for n in longbridge_api.news(symbol)], since)


def from_finnhub(us_symbol: str, since: dt.date) -> list[dict]:
    """Finnhub company news: English, US stocks only."""
    key = os.getenv("FINNHUB_API_KEY")
    if not key:
        return []
    url = f"https://finnhub.io/api/v1/company-news?symbol={us_symbol}&from={since}&to={dt.date.today()}"
    data = json.loads(http_get(url, headers={"X-Finnhub-Token": key}, timeout=TIMEOUT))
    data.sort(key=lambda d: -d.get("datetime", 0))
    return [_item(_as_date(d["datetime"]), d.get("source") or t("news.source.finnhub"), d["headline"],
                  d.get("summary"), d.get("url"))
            for d in data[:PER_SOURCE] if d.get("headline")]


def from_google(query: str, since: dt.date) -> list[dict]:
    """Google News RSS, no key needed. A query with Chinese characters searches Chinese-language news."""
    region = "hl=zh-CN&gl=CN&ceid=CN:zh-Hans" if CHINESE.search(query) else "hl=en-US&gl=US&ceid=US:en"
    url = f"https://news.google.com/rss/search?q={quote(query)}+when:7d&{region}"
    root = ET.fromstring(http_get(url, timeout=TIMEOUT))
    out = []
    for it in root.iter("item"):
        source = it.findtext("source") or t("news.source.google")
        title = re.sub(rf"\s+-\s+{re.escape(source)}$", "", it.findtext("title") or "")  # Google appends the publisher
        out.append(_item(parsedate_to_datetime(it.findtext("pubDate")).date(), source, title,
                         url=it.findtext("link") or ""))
    out.sort(key=lambda x: x["date"], reverse=True)
    return _recent(out, since)


def from_yahoo(yahoo_symbol: str, since: dt.date) -> list[dict]:
    out = []
    for n in yf.Ticker(yahoo_symbol).get_news(count=20) or []:
        c = n.get("content", n)
        if c.get("title") and c.get("pubDate"):
            publisher = (c.get("provider") or {}).get("displayName") or t("news.unnamed_yahoo_publisher")
            out.append(_item(_as_date(c["pubDate"]), publisher, c["title"], c.get("summary"),
                             (c.get("canonicalUrl") or {}).get("url", "")))
    return _recent(out, since)


def _merge(items: list[dict], limit: int) -> list[dict]:
    seen, unique = set(), []
    for x in items:
        key = re.sub(r"\W", "", x["title"].lower())[:50]  # one story often reaches several sources, so compare titles
        if key and key not in seen:
            seen.add(key)
            unique.append(x)
    today = dt.date.today().isoformat()
    unique = [x for x in unique if x["date"] <= today]  # some sources send timestamps in the future
    unique.sort(key=lambda x: x["date"], reverse=True)
    return unique[:limit]


def collect(symbol: str, yahoo: str, queries: list[str], days: int, limit: int) -> list[dict]:
    """The last ``days`` days of news for one holding, at most ``limit`` items.

    ``symbol`` is the ticker in Longbridge format, ``yahoo`` the same in Yahoo format, ``queries`` the Google searches.
    """
    since = dt.date.today() - dt.timedelta(days=days)
    jobs = [("longbridge", lambda: from_longbridge(symbol, since))]
    if not yahoo.endswith(".HK"):
        jobs.append(("finnhub", lambda: from_finnhub(yahoo, since)))
    jobs += [("google", lambda q=q: from_google(q, since)) for q in queries]
    jobs.append(("yahoo", lambda: from_yahoo(yahoo, since)))

    items = []
    for source, job in jobs:
        try:
            items += job()
        except Exception as e:
            print(t("news.failed", source=t(f"news.source.{source}"), symbol=yahoo, error=type(e).__name__), flush=True)
    return _merge(items, limit)


def longbridge_token_expiry() -> dt.date | None:
    """Expiry date of the Longbridge access token, read from the token itself; None if it cannot be read."""
    parts = os.getenv("LONGBRIDGE_ACCESS_TOKEN", "").split(".")
    if len(parts) != 3:
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
        return dt.datetime.fromtimestamp(payload["exp"], dt.UTC).date()
    except Exception:
        return None
