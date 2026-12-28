"""What is sent to Gemini about the holdings, and which news points are trusted afterwards."""
import datetime as dt
import json
from types import SimpleNamespace

import pytest

pytest.importorskip("pandas")  # needs the [portfolio] extra

from portfolio_samples import make_holding, make_quote

from finfluencer_digest import i18n
from finfluencer_digest.portfolio.analysis import (
    analyst_text,
    analyze,
    cited_only,
    holding_payload,
    relative_text,
    valuation_payload,
)

NEWS = [{"source": "Reuters"}, {"source": "Longbridge"}]


@pytest.mark.parametrize("point", [
    "Revenue beat expectations (09-22 Reuters)",
    "Guidance cut (09-21, Reuters)",
    "Guidance cut (09-21 | Longbridge news)",
    "营收超预期（09-22 Reuters）",
    "指引下调（09-21｜Longbridge）",
])
def test_points_with_a_fetched_source_are_kept(point):
    assert cited_only([point], NEWS) == [point]


@pytest.mark.parametrize("point", ["RSI is overbought (09-22 technical indicators)", "RSI 超买（09-22 技术指标）",
                                   "No source at all", "No date (Reuters)"])
def test_points_without_a_fetched_source_are_dropped(point):
    assert cited_only([point], NEWS) == []


@pytest.mark.parametrize("citation", ["(09-22 news)", "(09-22 media)", "（09-22 新闻）"])
def test_a_generic_word_or_an_empty_source_name_vouches_for_nothing(citation):
    news = [{"source": "CBS News"}, {"source": "Google 新闻"}, {"source": ""}, {"source": None}]
    i18n.use("zh" if "新闻" in citation else "en")
    assert cited_only([f"Guidance cut {citation}", "Guidance cut (09-22 Invented Times)"], news) == []
    assert cited_only(["Guidance cut (09-22 CBS News)"], news) == ["Guidance cut (09-22 CBS News)"]


def test_full_stop_after_the_citation_is_removed():
    assert cited_only(["Revenue beat expectations (09-22 Reuters). "], NEWS) == [
        "Revenue beat expectations (09-22 Reuters)"]


def test_low_trailing_pe_comes_with_a_note():
    payload = valuation_payload({"forwardPE": 25.04, "trailingPE": 20.0})
    assert payload["forward P/E"] == 25.0 and payload["note"].startswith("trailing 12-month earnings may include")
    assert "note" not in valuation_payload({"forwardPE": 20.0, "trailingPE": 25.0})


def test_analyst_and_benchmark_sentences():
    ratings = {"buy": 1, "hold": 0, "sell": 0, "mean": 120.0, "low": 80.0, "high": 150.0}
    assert analyst_text(ratings) == "1 analyst: 1 buy, 0 hold, 0 sell; mean target 120.00, low 80.00, high 150.00"
    assert analyst_text({**ratings, "hold": 6}).startswith("7 analysts: 1 buy, 6 hold")
    assert analyst_text(None) == "no analyst coverage"
    assert analyst_text({**ratings, "low": None}).endswith("mean target 120.00, low —, high 150.00")
    assert relative_text(make_holding(), {"r1m": 0.08}).endswith("the stock underperformed by 2.0 percentage points")
    assert relative_text(make_holding(), None) == "no data"


@pytest.mark.parametrize(("language", "news", "close"), [
    ("en", "recent news", "2026-10-19 close"), ("zh", "近7天新闻", "2026-10-19 收盘")])
def test_only_public_data_is_sent(language, news, close):
    i18n.use(language)
    item = {"date": "2026-10-18", "source": "Reuters", "title": "Title", "summary": "Summary"}
    holding = make_holding(quantity=4321, cost_price=87.65, value=432100.0, gain=53364.0, broker="Broker A",
                           news=[item], quote=make_quote(earnings=dt.date(2026, 10, 28)))
    sent = {}

    def ask(models, *, label, contents, config):
        sent.update(contents=contents, schema=config.response_schema)
        reply = {"symbol": "AMD", "theme": "AI", "good_news": [], "bad_news": [], "bull_points": [], "bear_points": [],
                 "watch": [], "lean": "mixed", "lean_reason": ""}
        return SimpleNamespace(parsed=config.response_schema.model_validate({"items": [reply]}))

    payload = holding_payload(holding, {"r1m": 0.01}, [])
    analyses = analyze(ask, {"synth_models": ["m"]}, [payload])
    assert analyses["AMD"].theme == "AI"
    assert json.dumps(payload, ensure_ascii=False) in sent["contents"]
    assert news in payload and close in sent["contents"] and "2026-10-28" in sent["contents"]
    for private in ("4321", "87.65", "432100", "53364", "Broker A"):
        assert private not in sent["contents"], f"{private} must not leave the machine"
    fields = sent["schema"].model_json_schema()["$defs"]["HoldingAnalysis"]["properties"]
    assert fields["lean"]["description"] == i18n.t("schema.HoldingAnalysis.lean")
