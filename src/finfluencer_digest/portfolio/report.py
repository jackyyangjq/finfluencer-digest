"""The portfolio section of the digest.

The overview goes to the top of the email: totals, one table row per holding, risk flags, the market. The details follow
the commentators' views: one compact card per holding. Facts and evidence only, no buy or sell advice.
"""
from __future__ import annotations

import datetime as dt
from collections import Counter, defaultdict
from collections.abc import Iterable
from pathlib import Path

from ..aggregate import STANCES, canonical_symbol, stance_label, symbol_aliases
from ..config import LOCAL_TZ
from ..i18n import join, t
from ..state import Paths
from . import longbridge, news
from .analysis import HoldingAnalysis, analyze, cited_only, holding_payload
from .commentary import blogger_views, view_text
from .holdings import Portfolio, base_symbol, hkd_per_usd, load_holdings, yahoo_symbol
from .market_data import Holding, returns, stock_quote
from .technicals import brief, pct

CURRENCY_MARK = {"USD": "$", "HKD": "HK$"}
TOKEN_WARNING_DAYS = 14


def build_section(cfg: dict, ask, today_rows: list[dict], *, holdings_root: Path) -> tuple[str, str, set[str]]:
    """Return the overview, the holding details and every ticker held.

    ``ask`` sends a request to Gemini, ``today_rows`` are today's calls (not in calls.jsonl yet), and
    ``holdings_root`` is the folder of config.yaml, where the holdings files and the call history are.
    """
    pcfg, paths = cfg["portfolio"], Paths(holdings_root)
    fx = hkd_per_usd()
    portfolio = load_holdings(pcfg, fx, holdings_root)
    if not portfolio.positions:
        return f"## {t('portfolio.title')}\n\n{t('portfolio.empty')}\n", "", set()

    today = dt.datetime.now(LOCAL_TZ).date()
    indices = {benchmark_of(yahoo_symbol(p["symbol"]), pcfg) for p in portfolio.positions}
    indices |= set(pcfg["market"].values())
    live = longbridge.quotes([yahoo_symbol(p["symbol"]) for p in portfolio.positions] + sorted(indices))
    in_file_order = price_holdings(portfolio.positions, live, pcfg, fx, previous_digest_date(paths.digest_dir, today))
    holdings = sorted(in_file_order, key=lambda h: -h.weight)
    fresh = [h for h in in_file_order if h.fresh]  # cards keep the order of the files, the table goes by weight
    index_returns = {symbol: returns(symbol, live.get(symbol)) for symbol in indices}

    aliases = symbol_aliases(cfg)
    held = {canonical_symbol(base_symbol(h.symbol), aliases): h.yahoo for h in holdings}
    views = blogger_views(held, today_rows, pcfg["blogger_days"], paths.calls_file, aliases)

    payload = [holding_payload(h, index_returns.get(h.benchmark), views.get(h.yahoo, [])) for h in fresh if h.quote]
    analyses = analyze_or_skip(ask, cfg, payload)
    flags = risk_flags(holdings, themes(holdings, analyses, pcfg), pcfg, today)
    overview = render_overview(portfolio, holdings, fresh, analyses, flags, index_returns, fx, pcfg, today)
    details = render_details(holdings, fresh, analyses, views, index_returns, pcfg, today,
                             analysis_failed=bool(payload) and not analyses)
    return overview, details, set(held.values()) | set(held)


# ---------- Gathering ----------

def _settings(yahoo: str, pcfg: dict) -> dict:
    """The optional settings of one holding: benchmark, theme, news_queries."""
    return (pcfg.get("holdings_extra") or {}).get(yahoo, {})


def benchmark_of(yahoo: str, pcfg: dict) -> str:
    return _settings(yahoo, pcfg).get("benchmark") or ("^HSI" if yahoo.endswith(".HK") else "SPY")


def previous_digest_date(digest_dir: Path, today: dt.date) -> dt.date | None:
    """Date of the last archived digest before today, or None."""
    days = [f.stem for f in digest_dir.glob("????-??-??.md") if f.stem < today.isoformat()]
    return dt.date.fromisoformat(max(days)) if days else None


