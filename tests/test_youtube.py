"""Reading feeds and choosing the videos that are new."""
import datetime as dt
from pathlib import Path

from finfluencer_digest import youtube

FEED = Path(__file__).parent / "fixtures" / "rss_sample.xml"
NOW = dt.datetime(2026, 9, 23, 12, 0, tzinfo=dt.UTC)
CFG = {"channels": [{"name": "Channel A", "id": "UCxxxxxxxxxxxxxxxxxxxxxx"}], "lookback_hours": 36,
       "max_videos_per_channel": 3, "skip_shorts": True}


def video(id_, hours_ago=0, is_short=False):
    return {"id": id_, "title": "t", "published": NOW - dt.timedelta(hours=hours_ago), "is_short": is_short}


def test_videos_from_rss_parses_entries(monkeypatch):
    monkeypatch.setattr(youtube, "http_get", lambda url: FEED.read_bytes())
    videos = youtube.videos_from_rss("UCxxxxxxxxxxxxxxxxxxxxxx")
    assert [v["id"] for v in videos] == ["abc123", "short1"]
    assert videos[0]["title"] == "Earnings review"
    assert videos[0]["is_short"] is False and videos[1]["is_short"] is True
    assert videos[0]["published"] == dt.datetime(2026, 9, 23, 6, 0, tzinfo=dt.UTC)


def test_find_new_videos_filters_seen_shorts_and_lookback():
    videos = [video("old", 40), video("seen", 1), video("short", 1, is_short=True), video("new2", 5), video("new1", 2)]
    picked, errors = youtube.find_new_videos(CFG, {"seen": "2026-09-22"}, now=NOW, fetch_rss=lambda cid: videos)
    assert [v["id"] for v in picked] == ["new1", "new2"] and errors == []
    assert picked[0]["channel"] == "Channel A" and picked[0]["url"] == "https://www.youtube.com/watch?v=new1"


def test_find_new_videos_caps_per_channel(capsys):
    videos = [video(f"v{i}", i) for i in range(5)]
    picked, _ = youtube.find_new_videos({**CFG, "max_videos_per_channel": 2}, {}, now=NOW, fetch_rss=lambda cid: videos)
    assert [v["id"] for v in picked] == ["v0", "v1"]
    assert "Channel A has 3 older videos, left for the next few days" in capsys.readouterr().out


def test_find_new_videos_falls_back_to_api_then_reports_error():
    def down(channel_id):
        raise OSError("rss down")

    picked, errors = youtube.find_new_videos(CFG, {}, now=NOW, fetch_rss=down, yt_key="k",
                                             fetch_api=lambda channel_id, key: [video("a")])
    assert [v["id"] for v in picked] == ["a"] and errors == []
    picked, errors = youtube.find_new_videos(CFG, {}, now=NOW, fetch_rss=down, fetch_api=down, yt_key=None)
    assert picked == [] and errors == ["Could not fetch the video list of channel Channel A: OSError: rss down"]


def test_channel_id_is_found_in_the_channel_page(monkeypatch):
    channel_id = "UC" + "x" * 22
    pages = {"%40feed": f"feeds/videos.xml?channel_id={channel_id}", "%40json": f'"externalId":"{channel_id}"',
             "%40none": "no such channel"}
    monkeypatch.setattr(youtube, "http_get", lambda url: pages[url.rsplit("/", 1)[1]].encode())
    assert youtube.find_channel_id("feed") == youtube.find_channel_id("@json") == channel_id
    assert youtube.find_channel_id("@none") is None
