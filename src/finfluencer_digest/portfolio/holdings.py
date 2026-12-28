"""What is held: ticker formats, currencies, and the holdings files kept next to config.yaml.

``portfolio/*.json``  one snapshot per broker account
``manual_file``       a hand-edited YAML table for everything else (the name is set in the config)
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import NamedTuple

import yaml
import yfinance as yf

from ..i18n import t

HKD_PER_USD_FALLBACK = 7.8  # the Hong Kong dollar is pegged, so this is close enough when no rate is available


class Portfolio(NamedTuple):
    """Everything the holdings files say. Cash and funds are in US dollars."""

    positions: list[dict]
    cash: float
    funds: float
    sources: list[tuple[str, str]]  # (broker, date of its data)


def _split_market(symbol: str) -> tuple[str, str]:
    code = symbol.upper().lstrip("$")
    return (code[:-3], code[-2:]) if code.endswith((".US", ".HK")) else (code, "")


def yahoo_symbol(symbol: str) -> str:
    """Longbridge format to Yahoo format: NVDA.US → NVDA, 700.HK and 00700.HK → 0700.HK, BRK.B.US → BRK-B."""
    code, market = _split_market(symbol)
    if market == "HK":
        return code.lstrip("0").zfill(4) + ".HK"
    return code.replace(".", "-")


def base_symbol(symbol: str) -> str:
    """The bare ticker, comparable with what commentators say: NVDA.US → NVDA, 00700.HK → 700, BRK-B → BRK.B.

    Different tickers of one company (GOOGL and GOOG) are merged separately, by ``aggregate.canonical_symbol``.
    """
    code, _ = _split_market(symbol)
    return code.replace("-", ".").replace("/", ".").lstrip("0") or "0"


def hkd_per_usd() -> float:
    try:
        return float(yf.Ticker("HKD=X").history(period="5d")["Close"].iloc[-1])
    except Exception:
        return HKD_PER_USD_FALLBACK


def to_usd(amount: float, currency: str, fx: float) -> float:
    return amount / fx if currency == "HKD" else amount


def load_holdings(pcfg: dict, fx: float, root: Path) -> Portfolio:
    """Read every holdings file under ``root``.

    ``funds`` in a snapshot are money-market and bond funds. They have no live quote, so they count at the net asset
    value stored in the snapshot: ``{name, units, nav, currency}``.
    """
    positions, cash, funds, sources = [], 0.0, 0.0, []
    for path in sorted((root / "portfolio").glob("*.json")):
        snapshot = json.loads(path.read_text(encoding="utf-8"))
        broker = snapshot["broker"]
        sources.append((broker, snapshot["as_of"]))
        cash += to_usd(snapshot.get("total_cash", 0), snapshot.get("currency", "USD"), fx)
        funds += sum(to_usd(fund["units"] * fund["nav"], fund["currency"], fx) for fund in snapshot.get("funds") or [])
        positions += [{**p, "broker": broker} for p in snapshot["positions"]]

    manual_path = root / pcfg["manual_file"]
    if manual_path.exists():
        manual = yaml.safe_load(manual_path.read_text(encoding="utf-8")) or {}
        broker = manual.get("broker", t("portfolio.manual_broker"))
        sources.append((broker, str(manual.get("updated", ""))))
        cash += sum(to_usd(amount, currency, fx) for currency, amount in (manual.get("cash") or {}).items())
        positions += [{**p, "broker": broker} for p in manual.get("positions") or []]
    return Portfolio(positions, cash, funds, sources)
