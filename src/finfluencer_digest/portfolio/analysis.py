"""The one Gemini call of the portfolio section: sort the evidence on each holding and give it a theme.

Only public data is sent (prices, indicators, ratings, news, commentators' views), never quantities, costs or amounts.
"""
from __future__ import annotations

import datetime as dt
import json
import re

from pydantic import BaseModel

from ..i18n import prompt, t
from ..schemas import localized
from ..summarize import reply_config
from . import technicals
from .commentary import view_text
from .holdings import base_symbol
from .market_data import Holding
from .technicals import pct


# No docstrings on the two models: pydantic would send them to Gemini as part of the response schema.
class HoldingAnalysis(BaseModel):
    symbol: str
    theme: str
    good_news: list[str]
    bad_news: list[str]
    bull_points: list[str]
    bear_points: list[str]
    watch: list[str]
    lean: str
    lean_reason: str


class Analyses(BaseModel):
    items: list[HoldingAnalysis]


# "(09-22 Reuters)" at the end of a point. The brackets and the bar may be ASCII or fullwidth.
CITATION = re.compile(r"[(\uff08]\s*\d{1,2}-\d{1,2}[\s|\uff5c]*([^()\uff08\uff09]+)[)\uff09]\s*$")


def _key(name: str) -> str:
    return t(f"portfolio.payload.{name}")


def relative_text(holding: Holding, benchmark: dict | None) -> str:
    """The stock's month against its benchmark, already worked out so that the model does not have to subtract."""
    month = holding.quote.indicators["r1m"]
    if not benchmark or benchmark.get("r1m") is None or month is None:
        return _key("no_data")
    gap = (month - benchmark["r1m"]) * 100
    return t(f"portfolio.payload.{'outperformed' if gap >= 0 else 'underperformed'}", stock=pct(month),
             benchmark=holding.benchmark, sector=pct(benchmark["r1m"]), gap=f"{abs(gap):.1f}")


def analyst_text(analysts: dict | None) -> str:
    if not analysts:
        return _key("no_analysts")
    buy, hold, sell = analysts["buy"], analysts["hold"], analysts["sell"]
    mean, low, high = (f"{x:.2f}" if x else "—" for x in (analysts[k] for k in ("mean", "low", "high")))
    return t("portfolio.payload.analyst_consensus", n=buy + hold + sell, buy=buy, hold=hold, sell=sell,
             mean=mean, low=low, high=high)


def valuation_payload(valuation: dict) -> dict:
    """P/E ratios for the model. A trailing P/E below the forward one gets a warning: on its own it reads as cheap."""
    names = {"forwardPE": "forward_pe", "trailingPE": "trailing_pe"}
    out = {_key(names[k]): round(v, 1) for k, v in valuation.items()}
    forward, trailing = valuation.get("forwardPE"), valuation.get("trailingPE")
    if forward and trailing and trailing < forward:
        out[_key("valuation_note")] = _key("low_trailing_pe")
    return out


def _price_payload(holding: Holding) -> dict:
    quote, ind = holding.quote, holding.quote.indicators

    def span(name: str) -> list[float]:
        return [round(x, 2) for x in ind[name]]

    return {
        _key("last"): round(quote.last, 2),
        _key("price_time"): (t("portfolio.price_time.intraday") if quote.intraday
                             else t("portfolio.price_time.close", date=quote.price_date)),
        _key("change"): pct(quote.day_return),
        _key("five_days"): pct(ind["r5d"]),
        _key("one_month"): pct(ind["r1m"]),
        _key("year_to_date"): pct(ind["ytd"]),
        _key("range_52_weeks"): span("range52w"),
        _key("range_20_days"): span("range20"),
        _key("range_60_days"): span("range60"),
        _key("moving_averages"): {t("portfolio.payload.moving_average", days=n): round(v, 2)
                                  for n, v in ind["ma"].items() if v},
    }


def holding_payload(holding: Holding, benchmark: dict | None, views: list[dict]) -> dict:
    """The public facts about one holding, with keys and sentences in the active language."""
    quote = holding.quote
    return {
        _key("symbol"): holding.yahoo,
        _key("name"): holding.name,
        _key("price"): _price_payload(holding),
        _key("technicals"): technicals.describe(quote.indicators),
        _key("relative"): relative_text(holding, benchmark),
        _key("analysts"): analyst_text(quote.analysts),
        _key("valuation"): valuation_payload(quote.valuation),
        _key("earnings_date"): str(quote.earnings) if quote.earnings else None,
        _key("news"): [t("portfolio.payload.news_item", date=x["date"][5:], source=x["source"], title=x["title"],
                         summary=x["summary"]) for x in holding.news],
        _key("commentators"): [view_text(v) for v in views],
    }


def analyze(ask, cfg: dict, payload: list[dict]) -> dict[str, HoldingAnalysis]:
    """One request for all holdings, so that related stocks get the same theme name. Keyed by ``base_symbol``."""
    contents = prompt("holdings", today=dt.date.today().isoformat(), data=json.dumps(payload, ensure_ascii=False))
    reply = ask(cfg["synth_models"], label="portfolio", contents=contents,
                config=reply_config(cfg.get("synth_thinking"), response_mime_type="application/json",
                                    response_schema=localized(Analyses)))
    return {base_symbol(a.symbol): a for a in reply.parsed.items}


def cited_only(points: list[str], news_items: list[dict]) -> list[str]:
    """Keep the points whose closing citation names a source that was really fetched.

    This drops technical indicators passed off as news, and sources the model made up. The name may be shortened or
    extended ("Longbridge news"), but a word such as "news" alone names no source.
    """
    sources = {x["source"].lower() for x in news_items if x["source"]}
    generic = t("portfolio.not_a_source").split(", ")
    kept = []
    for point in points:
        point = point.rstrip(t("portfolio.after_citation"))
        match = CITATION.search(point)
        cited = match.group(1).strip().lower() if match else ""
        if cited and cited not in generic and any(cited in s or s in cited for s in sources):
            kept.append(point)
    return kept
