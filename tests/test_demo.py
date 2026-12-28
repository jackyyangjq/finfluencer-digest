"""The demo is the whole pipeline on packaged material, so these tests double as an end-to-end test of a run."""
import datetime as dt
import os
import re
import socket
from pathlib import Path

import pytest

from finfluencer_digest import i18n
from finfluencer_digest.aggregate import stance_roster, stock_mentions
from finfluencer_digest.cli import main
from finfluencer_digest.demo import load_demo
from finfluencer_digest.summarize import summarize_video, summarize_x
from finfluencer_digest.x_posts import recent_posts
from finfluencer_digest.youtube import find_new_videos

DOCS = Path(__file__).resolve().parents[1] / "docs"
SAMPLES = {"en": DOCS / "sample-digest.md", "zh": DOCS / "sample-digest.zh-CN.md"}
DIGEST = "2026-09-23.md"  # the demo clock is fixed


def section(md: str, heading: str) -> str:
    return md.split(f"## {heading}\n", 1)[1].split("\n## ", 1)[0]


def test_demo_runs_end_to_end(tmp_path, capsys):
    assert main(["--demo", "--out", str(tmp_path)]) == 0
    md = (tmp_path / DIGEST).read_text(encoding="utf-8")
    for heading in ("Consensus and disagreements", "Your watchlist", "Stock mentions", "Key points by commentator"):
        assert f"## {heading}\n" in md
    assert "Macro Desk Demo" in md and "Tape Notes Demo (X)" in md
    assert "Gemini usage today" in md
    assert md in capsys.readouterr().out


def test_demo_shows_what_the_pipeline_filters_out(tmp_path):
    assert main(["--demo", "--out", str(tmp_path)]) == 0
    md = (tmp_path / DIGEST).read_text(encoding="utf-8")
    assert "#Shorts" not in md
    assert "Five charts on inflation" not in md, "published before the lookback window"
    assert "4 recent posts" in md, "of the 6 posts in the feed, one is a repost and one is too old"
    off_topic = "A tour of our new recording studio"
    assert off_topic in md and off_topic not in section(md, "Key points by commentator").split("\n---\n")[0]


def test_demo_needs_no_keys_network_or_local_files(tmp_path, monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("the demo must not use the network")

    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.setattr(socket.socket, "connect", no_network)
    for key in ("GEMINI_API_KEY", "YOUTUBE_API_KEY", "GMAIL_ADDRESS", "GMAIL_APP_PASSWORD", "EMAIL_TO"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("WATCHLIST", "TSLA")  # ignored: the demo watchlist is fixed to NVDA
    (tmp_path / ".env").write_text("GEMINI_API_KEY=from-dotenv\n", encoding="utf-8")  # ignored as well
    monkeypatch.chdir(tmp_path)

    assert main(["--demo"]) == 0
    written = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*"))
    assert written == [".env", "demo-output", f"demo-output/{DIGEST}"], "no state/, data/ or digests/"
    watchlist = section((tmp_path / "demo-output" / DIGEST).read_text(encoding="utf-8"), "Your watchlist")
    assert "**NVDA**" in watchlist and "**TSLA**" not in watchlist
    assert "GEMINI_API_KEY" not in os.environ


@pytest.mark.parametrize("language", i18n.LANGUAGES)
def test_sample_digest_matches_demo_output(language, tmp_path):
    assert main(["--demo", "--lang", language, "--out", str(tmp_path)]) == 0
    sample = SAMPLES[language]
    assert (tmp_path / DIGEST).read_text(encoding="utf-8") == sample.read_text(encoding="utf-8"), (
        f"docs/{sample.name} is out of date: run finfluencer-digest --demo --lang {language} --out DIR "
        f"and copy DIR/{DIGEST} over it")


@pytest.mark.parametrize("language", i18n.LANGUAGES)
def test_recorded_synthesis_agrees_with_recorded_calls(language):
    """The synthesis is recorded separately from the stock calls it describes, so editing one can contradict the other.

    Every stock on the program's own consensus and disagreement lists must be written up in its group, naming exactly
    the commentators on the list.
    """
    i18n.use(language)
    demo = load_demo(language)
    videos, failures = find_new_videos(demo.cfg, {}, now=demo.now, fetch_rss=demo.fetch_rss)
    assert not failures
    results = [(v, summarize_video(demo.llm, demo.cfg, v)[0]) for v in videos]
    since = demo.now - dt.timedelta(hours=demo.cfg["lookback_hours"])
    for account in demo.cfg["x_accounts"]:
        posts = recent_posts(account["handle"], since, {}, fetch=demo.fetch_x)
        results.append(summarize_x(demo.llm, demo.cfg, account, posts, "2026-09-23"))
    channels = {v["channel"] for v, _ in results}
    synthesis = demo.llm.ask(demo.cfg["synth_models"], label="synth").text

    for group, stocks in stance_roster(stock_mentions(results)).items():
        body = synthesis.split(f"**{i18n.t(f'digest.{group}')}**", 1)[1].split("\n**", 1)[0]
        written = {re.search(r"\b[A-Z]{2,5}\b", line)[0]: {c for c in channels if c in line}
                   for line in body.splitlines() if line.startswith("- ")}
        assert stocks and written == {symbol: set().union(*views.values()) for symbol, views in stocks.items()}
