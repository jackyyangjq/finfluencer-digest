"""Risk flags, summary lines, holding cards and the assembled portfolio section."""
import datetime as dt
import json
from types import SimpleNamespace

import pytest

pytest.importorskip("pandas")  # needs the [portfolio] extra

from portfolio_samples import PCFG, TODAY, make_holding, make_quote

from finfluencer_digest import i18n
from finfluencer_digest.config import LOCAL_TZ
from finfluencer_digest.portfolio import news, report
from finfluencer_digest.portfolio.analysis import HoldingAnalysis
from finfluencer_digest.portfolio.report import (
    build_section,
    card,
    day_summary,
    market_line,
    previous_digest_date,
    risk_flags,
    stale_note,
)


@pytest.fixture(autouse=True)
def no_longbridge_token(monkeypatch):
    monkeypatch.delenv("LONGBRIDGE_ACCESS_TOKEN", raising=False)


# ---------- Risk flags ----------

def test_alerts_of_one_holding_share_a_line():
    h = make_holding(gain_pct=-0.5, quote=make_quote({"last": 75.0, "ma": {20: 80.0, 50: 90.0, 200: 100.0}}))
    assert risk_flags([h], {}, PCFG, TODAY) == ["**AMD**: 50% below cost; 25% below the 200-day average"]


def test_portfolio_wide_flags():
    holdings = [make_holding("NVDA.US", weight=0.34), make_holding("AMD.US", weight=0.3, gain=None, gain_pct=None)]
    assert risk_flags(holdings, {"NVDA": "AI", "AMD": "AI"}, PCFG, TODAY) == [
        '**Theme concentration**: NVDA, AMD share the theme "AI", together 64% of stock value',
        "**Missing cost price**: AMD not included in the gain versus cost (add the cost in holdings_manual.yaml)"]


def test_longbridge_token_warnings(monkeypatch):
    def flags(days):
        monkeypatch.setattr(news, "longbridge_token_expiry", lambda: TODAY + dt.timedelta(days=days))
        return risk_flags([make_holding()], {}, PCFG, TODAY)
    assert flags(15) == []
    assert flags(3)[0].startswith("**Longbridge token expiring**: valid until 10-24")
    assert flags(0)[0].startswith("**Longbridge token expired** (10-21)")
    assert flags(-6)[0].startswith("**Longbridge token expired** (10-15)")


# ---------- Summary lines ----------

def test_stale_note_names_only_outdated_sources():
    sources = [("Longbridge", "2026-10-01T09:00:00"), ("Broker A", "2026-10-15"), ("Broker B", ""),
               ("Manual", dt.date(2026, 9, 1))]
    assert "(Longbridge: 20 days old, Manual: 50 days old)" in stale_note(sources, TODAY, 14)
    assert stale_note(sources, TODAY, 60) == ""


def test_day_summary_does_not_present_yesterday_as_today():
    us = make_holding("NVDA.US", day_change=210.0)
    hk = make_holding("700.HK", day_change=-19.0, quote=make_quote(intraday=True))
    hk_unknown = make_holding("700.HK", quote=make_quote(intraday=True))
    assert day_summary([us, hk]) == "Latest session (Hong Kong still trading): +$191"
    assert day_summary([hk]) == "Today so far: -$19"
    assert day_summary([us]) == "Latest session: +$210"
    assert day_summary([us, hk_unknown]) == "Latest session: +$210 (excluding 0700.HK, previous close missing)"
    assert day_summary([]).startswith("No new prices") and day_summary([hk_unknown]).startswith("No new prices")
    i18n.use("zh")
    assert day_summary([us, hk]) == "最近一个交易日（港股为今天盘中） +$191"


def test_market_line_reads_the_vix_as_a_level():
    returns = {"SPY": {"last": 600.0, "r1d": 0.005, "r1m": 0.021, "intraday": False}, "^VIX": {"last": 31.0}}
    market = {"S&P 500": "SPY", "VIX": "^VIX", "Unreadable": "^X"}
    assert market_line(market, returns) == ("S&P 500 +0.5% at the last close, +2.1% over 1 month; "
                                            "VIX 31.0 (usually read as panic).")
    assert market_line(market, {}) == "(Market data is currently unavailable.)"


def test_previous_digest_date(tmp_path):
    assert previous_digest_date(tmp_path / "none", TODAY) is None
    for name in ("2026-10-18", "2026-10-20", "2026-10-21", "2026-10-20-2241"):
        (tmp_path / f"{name}.md").write_text("x")
    assert previous_digest_date(tmp_path, TODAY) == dt.date(2026, 10, 20)


# ---------- Cards ----------

