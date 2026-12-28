"""Technical indicators from daily closes and volumes, with the reading technical analysis usually gives them.

Descriptive only: no trading advice. The numbers are computed here and the sentences come from the message catalog.
"""
from __future__ import annotations

import pandas as pd

from ..i18n import t

AVERAGES = (20, 50, 200)


def _rsi(close: pd.Series, n: int = 14) -> float:
    delta = close.diff()
    up = delta.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    down = (-delta.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return float((100 - 100 / (1 + up / down)).iloc[-1])


def compute(hist: pd.DataFrame, intraday: bool = False) -> dict:
    """All indicators for the last row of ``hist``.

    ``intraday`` says that row is still trading: its volume is partial, so it is not compared with full days.
    """
    close = hist["Close"].dropna()
    volume = hist["Volume"].reindex(close.index).fillna(0)
    volume = volume.where(volume > 0)  # zero means the source sent no volume, not that nothing traded
    last = float(close.iloc[-1])

    def change(days: int) -> float | None:
        return last / float(close.iloc[-days - 1]) - 1 if len(close) > days else None

    def span(days: int) -> tuple[float, float]:
        return float(close.tail(days).min()), float(close.tail(days).max())

    prior_years = close[close.index.year < close.index[-1].year]
    macd_line = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
    above = macd_line - macd_line.ewm(span=9, adjust=False).mean() > 0
    crossovers = [i for i in range(1, min(11, len(above))) if above.iloc[-i] != above.iloc[-i - 1]]
    average_volume, last_volume = volume.iloc[-21:-1].mean(), volume.iloc[-1]
    return {
        "last": last,
        "r1d": change(1), "r5d": change(5), "r1m": change(21),
        "ytd": last / float(prior_years.iloc[-1]) - 1 if len(prior_years) else None,
        "ma": {n: float(close.tail(n).mean()) if len(close) >= n else None for n in AVERAGES},
        "rsi": _rsi(close) if len(close) > 15 else None,
        "macd_above": bool(above.iloc[-1]),
        "macd_cross_days": crossovers[0] - 1 if crossovers else None,  # trading days since the last crossover
        "vol_ratio": (float(last_volume / average_volume)
                      if average_volume > 0 and last_volume > 0 and not intraday else None),
        "range20": span(20), "range60": span(60), "range52w": span(252),
    }


def _trend(ind: dict) -> str | None:
    """Where the price sits relative to its averages, as a catalog key; None without 200 days of history."""
    last, ma = ind["last"], ind["ma"]
    if not all(ma.values()):
        return None
    if last > ma[20] > ma[50] > ma[200]:
        return "uptrend"
    if last < ma[20] < ma[50] < ma[200]:
        return "downtrend"
    if all(last > v for v in ma.values()):
        return "above_all"
    if all(last < v for v in ma.values()):
        return "below_all"
    return "mixed_strong" if last > ma[200] else "mixed_weak"


def _crossover(ind: dict, prefix: str) -> str:
    """The last MACD crossover in words, from the ``prefix`` block of the catalog."""
    key = f"{prefix}.{'bullish' if ind['macd_above'] else 'bearish'}_crossover"
    days = ind["macd_cross_days"]
    return t(key, n=days) if days else t(f"{key}_latest")


def describe(ind: dict) -> dict[str, str]:
    """One sentence per indicator, with its usual reading, for the data sent to Gemini."""
    out = {}
    trend = _trend(ind)
    if trend:
        short, medium, long = (
            t(f"technicals.describe.average.{'above' if ind['last'] > ind['ma'][n] else 'below'}",
              days=n, value=f"{ind['ma'][n]:,.2f}") for n in AVERAGES)
        out[t("technicals.label.trend")] = t(f"technicals.describe.trend.{trend}",
                                             short=short, medium=medium, long=long)

    rsi = ind["rsi"]
    if rsi is not None:
        zone = "overbought" if rsi >= 70 else "oversold" if rsi <= 30 else "neutral"
        out[t("technicals.label.rsi")] = t(f"technicals.describe.rsi.{zone}", value=f"{rsi:.0f}")

    momentum = t(f"technicals.describe.macd.{'above' if ind['macd_above'] else 'below'}")
    if ind["macd_cross_days"] is not None:
        momentum = t("technicals.describe.macd.with_crossover", momentum=momentum,
                     crossover=_crossover(ind, "technicals.describe.macd"))
    out[t("technicals.label.momentum")] = momentum

    ratio = ind["vol_ratio"]
    if ratio is not None:
        level = "high" if ratio >= 1.5 else "low" if ratio <= 0.7 else "normal"
        out[t("technicals.label.volume")] = t(f"technicals.describe.volume.{level}", ratio=f"{ratio:.1f}")
    return out


def brief(ind: dict) -> list[str]:
    """The card version. The trend is always there; everything else only when it stands out: RSI outside 30-70,
    a MACD crossover within 5 trading days, volume at least twice its 20-day average."""
    out = []
    trend = _trend(ind)
    if trend:
        out.append(t(f"technicals.brief.trend.{trend}"))
    rsi = ind["rsi"]
    if rsi is not None and (rsi > 70 or rsi < 30):
        out.append(t(f"technicals.brief.rsi.{'overbought' if rsi > 70 else 'oversold'}", value=f"{rsi:.0f}"))
    if ind["macd_cross_days"] is not None and ind["macd_cross_days"] < 5:
        out.append(_crossover(ind, "technicals.brief.macd"))
    if ind["vol_ratio"] is not None and ind["vol_ratio"] >= 2:
        out.append(t("technicals.brief.volume", ratio=f"{ind['vol_ratio']:.1f}"))
    return out


def pct(x: float | None) -> str:
    return f"{x:+.1%}" if x is not None else t("portfolio.no_value")