def price_holdings(positions: list[dict], live: dict[str, dict], pcfg: dict, fx: float,
                   last_digest: dt.date | None) -> list[Holding]:
    """Add market data, news and dollar values to the positions, in the same order.

    A holding is fresh when its price is newer than the last digest. On a market holiday nothing has changed, so its
    card is not sent a second time.
    """
    holdings = []
    for position in positions:
        yahoo = yahoo_symbol(position["symbol"])
        print(t("portfolio.progress.holding", symbol=yahoo), flush=True)
        quote = stock_quote(yahoo, live.get(yahoo))
        queries = _settings(yahoo, pcfg).get("news_queries") or [f"{position['name']} stock"]
        holding = Holding(
            symbol=position["symbol"], name=position["name"], broker=position["broker"],
            quantity=position["quantity"], cost_price=position.get("cost_price"),
            currency=position.get("currency", "USD"), benchmark=benchmark_of(yahoo, pcfg), quote=quote,
            news=news.collect(position["symbol"], yahoo, queries, pcfg["news_days"], pcfg["news_per_stock"]),
            fresh=quote is None or quote.intraday or last_digest is None or quote.price_date >= last_digest)
        holding.revalue(fx)
        holdings.append(holding)
    total = sum(h.value or 0 for h in holdings)
    for h in holdings:
        h.weight = (h.value or 0) / total if total else 0
    return holdings


def analyze_or_skip(ask, cfg: dict, payload: list[dict]) -> dict[str, HoldingAnalysis]:
    """The analyses by ``base_symbol``; empty when the call fails, because the figures are worth sending without it."""
    if not payload:
        return {}
    try:
        return analyze(ask, cfg, payload)
    except Exception as e:
        print(t("portfolio.progress.analysis_failed", error=type(e).__name__), flush=True)
        return {}


def themes(holdings: list[Holding], analyses: dict[str, HoldingAnalysis], pcfg: dict) -> dict[str, str]:
    """Theme per ``base_symbol``. One set in the config wins over Gemini's, which can change from day to day."""
    out = {symbol: a.theme for symbol, a in analyses.items()}
    for h in holdings:
        configured = _settings(h.yahoo, pcfg).get("theme")
        if configured:
            out[base_symbol(h.symbol)] = configured
    return out


# ---------- Risk flags: fixed rules, no model involved except for theme names ----------

def risk_flags(holdings: list[Holding], theme_of: dict[str, str], pcfg: dict, today: dt.date) -> list[str]:
    flags = []
    for h in holdings:
        alerts = _holding_alerts(h, pcfg, today)
        if alerts:
            flags.append(t("portfolio.risk.holding", symbol=h.yahoo, alerts=_clauses(alerts)))
    flags += _theme_flags(holdings, theme_of, pcfg["theme_warn"])
    without_cost = [h.yahoo for h in holdings if h.gain is None]
    if without_cost:
        flags.append(t("portfolio.risk.missing_cost", symbols=join(without_cost), file=pcfg["manual_file"]))
    return flags + _token_flags(today)


def _holding_alerts(h: Holding, pcfg: dict, today: dt.date) -> list[str]:
    alerts = []
    if h.weight > pcfg["single_stock_warn"]:
        alerts.append(t("portfolio.risk.weight", weight=f"{h.weight:.0%}", limit=f"{pcfg['single_stock_warn']:.0%}"))
    if h.gain_pct is not None and h.gain_pct <= -pcfg["loss_from_cost_warn"]:
        alerts.append(t("portfolio.risk.below_cost", percent=f"{-h.gain_pct:.0%}"))
    if not h.quote:
        return alerts
    average = h.quote.indicators["ma"][200]
    if average and h.quote.last < average:
        alerts.append(t("portfolio.risk.below_average", percent=f"{1 - h.quote.last / average:.0%}"))
    earnings = h.quote.earnings
    if earnings and 0 <= (earnings - today).days <= pcfg["earnings_within_days"]:
        alerts.append(t("portfolio.risk.earnings", date=f"{earnings:%m-%d}"))
    return alerts


