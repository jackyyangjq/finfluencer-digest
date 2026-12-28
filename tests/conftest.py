"""Fixtures shared by all tests."""
import pytest

from finfluencer_digest import i18n
from finfluencer_digest.schemas import StockView, VideoSummary


@pytest.fixture(autouse=True)
def english():
    """The active language is process-wide, so every test starts from the default one."""
    i18n.use("en")


@pytest.fixture
def make_result():
    def _make(channel, symbol, stance, reason="r", title="t", vid="v1"):
        v = {"channel": channel, "title": title, "id": vid, "url": f"https://www.youtube.com/watch?v={vid}",
             "published": 0}
        s = VideoSummary(is_market_related=True, one_line="In short", main_points=["A point"], key_facts=[], risks=[],
                         stocks=[StockView(symbol=symbol, name=symbol, stance=stance, reason=reason)])
        return v, s
    return _make
