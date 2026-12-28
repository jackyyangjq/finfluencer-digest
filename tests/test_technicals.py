"""Indicator values, and when each of them is worth a mention."""
import pytest

pytest.importorskip("pandas")  # needs the [portfolio] extra

import numpy as np
import pandas as pd
from portfolio_samples import make_indicators

from finfluencer_digest import i18n
from finfluencer_digest.portfolio.technicals import brief, compute, describe, pct


def history(close, volume=1000.0):
    index = pd.bdate_range("2025-06-02", periods=len(close))
    return pd.DataFrame({"Close": close, "Volume": volume}, index=index)


def test_compute_basic_fields():
    close = np.linspace(100, 160, 320)
    ind = compute(history(close))
    assert ind["last"] == 160.0 and ind["r1d"] > 0 and ind["vol_ratio"] == 1.0
    assert ind["ma"][200] == pytest.approx(close[-200:].mean())
    assert ind["range52w"] == (close[-252:].min(), 160.0)


def test_rsi_of_a_noisy_rising_series():
    steps = np.random.default_rng(0).normal(0.2, 1.5, 320)  # rises and falls, so that the RSI is not a division by zero
    assert 0 < compute(history(100 + np.cumsum(steps)))["rsi"] < 100


def test_short_history_leaves_long_indicators_empty():
    ind = compute(history(np.linspace(100, 110, 30)))
    assert ind["ma"][20] and ind["ma"][200] is None
    assert not any("average" in fact for fact in brief(ind))


def test_partial_or_missing_volume_is_not_compared():
    hist = history(np.arange(100.0, 130.0))
    assert compute(hist)["vol_ratio"] == 1.0
    assert compute(hist, intraday=True)["vol_ratio"] is None, "a session in progress has only part of its volume"
    hist.iloc[-1, hist.columns.get_loc("Volume")] = 0
    assert compute(hist)["vol_ratio"] is None, "no volume from the source is not the same as quiet trading"


def test_brief_mentions_only_what_stands_out():
    trend = "Mixed moving averages, long-term trend fairly strong"
    assert brief(make_indicators()) == [trend]
    assert brief(make_indicators(rsi=75.0, macd_cross_days=2, vol_ratio=2.3)) == [
        trend, "RSI 75, overbought", "MACD bullish crossover 2 trading days ago", "Volume 2.3x the 20-day average"]
    assert brief(make_indicators(rsi=29.0, macd_cross_days=5, vol_ratio=1.9)) == [trend, "RSI 29, oversold"]


@pytest.mark.parametrize(("days", "text"), [
    (0, "MACD bullish crossover in the latest session"), (1, "MACD bullish crossover 1 trading day ago")])
def test_recent_crossovers(days, text):
    assert brief(make_indicators(macd_cross_days=days))[-1] == text


@pytest.mark.parametrize(("averages", "en", "zh"), [
    ((98, 95, 90), "Averages in bullish alignment, uptrend", "多头排列，上升趋势"),
    ((102, 105, 110), "Averages in bearish alignment, downtrend", "空头排列，下降趋势"),
    ((95, 98, 90), "Above all moving averages, trend fairly strong", "站上全部均线，趋势偏强"),
    ((105, 102, 110), "Below all moving averages, trend fairly weak", "跌破全部均线，趋势偏弱"),
    ((98, 102, 110), "Mixed moving averages, long-term trend fairly weak", "均线交织，长期偏弱"),
])
def test_trend_in_both_languages(averages, en, zh):
    ind = make_indicators(ma=dict(zip((20, 50, 200), averages, strict=True)))
    assert brief(ind) == [en]
    i18n.use("zh")
    assert brief(ind) == [zh]


def test_describe_explains_every_indicator():
    assert describe(make_indicators(macd_cross_days=3)) == {
        "trend": "Mixed averages: the price is above the 20-day average (98.00), below the 50-day average (102.00) and "
                 "above the 200-day average (90.00); the long-term trend is fairly strong",
        "RSI": "55, neutral range (30-70)",
        "momentum": "MACD is above its signal line, so short-term momentum is fairly strong; "
                    "bullish crossover 3 trading days ago",
        "volume": "Last session at 1.0x the 20-day average: normal"}


def test_missing_values_are_marked():
    assert (pct(0.0123), pct(None)) == ("+1.2%", "n/a")
