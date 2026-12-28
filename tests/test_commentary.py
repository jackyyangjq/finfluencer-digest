"""Matching commentators' calls to holdings."""
import datetime as dt
import json

import pytest

pytest.importorskip("pandas")  # needs the [portfolio] extra

from finfluencer_digest import i18n
from finfluencer_digest.config import LOCAL_TZ
from finfluencer_digest.portfolio.commentary import blogger_views, view_text


def call(symbol, *, days_ago=0, channel="Channel A", video="v1", stance="bullish", reason="cheap"):
    date = dt.datetime.now(LOCAL_TZ).date() - dt.timedelta(days=days_ago)
    return {"date": date.isoformat(), "channel": channel, "video_id": video, "symbol": symbol, "stance": stance,
            "reason": reason}


def test_views_match_across_tickers_of_one_company(tmp_path):
    calls = tmp_path / "calls.jsonl"
    calls.write_text(json.dumps(call("GOOG", days_ago=2, video="v0")) + "\n", encoding="utf-8")
    today = [call("GOOGL", channel="Channel C", reason="worth buying on a pullback")]
    views = blogger_views({"GOOG": "GOOG"}, today, 7, calls)
    assert [v["channel"] for v in views["GOOG"]] == ["Channel A", "Channel C"]
    assert [v["reason"] for v in views["GOOG"]] == ["cheap", "(refers to GOOGL) worth buying on a pullback"]


def test_views_are_limited_to_recent_days_and_one_per_video(tmp_path):
    rows = [call("NVDA", days_ago=7, video="old"), call("NVDA", days_ago=6, video="edge"), call("NVDA"), call("NVDA"),
            call("AMD", video="v2")]
    views = blogger_views({"NVDA": "NVDA"}, rows, 7, tmp_path / "none.jsonl")
    assert list(views) == ["NVDA"] and len(views["NVDA"]) == 2


def test_stances_recorded_in_either_language_are_shown_in_the_active_one(tmp_path):
    rows = [call("NVDA", video="a", stance="看空"), call("NVDA", video="b", stance="Bearish")]
    views = blogger_views({"NVDA": "NVDA"}, rows, 7, tmp_path / "none.jsonl")["NVDA"]
    assert [v["stance"] for v in views] == ["bearish", "bearish"]
    view = {**views[0], "date": "2026-12-24"}
    assert view_text(view) == "12-24 Channel A (bearish): cheap"
    i18n.use("zh")
    assert view_text(view) == "12-24 Channel A（看空）：cheap"


def test_an_unknown_recorded_stance_is_shown_as_recorded(tmp_path):
    rows = [call("NVDA", stance="Cautiously optimistic")]
    view, = blogger_views({"NVDA": "NVDA"}, rows, 7, tmp_path / "none.jsonl")["NVDA"]
    assert view_text({**view, "date": "2026-12-24"}) == "12-24 Channel A (Cautiously optimistic): cheap"
