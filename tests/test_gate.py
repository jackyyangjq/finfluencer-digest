"""The gate: one digest a day, not before the set hour, and catching up after a missed day."""
import datetime as dt
from zoneinfo import ZoneInfo

from finfluencer_digest import cli
from finfluencer_digest.gate import should_run

LONDON = ZoneInfo("Europe/London")


def test_does_not_run_before_the_earliest_hour(tmp_path):
    (tmp_path / "2026-09-22.md").write_text("x")
    early = dt.datetime(2026, 9, 23, 7, 59, tzinfo=LONDON)
    assert should_run(early, tmp_path) == (False, "It is not yet 8:00 in the UK")
    assert should_run(early, tmp_path, 6) == (True, "")


def test_catches_up_at_any_hour_when_yesterday_was_missed(tmp_path):
    """A trigger delayed past midnight: nothing was sent on the 14th, and it is 3:33 on the 15th."""
    (tmp_path / "2026-12-13.md").write_text("x")
    assert should_run(dt.datetime(2026, 12, 15, 3, 33, tzinfo=LONDON), tmp_path) == (True, "")
    (tmp_path / "2026-12-15.md").write_text("x")
    assert should_run(dt.datetime(2026, 12, 15, 9, 0, tzinfo=LONDON), tmp_path)[0] is False, "one digest a day"


def test_already_sent_today_does_not_run(tmp_path):
    (tmp_path / "2026-09-23.md").write_text("x")
    due, reason = should_run(dt.datetime(2026, 9, 23, 8, 10, tzinfo=LONDON), tmp_path)
    assert due is False and "2026-09-23" in reason


def test_runs_when_due(tmp_path):
    now = dt.datetime(2026, 9, 23, 8, 10, tzinfo=LONDON)
    assert should_run(now, tmp_path) == (True, "")
    assert should_run(now, tmp_path / "missing") == (True, "")


def test_gate_command_prints_the_verdict_first_and_the_reason_in_the_configured_language(tmp_path, capsys):
    config = tmp_path / "config.yaml"
    config.write_text("language: zh\n", encoding="utf-8")
    assert cli.main(["gate", "--config", str(config)]) == 0
    assert capsys.readouterr().out == "run=true\n"
    (tmp_path / "digests").mkdir()
    (tmp_path / "digests" / f"{dt.datetime.now(LONDON):%Y-%m-%d}.md").write_text("x")
    assert cli.main(["gate", "--config", str(config)]) == 0
    verdict, reason = capsys.readouterr().out.splitlines()
    assert verdict == "run=false" and "已经发过" in reason