def _theme_flags(holdings: list[Holding], theme_of: dict[str, str], limit: float) -> list[str]:
    by_theme = defaultdict(list)
    for h in holdings:
        theme = theme_of.get(base_symbol(h.symbol))
        if theme:
            by_theme[theme].append(h)
    return [t("portfolio.risk.theme", symbols=join(h.yahoo for h in group), theme=theme, weight=f"{weight:.0%}")
            for theme, group in by_theme.items()
            if len(group) >= 2 and (weight := sum(h.weight for h in group)) > limit]


def _token_flags(today: dt.date) -> list[str]:
    expiry = news.longbridge_token_expiry()
    if not expiry or (expiry - today).days > TOKEN_WARNING_DAYS:
        return []
    return [t(f"portfolio.risk.{'token_expired' if expiry <= today else 'token_expiring'}", date=f"{expiry:%m-%d}")]


# ---------- Overview ----------

def render_overview(portfolio: Portfolio, holdings: list[Holding], fresh: list[Holding],
                    analyses: dict[str, HoldingAnalysis], flags: list[str], index_returns: dict, fx: float,
                    pcfg: dict, today: dt.date) -> str:
    stale = stale_note(portfolio.sources, today, pcfg.get("snapshot_stale_days", 14))
    return "\n".join([
        f"## {t('portfolio.title')}", "",
        _intro(portfolio.sources, holdings), "",
        *([stale, ""] if stale else []),
        _totals(portfolio, holdings, fresh, fx), "",
        t("portfolio.table.header"), "|---|---|---|---|---|",
        *(_table_row(h, analyses.get(base_symbol(h.symbol))) for h in holdings), "",
        f"### {t('portfolio.risk.title')}", "",
        *(f"- {flag}" for flag in flags or [t("portfolio.risk.none")]), "",
        f"### {t('portfolio.market.title')}", "",
        market_line(pcfg["market"], index_returns), ""])


def _intro(sources: list[tuple[str, str]], holdings: list[Holding]) -> str:
    as_of = [t("portfolio.overview.as_of", broker=broker, date=date[:16].replace("T", " ")) if date
             else t("portfolio.overview.as_of_undated", broker=broker) for broker, date in sources]
    price_sources = dict.fromkeys(h.quote.source for h in holdings if h.quote)
    return t("portfolio.overview.intro", as_of=_clauses(as_of),
             sources=join(price_sources) or t("portfolio.overview.no_prices"))


def stale_note(sources: list[tuple[str, str]], today: dt.date, max_days: int) -> str:
    """A warning when a holdings file is more than ``max_days`` old, else "". Dates that cannot be read are skipped."""
    old = []
    for broker, as_of in sources:
        try:
            age = (today - dt.date.fromisoformat(str(as_of)[:10])).days
        except ValueError:
            continue
        if age > max_days:
            old.append(t("portfolio.overview.stale_source", broker=broker, n=age))
    return t("portfolio.overview.stale", sources=join(old)) if old else ""


def _totals(portfolio: Portfolio, holdings: list[Holding], fresh: list[Holding], fx: float) -> str:
    stocks = sum(h.value or 0 for h in holdings)
    totals = t(f"portfolio.overview.{'totals_with_funds' if portfolio.funds else 'totals'}",
               stocks=money(stocks), cash=money(portfolio.cash), funds=money(portfolio.funds),
               total=money(stocks + portfolio.cash + portfolio.funds), rate=f"{fx:.2f}")
    with_cost = [h for h in holdings if h.gain is not None]
    gain, cost = sum(h.gain for h in with_cost), sum(h.value - h.gain for h in with_cost)
    if not cost:
        return t("portfolio.overview.summary", totals=totals, day=day_summary(fresh))
    return t("portfolio.overview.summary_with_gain", totals=totals, day=day_summary(fresh),
             gain=money(gain, signed=True), percent=f"{gain / cost:+.1%}")


def day_summary(fresh: list[Holding]) -> str:
    """The day's gain or loss in dollars.

    On a UK morning Hong Kong is often trading while New York has not opened yet, so the label must not present
    yesterday's US change as today's.
    """
    counted = [h for h in fresh if h.day_change is not None]
    if not counted:
        return t("portfolio.day.none")
    trading = {h.market for h in counted if h.intraday}
    if all(h.intraday for h in counted):
        label = t("portfolio.day.intraday")
    elif trading:
        markets = join(t(f"portfolio.day.market.{market}") for market in sorted(trading, reverse=True))
        label = t("portfolio.day.latest_partly_intraday", markets=markets)
    else:
        label = t("portfolio.day.latest")
    amount = money(sum(h.day_change for h in counted), signed=True)
    left_out = [h.yahoo for h in fresh if h.day_change is None]
    if left_out:
        return t("portfolio.day.change_excluding", label=label, amount=amount, symbols=join(left_out))
    return t("portfolio.day.change", label=label, amount=amount)