def view(date, channel, stance, reason):
    return {"date": date, "channel": channel, "stance": stance, "reason": reason}


def sample_holding(headline, **changes):
    return make_holding(
        gain_pct=-0.2, **changes,
        news=[{"source": "Reuters", "date": "2026-10-20", "title": headline}],
        quote=make_quote(analysts={"buy": 30, "hold": 8, "sell": 2, "mean": 120.0, "low": 80.0, "high": 150.0},
                         valuation={"forwardPE": 25.0, "trailingPE": 30.0}, earnings=TODAY))


def test_full_card_in_english():
    analysis = HoldingAnalysis(
        symbol="AMD", theme="Chips",
        good_news=["New processor launched (10-20 Reuters)", "One too many (10-20 Reuters)"],
        bad_news=["Regulator imposes a fine (10-19 Invented Times)"],
        bull_points=["Orders are rising.", "Costs are under control.", "One too many"],
        bear_points=["Heavy spending."],
        watch=["Support at 90", "Guidance", "One too many"], lean="leaning bullish",
        lean_reason="Earnings growth outweighs the spending.")
    views = [view("2026-10-17", "Channel A", "bearish", "an older view that no longer counts"),
             view("2026-10-18", "Channel A", "bullish", "x"), view("2026-10-19", "Channel B", "neutral", "y"),
             view("2026-10-21", "Channel C", "bullish", "a new product cycle")]
    h = sample_holding("New processor launched")
    title, blank, *body, end = card(h, {"r1m": -0.003}, views, analysis, 7, TODAY)
    assert title == "### AMD AMD | $100.00 (10-19 close, +1.0%) | leaning bullish"
    assert (blank, end) == ("", "")
    assert body == [
        "- **Data:** 1 month +6.0%, outperformed SPY by 6.3 pp; Broker A: 10 shares at $125.00, -20.0%; "
        "Mixed moving averages, long-term trend fairly strong; Analysts: 30 of 40 rate it a buy, mean target +20.0%; "
        "Forward P/E 25.0; Earnings 10-21",
        "- **Bull case:** Orders are rising; Costs are under control",
        "- **Bear case:** Heavy spending",
        "- **News:** Positive: New processor launched (10-20 Reuters)",
        "- **Commentators:** 2 bullish, 1 neutral in the last 7 days; today Channel C (bullish): a new product cycle",
        "- **Watch:** Support at 90; Guidance",
        "- **Bottom line:** Earnings growth outweighs the spending.",
    ]


def test_full_card_in_chinese():
    i18n.use("zh")
    analysis = HoldingAnalysis(
        symbol="AMD", theme="芯片", good_news=["新品发布（10-20 Reuters）", "多余一条（10-20 Reuters）"],
        bad_news=["监管罚款（10-19 编造来源）"], bull_points=["甲", "乙", "丙"], bear_points=["丁。"],
        watch=["守住 90", "财报指引", "多余"], lean="偏多", lean_reason="证据偏多")
    views = [view("2026-10-17", "甲", "bearish", "旧看法不再计数"), view("2026-10-18", "甲", "bullish", "x"),
             view("2026-10-19", "乙", "neutral", "y"), view("2026-10-21", "丙", "bullish", "新品周期")]
    title, _, *body, _ = card(sample_holding("t", broker="甲券商"), {"r1m": -0.003}, views, analysis, 7, TODAY)
    assert title == "### AMD AMD｜$100.00（10-19 收盘，+1.0%）｜偏多"
    assert body == [
        "- **数据**：1 个月 +6.0%，跑赢 SPY 6.3 个百分点；甲券商 10 股，成本 $125.00，-20.0%；均线交织，长期偏强；"
        "分析师 30/40 买入，均价目标 +20.0%；预期市盈率 25.0 倍；财报 10-21",
        "- **看多**：甲；乙",
        "- **看空**：丁",
        "- **新闻**：利好 新品发布（10-20 Reuters）",
        "- **博主**：近 7 天 2 看多、1 中性；今天 丙（看多）：新品周期",
        "- **要盯**：守住 90；财报指引",
        "- **结论**：证据偏多",
    ]


def test_card_without_analysis_shows_data_and_headlines():
    views = [view("2026-10-19", "Channel B", "neutral", "y")]  # nothing new today, so the commentators are left out
    title, _, *body, _ = card(sample_holding("Headline"), None, views, None, 7, TODAY)
    assert title == "### AMD AMD | $100.00 (10-19 close, +1.0%)"
    assert body[0].startswith("- **Data:** 1 month +6.0%; Broker A: 10 shares")
    assert body[1:] == ["- **News:** 10-20 Reuters: Headline"]


