"""Sample holdings for the portfolio tests. Import only after ``pytest.importorskip("pandas")``."""
import datetime as dt

from finfluencer_digest.portfolio.market_data import Holding, Quote

TODAY = dt.date(2026, 10, 21)
PCFG = {"single_stock_warn": 0.35, "loss_from_cost_warn": 0.2, "earnings_within_days": 7, "theme_warn": 0.5,
        "manual_file": "holdings_manual.yaml", "blogger_days": 7, "news_days": 7, "news_per_stock": 15,
        "market": {"S&P 500": "SPY"}}


def make_indicators(**changes):
    return {"last": 100.0, "r1d": 0.01, "r5d": 0.0, "r1m": 0.06, "ytd": 0.1, "ma": {20: 98.0, 50: 102.0, 200: 90.0},
            "rsi": 55.0, "macd_above": True, "macd_cross_days": None, "vol_ratio": 1.0, "range20": (95.0, 105.0),
            "range60": (90.0, 110.0), "range52w": (70.0, 120.0), **changes}


def make_quote(indicators=None, **changes):
    return Quote(**{"indicators": make_indicators(**(indicators or {})), "price_date": dt.date(2026, 10, 19),
                    "intraday": False, "source": "Yahoo Finance", "previous_close": 99.0, **changes})


def make_holding(symbol="AMD.US", **changes):
    return Holding(**{"symbol": symbol, "name": "AMD", "broker": "Broker A", "quantity": 10, "cost_price": 125.0,
                      "currency": "USD", "benchmark": "SPY", "quote": make_quote(), "weight": 0.1, "value": 1000.0,
                      "gain": 50.0, "gain_pct": 0.05, **changes})
