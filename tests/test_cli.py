"""The command line: which command runs, and how options, configuration and environment reach it."""
import io

import pytest
import yaml

from finfluencer_digest import cli, i18n

CONFIG = {"language": "en", "lookback_hours": 96,
          "channels": [{"name": "Alpha", "id": "A"}, {"name": "Beta", "id": "B"}],
          "x_accounts": [{"name": "Trader", "handle": "beta_trades"}, {"name": "Other", "handle": "other"}]}


@pytest.fixture
def run(monkeypatch, tmp_path):
    """Calls ``main`` on a temporary configuration and returns the exit code and what ``run_digest`` received."""
    received = {}

    def run_digest(rt, **options):
        received.update(options, rt=rt)
        return 0

    for key in ("GEMINI_API_KEY", "GMAIL_ADDRESS", "GMAIL_APP_PASSWORD"):
        monkeypatch.setenv(key, "test")
    monkeypatch.setenv("WATCHLIST", "nvda, tsm ,,")
    monkeypatch.setattr(cli, "load_env", lambda root: None)
    monkeypatch.setattr(cli, "run_digest", run_digest)

    def _run(*argv, **cfg):
        path = tmp_path / "config.yaml"
        path.write_text(yaml.safe_dump({**CONFIG, **cfg}), encoding="utf-8")
        return cli.main([*argv, "--config", str(path)]), received
    return _run


def test_run_is_the_default_command_and_files_live_next_to_the_configuration(run, tmp_path):
    code, received = run("--limit", "2", "--dry-run")
    rt = received["rt"]
    assert (code, received["limit"], received["dry_run"], received["list_only"]) == (0, 2, True, False)
    assert rt.paths.root == tmp_path and rt.digest_dir == tmp_path / "digests"
    assert rt.watch == {"NVDA", "TSM"} and rt.seen == {} and not rt.demo


def test_options_override_the_configuration_for_one_run(run):
    _, received = run("run", "--lookback-hours", "12", "--per-channel", "1", "--max-minutes", "5")
    cfg = received["rt"].cfg
    assert (cfg["lookback_hours"], cfg["max_videos_per_channel"], cfg["max_minutes"]) == (12, 1, 5)


def test_channel_filter_covers_channel_names_account_names_and_handles(run):
    cfg = run("--channel", "BETA")[1]["rt"].cfg
    assert [c["name"] for c in cfg["channels"]] == ["Beta"]
    assert [a["handle"] for a in cfg["x_accounts"]] == ["beta_trades"]


@pytest.mark.parametrize(("argv", "configured", "expected"), [
    ((), "zh", "zh"), ((), None, "en"), (("--lang", "en"), "zh", "en"), (("--lang", "zh"), "en", "zh")])
def test_language_comes_from_the_option_then_the_configuration(run, argv, configured, expected):
    run(*argv, language=configured)
    assert i18n.language() == expected


@pytest.mark.parametrize(("missing", "argv", "message"), [
    ("GEMINI_API_KEY", (), "GEMINI_API_KEY is not set"),
    ("GEMINI_API_KEY", ("--dry-run",), "GEMINI_API_KEY is not set"),
    ("GMAIL_ADDRESS", (), "GMAIL_APP_PASSWORD is not set"),
    ("GMAIL_APP_PASSWORD", (), "GMAIL_APP_PASSWORD is not set")])
def test_a_missing_key_stops_the_run_before_any_request(run, monkeypatch, capsys, missing, argv, message):
    monkeypatch.setenv(missing, "")  # as in an unfilled .env
    code, received = run(*argv)
    assert code == 1 and received == {} and message in capsys.readouterr().out


def test_listing_needs_no_key_and_a_dry_run_no_mailbox(run, monkeypatch):
    for key in ("GMAIL_ADDRESS", "GMAIL_APP_PASSWORD"):
        monkeypatch.delenv(key)
    assert run("--dry-run")[0] == 0
    monkeypatch.delenv("GEMINI_API_KEY")
    code, received = run("--list")
    assert code == 0 and received["list_only"] and received["rt"].llm is None


def test_a_missing_configuration_is_one_line_and_not_a_traceback(tmp_path, capsys):
    assert cli.main(["--config", str(tmp_path / "config.yaml")]) == 1
    out = capsys.readouterr().out
    assert "config.yaml does not exist. Copy config.example.yaml" in out and out.count("\n") == 1


def test_output_that_cannot_be_encoded_does_not_stop_the_run(monkeypatch, tmp_path):
    stdout = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")  # as when output is redirected on Windows
    monkeypatch.setattr("sys.stdout", stdout)
    assert cli.main(["--demo", "--out", str(tmp_path)]) == 0


def test_find_channel_prints_the_id_or_fails(run, monkeypatch, capsys):
    monkeypatch.setattr(cli, "find_channel_id", {"@known": "UC123"}.get)
    assert run("--find-channel", "@known")[0] == 0 and capsys.readouterr().out == "UC123\n"
    assert run("--find-channel", "@unknown")[0] == 1 and "Channel not found" in capsys.readouterr().out


def test_check_decides_the_exit_code(run, monkeypatch):
    monkeypatch.setattr(cli, "check", lambda cfg, **keys: keys["api_key"] == "test")
    assert run("--check")[0] == 0
    monkeypatch.setattr(cli, "check", lambda cfg, **keys: False)
    assert run("--check")[0] == 1


def test_portfolio_only_prints_the_section_without_a_run(run, monkeypatch, capsys):
    monkeypatch.setattr(cli, "portfolio_section", lambda cfg, llm, rows, paths: ("## Overview", "## Details", set()))
    code, received = run("--portfolio-only")
    assert code == 0 and received == {} and capsys.readouterr().out == "## Overview\n## Details\n\n\n"
