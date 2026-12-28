"""Repairing Yahoo's daily history, and turning quotes into dollar values."""
import datetime as dt

import pytest

pytest.importorskip("pandas")  # needs the [portfolio] extra

import pandas as pd
from portfolio_samples import TODAY, make_holding, make_quote

from finfluencer_digest.portfolio import market_data
from finfluencer_digest.portfolio.market_data import (
    fill_missing_days,
    next_earnings,
    previous_close,
    returns,
    stock_quote,
    with_latest,
)


def daily(*rows):
    index = pd.DatetimeIndex([pd.Timestamp(day, tz="America/New_York") for day, _ in rows])
    return pd.DataFrame({"Close": [close for _, close in rows], "Volume": [1000.0] * len(rows)}, index=index)


class FakeTicker:
    """Serves fixed 30-minute bars and counts the requests."""

    def __init__(self, *bars):
        self.bars, self.calls = bars, 0

    def history(self, **kwargs):
        self.calls += 1
        return daily(*self.bars)


@pytest.mark.parametrize("hist", [
    pytest.param(daily(("2026-12-21", 100.0), ("2026-12-22", None), ("2026-12-23", 96.0)), id="empty close"),
    pytest.param(daily(("2026-12-21", 100.0), ("2026-12-23", 96.0)), id="no row"),
])
def test_missing_day_is_filled_from_intraday_bars(hist):
    ticker = FakeTicker(("2026-12-22 14:30", 97.0), ("2026-12-22 15:30", 95.0), ("2026-12-23 15:30", 96.1))
    df = fill_missing_days(ticker, hist, dt.date(2026, 12, 24))
    assert list(df["Close"]) == [100.0, 95.0, 96.0]
    assert previous_close(df) == 95.0
    assert pd.isna(df["Volume"].iloc[1]), "the volume of the bars is incomplete and must not be used"


def test_missing_latest_day_does_not_look_like_a_holiday():
    hist = daily(("2026-12-18", 99.0), ("2026-12-21", 100.0))  # the row of 22 December has not arrived
    df = fill_missing_days(FakeTicker(("2026-12-22 15:30", 95.0)), hist, dt.date(2026, 12, 23))
    assert df["Close"].iloc[-1] == 95.0 and previous_close(df) == 100.0


@pytest.mark.parametrize("hist", [
    pytest.param(daily(("2026-12-21", 100.0), ("2026-12-22", None), ("2026-12-23", 96.0)), id="empty close"),
    pytest.param(daily(("2026-12-21", 100.0), ("2026-12-23", 96.0)), id="no row"),
])
def test_gap_that_cannot_be_filled_hides_the_daily_change(hist):
    assert previous_close(fill_missing_days(FakeTicker(), hist, dt.date(2026, 12, 24))) is None


def test_complete_history_needs_no_extra_request():
    ticker = FakeTicker()
    hist = daily(("2026-12-18", 99.0), ("2026-12-21", 100.0), ("2026-12-22", 95.0))
    assert previous_close(fill_missing_days(ticker, hist, dt.date(2026, 12, 23))) == 100.0
    assert ticker.calls == 0


def test_live_quote_replaces_or_extends_the_last_close():
    hist = daily(("2026-12-21", 100.0), ("2026-12-22", 95.0))
    live = {"last": 97.0, "volume": 10, "date": dt.date(2026, 12, 22)}
    assert list(with_latest(hist, live)["Close"]) == [100.0, 97.0]
    assert list(with_latest(hist, {**live, "date": dt.date(2026, 12, 23)})["Close"]) == [100.0, 95.0, 97.0]


class Unavailable:
    """A ticker whose every request fails."""

    def __init__(self, symbol):
        pass

    def __getattr__(self, name):
        raise ConnectionError(name)


class Listed(Unavailable):
    """A stock with complete prices and ratings, but no earnings calendar."""

    analyst_price_targets = {"mean": 120.0, "low": 90.0, "high": 150.0}
    recommendations_summary = pd.DataFrame([{"strongBuy": 3, "buy": 4, "hold": 2, "sell": 1, "strongSell": 0}])
    info = {"quoteType": "EQUITY", "forwardPE": 20.0, "trailingPE": None}

    def history(self, period, **kwargs):
        days = pd.bdate_range(end=pd.Timestamp.now("America/New_York").normalize(), periods=30)
        return pd.DataFrame({"Close": [100.0 + i for i in range(30)], "Volume": 1000.0}, index=days)


def test_stock_quote_keeps_what_is_available(monkeypatch):
    monkeypatch.setattr(market_data.yf, "Ticker", Listed)
    quote = stock_quote("NVDA", None)
    assert (quote.last, quote.previous_close, quote.source) == (129.0, 128.0, "Yahoo Finance")
    assert quote.analysts == {"mean": 120.0, "low": 90.0, "high": 150.0, "buy": 7, "hold": 2, "sell": 1}
    assert quote.valuation == {"forwardPE": 20.0} and quote.earnings is None
    live = {"last": 131.0, "prev": 129.5, "date": quote.price_date, "volume": 5}
    quote = stock_quote("NVDA", live)
    assert (quote.last, quote.previous_close, quote.source) == (131.0, 129.5, "Longbridge")


def test_funds_have_no_valuation(monkeypatch):
    fund = type("Fund", (Listed,), {"info": {"quoteType": "ETF", "trailingPE": 9.0}})
    monkeypatch.setattr(market_data.yf, "Ticker", fund)
    assert stock_quote("QQQ", None).valuation == {}


def test_returns_of_an_index_or_none_when_it_cannot_be_read(monkeypatch):
    monkeypatch.setattr(market_data.yf, "Ticker", Listed)
    index = returns("SPY", None)
    assert (index["last"], round(index["r1d"], 6), round(index["r1m"], 6)) == (
        129.0, round(129 / 128 - 1, 6), round(129 / 108 - 1, 6))
    monkeypatch.setattr(market_data.yf, "Ticker", Unavailable)
    assert returns("SPY", None) is None


@pytest.mark.parametrize(("market", "now", "trading"), [
    ("US", "2026-11-18 14:29", False), ("US", "2026-11-18 14:30", True), ("US", "2026-11-18 21:00", False),
    ("HK", "2026-11-18 01:30", True), ("HK", "2026-11-18 08:10", False), ("US", "2026-11-21 15:00", False)])
def test_trading_hours(monkeypatch, market, now, trading):
    class Clock(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromisoformat(now).replace(tzinfo=dt.UTC).astimezone(tz)

    monkeypatch.setattr(market_data.dt, "datetime", Clock)
    assert market_data.trading_now(market) is trading


def test_next_earnings_skips_past_dates():
    assert next_earnings([dt.date(2026, 10, 20), dt.date(2027, 1, 27)], TODAY) == dt.date(2027, 1, 27)
    assert next_earnings([dt.date(2026, 10, 20)], TODAY) is None
    assert next_earnings([TODAY], TODAY) == TODAY


def test_revalue_converts_hong_kong_dollars_and_leaves_unknowns_empty():
    unpriced = {"value": None, "gain": None, "gain_pct": None, "day_change": None}
    h = make_holding("700.HK", currency="HKD", quantity=78, cost_price=80.0, **unpriced)
    h.revalue(fx=7.8)
    assert (round(h.value, 6), round(h.gain, 6), h.gain_pct, round(h.day_change, 6)) == (1000.0, 200.0, 0.25, 10.0)

    h = make_holding(cost_price=None, quote=make_quote(previous_close=None), **unpriced)
    h.revalue(fx=7.8)
    assert (h.value, h.gain, h.gain_pct, h.day_change) == (1000.0, None, None, None)
