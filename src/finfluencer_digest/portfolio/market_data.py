"""Prices, returns, analyst ratings and valuation, from Yahoo Finance with Longbridge quotes on top when available."""
from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import yfinance as yf

from ..config import LOCAL_TZ
from ..i18n import t
from . import technicals
from .holdings import to_usd, yahoo_symbol

logging.getLogger("yfinance").setLevel(logging.CRITICAL)  # it logs an error for every ETF without an earnings date

SESSIONS = {"US": ("America/New_York", dt.time(9, 30), dt.time(16, 0)),
            "HK": ("Asia/Hong_Kong", dt.time(9, 30), dt.time(16, 10))}


@dataclass
class Quote:
    """Market data of one stock."""

    indicators: dict  # technicals.compute
    price_date: dt.date
    intraday: bool
    source: str
    previous_close: float | None
    analysts: dict | None = None
    valuation: dict = field(default_factory=dict)
    earnings: dt.date | None = None

    @property
    def last(self) -> float:
        return self.indicators["last"]

    @property
    def day_return(self) -> float | None:
        return self.last / self.previous_close - 1 if self.previous_close else None


@dataclass
class Holding:
    """One position with its market data. Value and gains are in US dollars, prices in the trading currency."""

    symbol: str  # as written in the holdings file, e.g. NVDA.US or 700.HK
    name: str
    broker: str
    quantity: float
    cost_price: float | None
    currency: str
    benchmark: str
    quote: Quote | None
    news: list[dict] = field(default_factory=list)
    fresh: bool = True  # the price is newer than the previous digest
    value: float | None = None
    gain: float | None = None  # against cost
    gain_pct: float | None = None
    day_change: float | None = None
    weight: float = 0.0  # share of the total stock value

    @property
    def yahoo(self) -> str:
        return yahoo_symbol(self.symbol)

    @property
    def market(self) -> str:
        return "HK" if self.yahoo.endswith(".HK") else "US"

    @property
    def intraday(self) -> bool:
        return self.quote is not None and self.quote.intraday

    def revalue(self, fx: float) -> None:
        """Work out value and gains from the quote; whatever lacks a price, a cost or a previous close stays None."""
        price = self.quote.last if self.quote else None
        if not price:
            return
        self.value = to_usd(price * self.quantity, self.currency, fx)
        if self.cost_price:
            self.gain = to_usd((price - self.cost_price) * self.quantity, self.currency, fx)
            self.gain_pct = price / self.cost_price - 1
        if self.quote.previous_close:
            self.day_change = to_usd((price - self.quote.previous_close) * self.quantity, self.currency, fx)


def trading_now(market: str) -> bool:
    tz, start, end = SESSIONS[market]
    now = dt.datetime.now(ZoneInfo(tz))
    return now.weekday() < 5 and start <= now.time() < end


def is_intraday(yahoo: str, price_date: dt.date) -> bool:
    """Whether a price from ``price_date`` belongs to a session that is still open."""
    market = "HK" if yahoo.endswith(".HK") or yahoo == "^HSI" else "US"
    return price_date == dt.datetime.now(ZoneInfo(SESSIONS[market][0])).date() and trading_now(market)


def fill_missing_days(ticker, hist: pd.DataFrame, today: dt.date | None = None) -> pd.DataFrame:
    """Repair recent gaps in Yahoo's daily history.

    Yahoo sometimes drops a recent day (an empty close, or no row at all). The daily change would then span two
    sessions, and a missing latest day would look like a market holiday. The last trade in that day's 30-minute bars
    fills the gap; its volume is incomplete, so it stays empty. A day that cannot be filled is kept as an empty row,
    which hides the daily change. ``today`` is the date at the exchange, by default now.
    """
    if hist.empty:
        return hist
    recent = hist["Close"].tail(6)
    days = [ts.date() for ts in recent.index] + [today or dt.datetime.now(hist.index.tz).date()]
    # Weekdays between two rows. Market holidays match too and only cost one extra request.
    missing = [d.date() for a, b in zip(days, days[1:], strict=False)
               for d in pd.bdate_range(a, b, inclusive="neither")]
    if not (recent.isna().any() or missing):
        return hist
    df = hist[["Close", "Volume"]].copy()
    try:
        bars = ticker.history(period="5d", interval="30m")
        bars = bars[bars["Close"].notna()]
    except Exception:
        bars = pd.DataFrame()
    if bars.empty:  # a holiday and missing data look the same here: better no daily change than a wrong one
        for day in missing:
            df.loc[pd.Timestamp(day, tz=df.index.tz)] = [np.nan, np.nan]
        return df.sort_index()
    for day, group in bars.groupby(bars.index.date):
        ts = pd.Timestamp(day, tz=df.index.tz)
        if ts not in df.index or pd.isna(df.loc[ts, "Close"]):
            df.loc[ts, ["Close", "Volume"]] = [float(group["Close"].iloc[-1]), np.nan]
    return df.sort_index()