def test_a_stance_outside_the_three_labels_is_shown_but_not_counted():
    odd = view("2026-10-21", "Channel A", "cautiously optimistic", "x")
    holding = make_holding()
    assert ("- **Commentators:** 1 bullish in the last 7 days; today Channel A (cautiously optimistic): x"
            in card(holding, None, [view("2026-10-20", "Channel B", "bullish", "y"), odd], None, 7, TODAY))
    assert ("- **Commentators:** no clear stance in the last 7 days; today Channel A (cautiously optimistic): x"
            in card(holding, None, [odd], None, 7, TODAY))


def test_card_without_a_price():
    assert card(make_holding(quote=None), None, [], None, 7, TODAY) == [
        "### AMD AMD", "", "(Market data is currently unavailable.)", ""]


# ---------- The whole section ----------

@pytest.fixture
def section(monkeypatch, tmp_path):
    """Builds the section for two holdings, with market data, news and Gemini replaced by fixed values."""
    today = dt.datetime.now(LOCAL_TZ).date()
    monkeypatch.setattr(report, "hkd_per_usd", lambda: 7.8)
    monkeypatch.setattr(report.longbridge, "quotes", lambda symbols: {})
    monkeypatch.setattr(report, "returns", lambda symbol, live: {"last": 1.0, "r1d": 0.01, "r1m": 0.02})
    monkeypatch.setattr(report.news, "collect", lambda *args: [])
    (tmp_path / "portfolio").mkdir()
    (tmp_path / "digests").mkdir()

    def build(ask, *, positions=("AMD.US", "NVDA.US"), priced=(0, 0), last_digest=None):
        quotes = {report.yahoo_symbol(s): make_quote(price_date=today - dt.timedelta(days=d))
                  for s, d in zip(positions, priced, strict=False)}
        monkeypatch.setattr(report, "stock_quote", lambda yahoo, live: quotes[yahoo])
        rows = [{"symbol": s, "name": s[:-3], "quantity": n, "cost_price": 80.0} for n, s in enumerate(positions, 1)]
        snapshot = {"broker": "Broker A", "as_of": f"{today}T09:00:00", "total_cash": 50, "positions": rows}
        (tmp_path / "portfolio" / "a.json").write_text(json.dumps(snapshot), encoding="utf-8")
        if last_digest:
            (tmp_path / "digests" / f"{last_digest}.md").write_text("x")
        return build_section({"synth_models": ["m"], "portfolio": PCFG}, ask, [], holdings_root=tmp_path)
    return build


def reply_with_leans(models, *, label, contents, config):
    items = [{"symbol": s, "theme": s, "good_news": [], "bad_news": [], "bull_points": [], "bear_points": [],
              "watch": [], "lean": "mixed", "lean_reason": f"Reason {s}."} for s in ("AMD", "NVDA")]
    return SimpleNamespace(parsed=config.response_schema.model_validate({"items": items}))


def unavailable(*args, **kwargs):
    raise TimeoutError


def test_section_puts_the_overview_first_and_sorts_the_table_by_weight(section):
    overview, details, held = section(reply_with_leans)
    assert overview.startswith("## Your portfolio\n\nHoldings as of: Broker A ")
    assert ("**Overview:** stocks $300, cash about $50, total about $350 (HKD converted at 7.80 per USD). "
            "Latest session: +$3; versus cost: +$60 (+25.0%).") in overview
    assert overview.index("| NVDA | $100.00 | +25.0% (+$40) | 67% | mixed |") < overview.index("| AMD |")
    assert details.index("### AMD") < details.index("### NVDA"), "cards keep the order of the holdings file"
    assert "**Bottom line:** Reason NVDA." in details
    assert details.rstrip().endswith("not a recommendation to buy or sell.")
    assert held == {"AMD", "NVDA"}


def test_section_survives_a_failed_analysis(section, capsys):
    overview, details, _ = section(unavailable)
    assert "| NVDA | $100.00 | +25.0% (+$40) | 67% | n/a |" in overview
    assert "(The evidence analysis failed this time; only the data is shown.)" in details and "- **Data:**" in details
    assert "Holdings analysis failed (TimeoutError)" in capsys.readouterr().out


def test_holdings_without_a_new_price_get_no_card(section):
    yesterday = dt.datetime.now(LOCAL_TZ).date() - dt.timedelta(days=1)
    _, details, _ = section(reply_with_leans, priced=(0, 5), last_digest=yesterday)
    assert "### AMD" in details and "### NVDA" not in details
    assert "NVDA: market closed or data source not updated, cards omitted." in details


def test_section_without_holdings(section):
    assert section(unavailable, positions=()) == ("## Your portfolio\n\n(No holdings data yet.)\n", "", set())
