"""Reading the holdings files and translating ticker formats."""
import datetime as dt
import json

import pytest

pytest.importorskip("pandas")  # needs the [portfolio] extra

from finfluencer_digest.portfolio.holdings import base_symbol, load_holdings, yahoo_symbol

PCFG = {"manual_file": "holdings_manual.yaml"}


def test_ticker_formats():
    assert yahoo_symbol("NVDA.US") == "NVDA" and yahoo_symbol("BRK.B.US") == "BRK-B"
    assert yahoo_symbol("700.HK") == yahoo_symbol("0700.HK") == yahoo_symbol("00700.HK") == "0700.HK"
    assert base_symbol("BRK.B.US") == base_symbol("BRK-B") == "BRK.B"
    assert base_symbol("00700.HK") == "700"


def test_funds_count_at_their_net_asset_value(tmp_path):
    (tmp_path / "portfolio").mkdir()
    snapshot = {"broker": "Broker A", "as_of": "2026-10-20", "currency": "HKD", "total_cash": 78.0, "positions": [],
                "funds": [{"name": "Short-term bond fund", "units": 100, "nav": 7.8, "currency": "HKD"}]}
    (tmp_path / "portfolio" / "a.json").write_text(json.dumps(snapshot), encoding="utf-8")
    portfolio = load_holdings(PCFG, 7.8, tmp_path)
    assert (portfolio.cash, round(portfolio.funds, 6)) == (10.0, 100.0)


def test_manual_file_without_a_broker_gets_a_default_label(tmp_path):
    (tmp_path / "holdings_manual.yaml").write_text(
        "updated: 2026-10-15\ncash: {USD: 100, HKD: 78}\npositions: [{symbol: NVDA.US, quantity: 2}]", encoding="utf-8")
    portfolio = load_holdings(PCFG, 7.8, tmp_path)
    assert portfolio.positions == [{"symbol": "NVDA.US", "quantity": 2, "broker": "Manual"}]
    assert portfolio.sources == [("Manual", str(dt.date(2026, 10, 15)))]
    assert portfolio.cash == 110.0