def previous_close(hist: pd.DataFrame) -> float | None:
    """The close before the last one, or None when a gap between the two would make the change span several days."""
    valid = hist["Close"].dropna()
    if len(valid) < 2 or hist["Close"].loc[valid.index[-2]:].isna().iloc[:-1].any():
        return None
    return float(valid.iloc[-2])


def with_latest(hist: pd.DataFrame, live: dict | None) -> pd.DataFrame:
    """History with the Longbridge quote as its last price: Yahoo sometimes lacks the latest close."""
    df = hist.loc[hist["Close"].notna(), ["Close", "Volume"]].copy()
    if live and live.get("date") and len(df):
        last_date = df.index[-1].date()
        if live["date"] > last_date:
            ts = pd.Timestamp(live["date"])
            df.loc[ts.tz_localize(df.index.tz) if df.index.tz else ts] = [live["last"], live["volume"]]
        elif live["date"] == last_date:
            df.iloc[-1, df.columns.get_loc("Close")] = live["last"]
    return df


def _analysts(ticker) -> dict | None:
    try:
        targets, summary = ticker.analyst_price_targets or {}, ticker.recommendations_summary
        if not targets.get("mean") or summary is None or not len(summary):
            return None
        current = summary.iloc[0]
        return {"mean": targets["mean"], "low": targets.get("low"), "high": targets.get("high"),
                "buy": int(current["strongBuy"] + current["buy"]), "hold": int(current["hold"]),
                "sell": int(current["sell"] + current["strongSell"])}
    except Exception:
        return None


def _valuation(ticker) -> dict:
    """P/E ratios of a company. Funds only have a trailing one, and for cyclical sectors it is lowest when profits
    peak, which reads as cheap at exactly the wrong time."""
    try:
        info = ticker.info
        if info.get("quoteType") == "ETF":
            return {}
        return {k: info[k] for k in ("forwardPE", "trailingPE") if info.get(k)}
    except Exception:
        return {}


def _earnings(ticker) -> dt.date | None:
    try:
        return next_earnings((ticker.calendar or {}).get("Earnings Date") or [], dt.datetime.now(LOCAL_TZ).date())
    except Exception:
        return None


def next_earnings(dates: list, today: dt.date) -> dt.date | None:
    """The next date from today on: Yahoo keeps returning the old one for weeks after the results are out."""
    return min((x for x in dates if isinstance(x, dt.date) and x >= today), default=None)


def stock_quote(yahoo: str, live: dict | None) -> Quote | None:
    """Everything about one stock; ``live`` is its Longbridge quote, if any. None when there is no price at all."""
    ticker = yf.Ticker(yahoo)
    hist = fill_missing_days(ticker, ticker.history(period="1y", auto_adjust=False))
    prices = with_latest(hist, live)
    if prices.empty:
        return None
    price_date = prices.index[-1].date()
    intraday = is_intraday(yahoo, price_date)
    return Quote(indicators=technicals.compute(prices, intraday), price_date=price_date, intraday=intraday,
                 source=t(f"portfolio.source.{'longbridge' if live else 'yahoo'}"),
                 previous_close=live["prev"] if live else previous_close(hist),
                 analysts=_analysts(ticker), valuation=_valuation(ticker), earnings=_earnings(ticker))


def returns(yahoo: str, live: dict | None) -> dict | None:
    """Last price, daily and one-month return of an index or benchmark; None if it cannot be read."""
    try:
        ticker = yf.Ticker(yahoo)
        hist = fill_missing_days(ticker, ticker.history(period="3mo", auto_adjust=False))
        close = with_latest(hist, live)["Close"]
        last, prev = float(close.iloc[-1]), live["prev"] if live else previous_close(hist)
        return {"last": last, "r1d": last / prev - 1 if prev else None,
                "r1m": float(last / close.iloc[-22] - 1) if len(close) > 22 else None,
                "intraday": is_intraday(yahoo, close.index[-1].date())}
    except Exception:
        return None