def _table_row(h: Holding, analysis: HoldingAnalysis | None) -> str:
    missing = t("portfolio.no_value")
    price = _price(h, h.quote.last) if h.quote else missing
    gain = missing
    if h.gain is not None:
        gain = t("portfolio.table.gain", percent=f"{h.gain_pct:+.1%}", amount=money(h.gain, signed=True))
    return f"| {h.yahoo} | {price} | {gain} | {h.weight:.0%} | {analysis.lean if analysis else missing} |"


def market_line(market: dict[str, str], index_returns: dict[str, dict | None]) -> str:
    """One sentence on the configured indices (label → Yahoo ticker). The VIX is a level, so it gets a reading."""
    parts = []
    for name, symbol in market.items():
        index = index_returns.get(symbol)
        if not index:
            continue
        if symbol == "^VIX":
            mood = "calm" if index["last"] < 20 else "tense" if index["last"] < 30 else "panic"
            parts.append(t(f"portfolio.market.vix_{mood}", name=name, level=f"{index['last']:.1f}"))
        else:
            parts.append(t(f"portfolio.market.{'intraday' if index.get('intraday') else 'close'}", name=name,
                           day=pct(index["r1d"]), month=pct(index["r1m"])))
    return t("portfolio.market.sentence", indices=_clauses(parts)) if parts else t("portfolio.market.unavailable")


# ---------- Details ----------

def render_details(holdings: list[Holding], fresh: list[Holding], analyses: dict[str, HoldingAnalysis],
                   views: dict[str, list[dict]], index_returns: dict, pcfg: dict, today: dt.date, *,
                   analysis_failed: bool) -> str:
    out = [f"## {t('portfolio.details.title')}", ""]
    if analysis_failed:
        out += [t("portfolio.details.no_analysis"), ""]
    for h in fresh:
        out += card(h, index_returns.get(h.benchmark), views.get(h.yahoo, []), analyses.get(base_symbol(h.symbol)),
                    pcfg["blogger_days"], today)
    unchanged = [h for h in holdings if not h.fresh]
    if unchanged:
        out += [f"### {t('portfolio.details.unchanged_title')}", "",
                t("portfolio.details.unchanged", symbols=join(h.yahoo for h in unchanged)), "",
                *(f"- **{h.yahoo}** {view_text(v)}" for h in unchanged for v in views.get(h.yahoo, [])
                  if v["date"] == today.isoformat()), ""]
    if analyses:
        out += [t("portfolio.details.disclaimer"), ""]
    return "\n".join(out)


def card(h: Holding, benchmark: dict | None, views: list[dict], analysis: HoldingAnalysis | None, days: int,
         today: dt.date) -> list[str]:
    """About six lines per holding: data, bull case, bear case, news, commentators, what to watch, bottom line.

    Lines with nothing to say are left out.
    """
    if not h.quote:
        return [f"### {t('portfolio.card.title', symbol=h.yahoo, name=h.name)}", "", t("portfolio.card.no_data"), ""]
    lines = [_data_line(h, benchmark)]
    if analysis and analysis.bull_points:
        lines.append(t("portfolio.card.bull", points=_points(analysis.bull_points)))
    if analysis and analysis.bear_points:
        lines.append(t("portfolio.card.bear", points=_points(analysis.bear_points)))
    lines += _news_line(h, analysis)
    lines += _commentators_line(views, days, today)
    if analysis and analysis.watch:
        lines.append(t("portfolio.card.watch", points=_points(analysis.watch)))
    if analysis and analysis.lean_reason:
        lines.append(t("portfolio.card.verdict", text=analysis.lean_reason))
    return [f"### {_card_title(h, analysis)}", "", *(f"- {line}" for line in lines), ""]


