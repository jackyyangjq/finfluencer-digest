"""Longbridge OpenAPI, read-only: quotes and news.

Credentials come from environment variables. Without them, or when a call fails, the result is empty and the caller
falls back to its other sources. The credentials could also place trades; this module only touches quotes and news.
"""
from __future__ import annotations

import datetime as dt
import os
from functools import cache

from ..i18n import t

KEYS = ("LONGBRIDGE_APP_KEY", "LONGBRIDGE_APP_SECRET", "LONGBRIDGE_ACCESS_TOKEN")


def available() -> bool:
    return all(os.getenv(k) for k in KEYS)


@cache
def _config():
    # The SDK reads both settings from the environment; a value the user has set wins.
    os.environ.setdefault("LONGBRIDGE_LANGUAGE", t("longbridge.language"))
    os.environ.setdefault("LONGBRIDGE_PRINT_QUOTE_PACKAGES", "false")  # keeps its entitlement table out of the log
    from longbridge.openapi import Config
    return Config.from_apikey(*(os.environ[k] for k in KEYS))


@cache
def _quote_ctx():
    from longbridge.openapi import QuoteContext
    return QuoteContext(_config())


@cache
def _content_ctx():
    from longbridge.openapi import ContentContext
    return ContentContext(_config())


def to_longbridge(yahoo: str) -> str | None:
    """Yahoo ticker to Longbridge ticker: NVDA → NVDA.US, 0700.HK → 700.HK, ^HSI → HSI.HK. None for other indices."""
    if yahoo == "^HSI":
        return "HSI.HK"
    if yahoo.endswith(".HK"):
        return yahoo.lstrip("0")
    if yahoo.isalpha():
        return f"{yahoo}.US"
    return None


def quotes(yahoo_symbols: list[str]) -> dict[str, dict]:
    """``{Yahoo ticker: {last, prev, date, volume}}``; tickers without a quote are left out."""
    mapping = {to_longbridge(s): s for s in yahoo_symbols if to_longbridge(s)}
    if not available() or not mapping:
        return {}
    try:
        result = _quote_ctx().quote(list(mapping))
    except Exception as e:
        print(t("longbridge.quotes_failed", error=type(e).__name__), flush=True)
        return {}
    return {mapping[q.symbol]: {"last": float(q.last_done), "prev": float(q.prev_close),
                                "date": q.timestamp.date() if isinstance(q.timestamp, dt.datetime) else None,
                                "volume": int(q.volume)}
            for q in result if q.symbol in mapping and float(q.last_done) > 0}


def news(symbol: str) -> list:
    """News for a ticker in Longbridge format (NVDA.US, 700.HK)."""
    return _content_ctx().news(symbol) if available() else []
