"""Collecting news from several sources."""
import base64
import datetime as dt
import json
import os
import sys
from types import SimpleNamespace

import pytest

pytest.importorskip("pandas")  # needs the [portfolio] extra

from finfluencer_digest import i18n
from finfluencer_digest.portfolio import longbridge, news


def item(title, days_ago=0, source="Reuters"):
    date = dt.date.today() - dt.timedelta(days=days_ago)
    return {"date": date.isoformat(), "source": source, "title": title, "summary": "", "url": ""}


def test_a_failing_source_is_skipped_and_reprints_are_merged(monkeypatch, capsys):
    def broken(*args):
        raise TimeoutError
    monkeypatch.setattr(news, "from_longbridge", lambda *a: [item("Chip demand rises", 2, "Longbridge")])
    monkeypatch.setattr(news, "from_finnhub", broken)
    monkeypatch.setattr(news, "from_google", lambda *a: [item("Chip demand rises!", 1), item("From the future", -2)])
    monkeypatch.setattr(news, "from_yahoo", lambda *a: [item("New plant opens")])
    got = news.collect("NVDA.US", "NVDA", ["Nvidia stock"], 7, 15)
    assert [(x["title"], x["source"]) for x in got] == [("New plant opens", "Reuters"),
                                                        ("Chip demand rises", "Longbridge")]
    assert capsys.readouterr().out == "  Finnhub: could not fetch news for NVDA (TimeoutError)\n"


@pytest.mark.parametrize(("query", "region"), [("Nvidia stock", "ceid=US:en"), ("英伟达", "ceid=CN:zh-Hans")])
def test_google_searches_in_the_language_of_the_query(monkeypatch, query, region):
    urls = []
    today = dt.datetime.now(dt.UTC).strftime("%a, %d %b %Y %H:%M:%S GMT")
    rss = (f"<rss><item><title>Chip demand rises - Reuters</title><source>Reuters</source>"
           f"<pubDate>{today}</pubDate></item></rss>")
    monkeypatch.setattr(news, "http_get", lambda url, **kwargs: urls.append(url) or rss.encode())
    got = news.from_google(query, dt.date.today() - dt.timedelta(days=7))
    assert region in urls[0]
    assert [(x["title"], x["source"]) for x in got] == [("Chip demand rises", "Reuters")]


def test_finnhub_needs_a_key_and_sends_it_as_a_header(monkeypatch):
    monkeypatch.delenv("FINNHUB_API_KEY", raising=False)
    since = dt.date(2026, 11, 11)
    assert news.from_finnhub("NVDA", since) == []
    sent = {}
    reply = [{"datetime": 1794900000, "headline": "Older", "source": "CNBC", "summary": " two\n lines ", "url": "u"},
             {"datetime": 1795000000, "headline": "Newer", "source": ""}, {"datetime": 1795000001, "headline": ""}]
    monkeypatch.setenv("FINNHUB_API_KEY", "test")
    monkeypatch.setattr(news, "http_get", lambda url, **kw: sent.update(kw, url=url) or json.dumps(reply).encode())
    assert [(x["date"], x["source"], x["title"], x["summary"]) for x in news.from_finnhub("NVDA", since)] == [
        ("2026-11-18", "Finnhub", "Newer", ""), ("2026-11-17", "CNBC", "Older", "two lines")]
    assert sent["headers"] == {"X-Finnhub-Token": "test"} and "from=2026-11-11" in sent["url"]


def test_yahoo_news_in_both_of_its_formats(monkeypatch):
    nested = {"title": "Nested", "pubDate": "2026-11-17T10:00:00Z", "provider": {"displayName": "Reuters"}}
    items = [{"content": nested}, {"title": "Flat", "pubDate": "2026-11-16T10:00:00Z"},
             {"title": "Null publisher", "pubDate": "2026-11-15T10:00:00Z", "provider": {"displayName": None}},
             {"content": {"title": "No date"}}, {"title": "Too old", "pubDate": "2026-11-01T10:00:00Z"}]
    monkeypatch.setattr(news.yf, "Ticker", lambda symbol: SimpleNamespace(get_news=lambda count: items))
    got = news.from_yahoo("NVDA", dt.date(2026, 11, 11))
    assert [(x["title"], x["source"]) for x in got] == [("Nested", "Reuters"), ("Flat", "Yahoo Finance"),
                                                        ("Null publisher", "Yahoo Finance")]


def test_token_expiry_is_read_from_the_token(monkeypatch):
    expiry = dt.datetime(2026, 12, 24, 12, tzinfo=dt.UTC)
    payload = base64.urlsafe_b64encode(json.dumps({"exp": expiry.timestamp()}).encode()).decode().rstrip("=")
    monkeypatch.setenv("LONGBRIDGE_ACCESS_TOKEN", f"header.{payload}.signature")
    assert news.longbridge_token_expiry() == dt.date(2026, 12, 24)
    monkeypatch.setenv("LONGBRIDGE_ACCESS_TOKEN", "not-a-token")
    assert news.longbridge_token_expiry() is None


@pytest.mark.parametrize(("language", "expected"), [("en", "en"), ("zh", "zh-CN")])
def test_longbridge_answers_in_the_digest_language(monkeypatch, language, expected):
    i18n.use(language)
    fake_sdk = SimpleNamespace(Config=SimpleNamespace(from_apikey=lambda *keys: os.environ.copy()))
    monkeypatch.setitem(sys.modules, "longbridge", SimpleNamespace(openapi=fake_sdk))
    monkeypatch.setitem(sys.modules, "longbridge.openapi", fake_sdk)
    monkeypatch.setattr(os, "environ", dict.fromkeys(longbridge.KEYS, "test"))  # the code adds defaults to it
    assert longbridge._config.__wrapped__()["LONGBRIDGE_LANGUAGE"] == expected