def _card_title(h: Holding, analysis: HoldingAnalysis | None) -> str:
    when = (t("portfolio.price_time.intraday") if h.intraday
            else t("portfolio.price_time.close", date=f"{h.quote.price_date:%m-%d}"))
    return t(f"portfolio.card.{'title_with_lean' if analysis else 'title_with_price'}", symbol=h.yahoo, name=h.name,
             price=_price(h, h.quote.last), when=when, change=pct(h.quote.day_return),
             lean=analysis.lean if analysis else "")


def _data_line(h: Holding, benchmark: dict | None) -> str:
    quote = h.quote
    facts = [_month_fact(h, benchmark)]
    if h.gain_pct is not None:
        facts.append(t("portfolio.card.position", broker=h.broker, n=h.quantity, cost=_price(h, h.cost_price),
                       percent=pct(h.gain_pct)))
    facts += brief(quote.indicators)
    if quote.analysts:
        buy = quote.analysts["buy"]
        facts.append(t("portfolio.card.analysts", buy=buy, n=buy + quote.analysts["hold"] + quote.analysts["sell"],
                       upside=pct(quote.analysts["mean"] / quote.last - 1)))
    if quote.valuation.get("forwardPE"):
        facts.append(t("portfolio.card.forward_pe", ratio=f"{quote.valuation['forwardPE']:.1f}"))
    elif quote.valuation.get("trailingPE"):
        facts.append(t("portfolio.card.trailing_pe", ratio=f"{quote.valuation['trailingPE']:.1f}"))
    if quote.earnings:
        facts.append(t("portfolio.card.earnings", date=f"{quote.earnings:%m-%d}"))
    return t("portfolio.card.data", facts=_clauses(facts))


def _month_fact(h: Holding, benchmark: dict | None) -> str:
    month = h.quote.indicators["r1m"]
    if not benchmark or benchmark.get("r1m") is None or month is None:
        return t("portfolio.card.month", percent=pct(month))
    gap = (month - benchmark["r1m"]) * 100
    return t(f"portfolio.card.month_{'outperformed' if gap >= 0 else 'underperformed'}", percent=pct(month),
             benchmark=h.benchmark, gap=f"{abs(gap):.1f}")


def _news_line(h: Holding, analysis: HoldingAnalysis | None) -> list[str]:
    """The best and the worst news with a verified source; without any, the two latest headlines."""
    items = []
    if analysis:
        items += [t("portfolio.card.good_news", item=x) for x in cited_only(analysis.good_news, h.news)[:1]]
        items += [t("portfolio.card.bad_news", item=x) for x in cited_only(analysis.bad_news, h.news)[:1]]
    items = items or [t("portfolio.card.headline", date=x["date"][5:], source=x["source"], title=x["title"])
                      for x in h.news[:2]]
    return [t("portfolio.card.news", items=_clauses(items))] if items else []


def _commentators_line(views: list[dict], days: int, today: dt.date) -> list[str]:
    """Only on days with a new view, so that old ones are not repeated every morning."""
    if not views or views[-1]["date"] != today.isoformat():
        return []
    latest = views[-1]
    counts = Counter({v["channel"]: v["stance"] for v in views}.values())  # the latest view of each commentator
    tally = join(t("portfolio.card.stance_count", n=counts[s], stance=stance_label(s)) for s in STANCES if counts[s])
    return [t("portfolio.card.commentators", n=days, tally=tally or t("portfolio.card.no_stance"),
              channel=latest["channel"], stance=stance_label(latest["stance"]), reason=latest["reason"])]


# ---------- Text helpers ----------

def money(amount: float, signed: bool = False) -> str:
    sign = "-" if amount < 0 else "+" if signed and amount > 0 else ""
    return f"{sign}${abs(amount):,.0f}"


def _price(h: Holding, amount: float) -> str:
    return f"{CURRENCY_MARK.get(h.currency, '')}{amount:,.2f}"


def _clauses(parts: Iterable[str]) -> str:
    return t("common.clause_separator").join(parts)


def _points(points: list[str]) -> str:
    """The first two points as one line, each without its own full stop."""
    return _clauses(p.strip().rstrip(t("portfolio.terminators")) for p in points[:2] if p.strip())
