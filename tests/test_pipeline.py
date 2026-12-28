"""The digest must go out, and be recorded correctly, whatever fails on the way: overloaded models, videos that are
not public yet, a run that is out of time, an unreadable X account or a broken portfolio section."""
import datetime as dt
import json
import smtplib
import time

import pytest

from finfluencer_digest import i18n, mailer, pipeline
from finfluencer_digest.llm import OutOfTime
from finfluencer_digest.schemas import VideoSummary
from finfluencer_digest.state import Paths, load_seen

NOW = dt.datetime(2026, 12, 22, 6, 0, tzinfo=dt.UTC)  # a Tuesday
X_REPLY = {"results": [{"id": "1", "created_timestamp": NOW.timestamp() - 3600, "text": "NVDA breaks out"}]}


class Err(Exception):
    def __init__(self, code):
        super().__init__(f"code {code}")
        self.code = code


class FakeLLM:
    """``script`` maps a video id to the exceptions its requests raise, in order; after those, they succeed."""

    def __init__(self, script):
        self.script, self.asked = script, []

    def generate(self, models, *, label="", **kwargs):
        self.asked.append(label)
        errors = self.script.get(label.removeprefix("video:"), [])
        if errors:
            raise errors.pop(0)
        stock = {"symbol": "NVDA", "name": "NVIDIA", "stance": "Bullish", "reason": "r"}
        s = VideoSummary(is_market_related=True, one_line="In short", main_points=["A point"], stocks=[stock],
                         key_facts=[], risks=[])
        return type("R", (), {"parsed": s, "text": "- synthesis", "usage_metadata": None})(), models[0]

    def ask(self, models, *, label="", **kwargs):
        return self.generate(models, label=label)[0]

    def limit_time(self, seconds): ...
    def seconds_left(self): return 999
    def add_usage(self, model, meta): ...
    def usage_text(self): return ""


