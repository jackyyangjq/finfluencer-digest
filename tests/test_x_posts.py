"""Selecting an account's posts and writing them into the prompt."""
import datetime as dt

from finfluencer_digest.x_posts import prompt_for, recent_posts

NOW = dt.datetime(2026, 9, 23, 12, 0, tzinfo=dt.UTC)


def status(id_, hours_ago, **extra):
    return {"id": id_, "created_timestamp": NOW.timestamp() - hours_ago * 3600, "text": f"post {id_}", **extra}


def test_recent_posts_skip_reposts_old_and_processed_ones():
    reply = {"results": [status("1", 5), status("2", 1), status("3", 2, reposted_by={"name": "someone"}),
                         status("4", 50), status("5", 3)]}
    posts = recent_posts("h", NOW - dt.timedelta(hours=36), {"x:5": "2026-09-22"}, fetch=lambda handle: reply)
    assert [p["key"] for p in posts] == ["x:2", "x:1"], "newest first"
    assert recent_posts("h", NOW, {}, fetch=lambda handle: {}) == []


def test_prompt_names_the_account_and_dates_every_post():
    posts = [{"time": NOW, "text": "NVDA breaks out"}, {"time": NOW - dt.timedelta(hours=2), "text": "{not a field}"}]
    text = prompt_for({"handle": "h", "name": "Some trader"}, posts)
    assert "recent posts (2) from the X account @h (Some trader)" in text
    assert text.endswith("[09-23 12:00 UTC] NVDA breaks out\n\n[09-23 10:00 UTC] {not a field}")
