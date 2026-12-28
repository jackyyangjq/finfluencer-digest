"""The Longbridge adapter: ticker formats, usable quotes, and falling back quietly without keys or on errors."""
import datetime as dt
from types import SimpleNamespace

import pytest

pytest.importorskip("pandas")  # needs the [portfolio] extra

from finfluencer_digest.portfolio import longbridge


def quote(symbol, last, timestamp=dt.datetime(2026, 11, 17, 21, 0)):
    return SimpleNamespace(symbol=symbol, last_done=last, prev_close="199.0", timestamp=timestamp, volume=1500)


@pytest.mark.parametrize(("yahoo", "expected"), [
    ("NVDA", "NVDA.US"), ("0700.HK", "700.HK"), ("^HSI", "HSI.HK"), ("^VIX", None), ("BRK-B", None)])
def test_ticker_formats(yahoo, expected):
    assert longbridge.to_longbridge(yahoo) == expected


def test_quotes_are_keyed_by_yahoo_ticker_and_empty_ones_are_dropped(monkeypatch):
    for key in longbridge.KEYS:
        monkeypatch.setenv(key, "test")
    asked = []
    reply = [quote("NVDA.US", "203.5"), quote("700.HK", "114.4", None), quote("GOOG.US", "0"), quote("OTHER.US", "1")]
    monkeypatch.setattr(longbridge, "_quote_ctx",
                        lambda: SimpleNamespace(quote=lambda symbols: asked.extend(symbols) or reply))
    assert longbridge.quotes(["NVDA", "0700.HK", "GOOG", "^VIX"]) == {
        "NVDA": {"last": 203.5, "prev": 199.0, "date": dt.date(2026, 11, 17), "volume": 1500},
        "0700.HK": {"last": 114.4, "prev": 199.0, "date": None, "volume": 1500}}
    assert asked == ["NVDA.US", "700.HK", "GOOG.US"], "indices Longbridge does not cover are not requested"


def test_without_keys_or_on_an_error_there_are_no_quotes(monkeypatch, capsys):
    monkeypatch.delenv(longbridge.KEYS[0], raising=False)
    assert longbridge.quotes(["NVDA"]) == {} and longbridge.news("NVDA.US") == [] and capsys.readouterr().out == ""

    def expired():
        raise PermissionError("token expired")
    monkeypatch.setattr(longbridge, "available", lambda: True)
    monkeypatch.setattr(longbridge, "_quote_ctx", expired)
    assert longbridge.quotes(["NVDA"]) == {}
    assert capsys.readouterr().out == "  Longbridge: could not fetch quotes (PermissionError)\n"