@pytest.fixture
def run(tmp_path, monkeypatch):
    mails = []
    monkeypatch.setenv("GMAIL_ADDRESS", "me@example.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "x")
    monkeypatch.delenv("EMAIL_TO", raising=False)
    monkeypatch.setattr(pipeline, "send_email", lambda subject, md, **kwargs: mails.append((subject, md)))

    def _run(script=None, now=NOW, x_error=None, options=None, **cfg):
        def fetch_rss(channel_id):
            return [{"id": f"{channel_id}{i}", "title": f"Title {channel_id}{i}",
                     "published": now - dt.timedelta(hours=i + 1), "is_short": False} for i in range(2)]

        def fetch_x(handle):
            error = x_error.pop(0) if isinstance(x_error, list) else x_error
            if error:
                raise error
            return X_REPLY

        llm = FakeLLM(script or {})
        base = {"channels": [{"name": "Alpha", "id": "A"}, {"name": "Beta", "id": "B"}], "lookback_hours": 96,
                "max_videos_per_channel": 3, "video_models": ["m"], "synth_models": ["m"], "video_fps": 0.2,
                "x_accounts": [{"name": "Trader", "handle": "h"}] if x_error else []}
        paths = Paths(tmp_path)
        rt = pipeline.Runtime(cfg={**base, **cfg}, llm=llm, now=now, digest_dir=paths.digest_dir, fetch_rss=fetch_rss,
                              fetch_x=fetch_x, paths=paths)
        code = pipeline.run_digest(rt, **(options or {}))
        return code, mails, load_seen(paths), llm
    return _run


def test_a_normal_run_sends_archives_and_records(run, tmp_path):
    code, mails, seen, _ = run()
    subject, md = mails[0]
    assert code == 0 and subject == "Market Commentary Digest, 22 Dec: 4 updates"
    assert (tmp_path / "digests" / "2026-12-22.md").read_text(encoding="utf-8") == md
    assert seen == dict.fromkeys(("A0", "A1", "B0", "B1"), "2026-12-22")
    calls = [json.loads(line) for line in (tmp_path / "data" / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(calls) == 4 and calls[0]["channel"] == "Alpha" and calls[0]["stance"] == "Bullish"


def test_a_run_in_chinese(run):
    i18n.use("zh")
    subject, md = run()[1][0]
    assert subject == "财经博主日报 12-22｜4 条博主更新" and "## 各博主要点" in md and "2（Alpha、Beta）" in md


def test_dry_run_and_list_send_and_record_nothing(run, tmp_path):
    _, mails, seen, llm = run(options={"list_only": True})
    assert mails == [] and seen == {} and llm.asked == [] and list(tmp_path.iterdir()) == []
    assert run(options={"dry_run": True, "limit": 0})[3].asked == []
    _, mails, seen, llm = run(options={"dry_run": True, "limit": 1})
    assert mails == [] and seen == {} and llm.asked == ["video:A0", "synth"]
    assert [p.name for p in tmp_path.iterdir()] == ["digests"]


def test_a_second_digest_of_the_day_does_not_overwrite_the_first(run, tmp_path):
    run()
    run()
    assert sorted(p.name for p in (tmp_path / "digests").iterdir()) == ["2026-12-22-0600.md", "2026-12-22.md"]


def test_busy_video_is_retried_in_the_same_run(run):
    code, mails, seen, _ = run({"A0": [Err(503)]})
    assert code == 0 and set(seen) == {"A0", "A1", "B0", "B1"} and "Not processed today" not in mails[0][1]


def test_private_video_is_reported_not_retried_and_left_for_later(run):
    code, mails, seen, llm = run({"A0": [Err(403)]})
    assert code == 0 and "A0" not in seen and llm.asked.count("video:A0") == 1
    assert "Alpha, [Title A0](https://www.youtube.com/watch?v=A0)" in mails[0][1]
    assert "retried automatically over the next few days" in mails[0][1]


def test_digest_is_sent_and_archived_even_if_every_video_fails(run, tmp_path):
    script = {v: [OutOfTime("today's time budget is used up")] * 2 for v in ("A0", "A1", "B0", "B1")}
    code, mails, seen, _ = run(script)
    assert code == 0 and len(mails) == 1 and seen == {} and (tmp_path / "digests" / "2026-12-22.md").exists()


def test_portfolio_section_is_placed_around_the_commentary(run, monkeypatch):
    portfolio = pytest.importorskip("finfluencer_digest.portfolio")
    monkeypatch.setattr(portfolio, "build_section", lambda *a, **k: ("## Overview", "## Details", {"NVDA"}))
    subject, md = run(portfolio={"enabled": True})[1][0]
    assert subject.startswith("Investment Digest") and "⭐ NVDA" in md
    assert md.index("## Overview") < md.index("## Key points by commentator") < md.index("## Details")


def test_portfolio_crash_does_not_stop_the_digest(run, monkeypatch):
    portfolio = pytest.importorskip("finfluencer_digest.portfolio")

    def crash(*args, **kwargs):
        raise RuntimeError("market data library failed")
    monkeypatch.setattr(portfolio, "build_section", crash)
    code, mails, _, _ = run(portfolio={"enabled": True})
    assert code == 0 and "could not be generated this time: RuntimeError: market data library failed" in mails[0][1]
    assert "## Key points by commentator" in mails[0][1]


def test_portfolio_that_hangs_is_skipped(run, monkeypatch):
    portfolio = pytest.importorskip("finfluencer_digest.portfolio")
    monkeypatch.setattr(portfolio, "build_section", lambda *a, **k: time.sleep(5))
    monkeypatch.setattr(pipeline, "PORTFOLIO_SECONDS", 0.1)
    _, mails, _, _ = run(portfolio={"enabled": True})
    assert "not finished after" in mails[0][1] and "## Key points by commentator" in mails[0][1]


def test_x_outage_is_mentioned_only_on_mondays(run):
    assert "X account" not in run(x_error=Err(404))[1][-1][1]
    assert "X account @h" in run(x_error=Err(404), now=NOW - dt.timedelta(days=1))[1][-1][1]


def test_x_is_read_again_after_the_videos(run):
    _, mails, seen, llm = run(x_error=[Err(404), None])
    assert llm.asked.index("x:h") > llm.asked.index("video:B1") and "x:1" in seen
    assert "### Trader (X): [1 recent post](https://x.com/h)" in mails[0][1]


def test_a_day_with_only_posts_is_sent_and_recorded_even_without_send_when_empty(run):
    _, mails, seen, _ = run(channels=[], x_error=[None], send_when_empty=False)
    assert len(mails) == 1 and set(seen) == {"x:1"}
    assert run(channels=[], send_when_empty=False)[1] == mails  # nothing new: no second email


def test_videos_are_queued_newest_of_each_channel_first(run):
    _, _, _, llm = run(max_workers=1)
    assert [x for x in llm.asked if x.startswith("video:")] == ["video:A0", "video:B0", "video:A1", "video:B1"]


def test_send_email_retries_network_errors_but_not_a_wrong_password(monkeypatch, capsys):
    attempts = []

    class SMTP:
        errors = [OSError("reset"), None]

        def __init__(self, *args, **kwargs):
            attempts.append(1)

        def __enter__(self):
            if error := self.errors.pop(0):
                raise error
            return self

        def __exit__(self, *args): ...
        def login(self, *args): ...
        def sendmail(self, *args): ...

    def send():
        mailer.send_email("s", "text", sender="a@example.com", password="p", to=["a@example.com"],
                          sleep=lambda seconds: None)

    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", SMTP)
    send()
    assert len(attempts) == 2 and "retrying in 30 seconds" in capsys.readouterr().out
    SMTP.errors = [smtplib.SMTPAuthenticationError(535, b"bad")]
    with pytest.raises(smtplib.SMTPAuthenticationError):
        send()
    assert len(attempts) == 3
