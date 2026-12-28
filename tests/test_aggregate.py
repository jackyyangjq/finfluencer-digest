"""Counting stances: which tickers are one stock, and what is consensus or disagreement."""
import pytest

from finfluencer_digest import i18n
from finfluencer_digest.aggregate import (
    call_rows,
    canonical_symbol,
    norm_symbol,
    stance_code,
    stance_label,
    stance_roster,
    stock_mentions,
    symbol_aliases,
)
from finfluencer_digest.schemas import StockView, VideoSummary


def summary(*stocks):
    return VideoSummary(is_market_related=True, one_line="x", main_points=[], key_facts=[], risks=[],
                        stocks=[StockView(symbol=s, name=n, stance=st, reason="r") for s, n, st in stocks])


def test_norm_symbol_strips_dollar_and_case():
    assert norm_symbol(" $nvda ") == "NVDA"
    assert norm_symbol("") == ""


@pytest.mark.parametrize("language", i18n.LANGUAGES)
def test_stances_are_understood_in_both_languages_whatever_the_active_one(language):
    i18n.use(language)
    assert [stance_code(s) for s in ("bullish", "Bearish", "NEUTRAL")] == ["bullish", "bearish", "neutral"]
    assert [stance_code(s) for s in ("看多", "看空", "中性")] == ["bullish", "bearish", "neutral"]
    assert stance_code("cautiously optimistic") == stance_code("") == "neutral"


def test_stance_label_is_in_the_active_language():
    assert stance_label("bullish") == "bullish"
    i18n.use("zh")
    assert stance_label("bullish") == "看多"


def test_stock_mentions_counts_each_commentator_once_per_stance():
    results = [
        ({"channel": "A"}, summary(("NVDA", "NVIDIA", "bullish"), ("nvda", "NVIDIA", "bullish"))),
        ({"channel": "B"}, summary(("NVDA", "", "bearish"), ("TSLA", "Tesla", "no idea"))),
    ]
    m = stock_mentions(results)
    assert m["NVDA"]["bullish"] == ["A"] and m["NVDA"]["bearish"] == ["B"] and m["NVDA"]["name"] == "NVIDIA"
    assert m["TSLA"]["neutral"] == ["B"], "an unknown stance counts as neutral"
    assert m["NVDA"]["reasons"] == [("A", "bullish", "r"), ("A", "bullish", "r"), ("B", "bearish", "r")]


def test_stock_mentions_merges_same_company_into_one_row():
    results = [({"channel": "A"}, summary(("GOOGL", "Alphabet", "bullish"))),
               ({"channel": "B"}, summary(("GOOG", "Alphabet", "bearish")))]
    m = stock_mentions(results)
    assert list(m) == ["GOOG"] and m["GOOG"]["bullish"] == ["A"] and m["GOOG"]["bearish"] == ["B"]


def test_merged_index_funds_are_shown_under_the_index_name():
    results = [({"channel": "A"}, summary(("VOO", "Vanguard S&P 500 ETF", "bullish")))]
    assert stock_mentions(results)["SPY"]["name"] == "S&P 500"
    i18n.use("zh")
    assert stock_mentions(results)["SPY"]["name"] == "标普500"


def test_call_rows_drop_empty_symbols_and_keep_the_stance_as_returned():
    results = [({"channel": "A", "id": "v1"}, summary(("", "x", "bullish"), ("$qqq", "Nasdaq-100", "Neutral"),
                                                      ("GOOGL", "谷歌", "看多")))]
    rows = call_rows("2026-09-23", results)
    assert rows[0] == {"date": "2026-09-23", "channel": "A", "video_id": "v1", "symbol": "QQQ", "name": "Nasdaq-100",
                       "stance": "Neutral", "reason": "r"}
    assert [(r["symbol"], r["stance"]) for r in rows[1:]] == [("GOOGL", "看多")]


def test_canonical_symbol_merges_share_classes():
    assert canonical_symbol("googl") == "GOOG" and canonical_symbol("$GOOG") == "GOOG"
    assert {canonical_symbol(s) for s in ("BRK.A", "BRK-B", "brk/b", "BRK.B")} == {"BRK.B"}
    assert canonical_symbol("NVDA") == "NVDA"


def test_symbol_aliases_from_config_add_and_override():
    aliases = symbol_aliases({"symbol_aliases": {"goog": "GOOGL", "FB": "META"}})
    assert canonical_symbol("GOOG", aliases) == "GOOGL" and canonical_symbol("GOOGL", aliases) == "GOOGL"
    assert canonical_symbol("FB", aliases) == "META" and canonical_symbol("BRK-B", aliases) == "BRK.B"
    assert symbol_aliases({}) == symbol_aliases(None)


def test_commentator_on_both_sides_does_not_count_in_the_roster():
    def m(bullish, bearish):
        return {"bullish": bullish, "bearish": bearish, "neutral": []}
    roster = stance_roster({"SPY": m(["A"], ["A"]), "PTC": m(["A", "B", "C"], ["A"]), "NVDA": m(["A"], ["B"])})
    assert roster == {"consensus": {"PTC": {"bullish": ["B", "C"]}},
                      "disagreements": {"NVDA": {"bullish": ["A"], "bearish": ["B"]}}}
