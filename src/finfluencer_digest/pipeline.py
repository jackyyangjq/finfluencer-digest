"""One digest run: find new content, have Gemini summarize it, combine the results, then write and send the digest.

Every step tolerates failure: an unreadable channel, an overloaded model or a broken portfolio section is reported in
the digest, and the digest is still delivered.
"""
from __future__ import annotations

import datetime as dt
import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

from . import x_posts
from .aggregate import call_rows, symbol_aliases
from .config import LOCAL_TZ
from .i18n import t
from .llm import Gemini, is_transient, short_error
from .mailer import send_email
from .render import build_digest, digest_title
from .schemas import VideoSummary
from .state import Paths, save_calls, save_seen
from .summarize import summarize_video, summarize_x, synthesize, x_channel_name
from .youtube import find_new_videos, videos_from_rss

RUN_MINUTES = 40  # default target length of a whole run
WRAP_UP_MINUTES = 10  # part of the run kept for the consensus and portfolio sections and for sending
POSTS_SECONDS = 4 * 60  # Gemini time for all X accounts together
SYNTHESIS_SECONDS = 6 * 60  # Gemini time for the consensus section, and again for the portfolio analysis
PORTFOLIO_SECONDS = 8 * 60  # how long to wait for the portfolio section as a whole
RETRY_MIN_SECONDS = 60  # failed videos get a second attempt only if more time than this is left
MONDAY = 0

Result = tuple[dict, VideoSummary]  # a video, or an account's posts in the shape of a video, and its summary


@dataclass
class Runtime:
    """The outside world as seen by ``run_digest``. The command line assembles it for real runs and for the demo."""

    cfg: dict
    llm: Gemini | None  # None is enough to list new content
    now: dt.datetime  # timezone-aware; the lookback window and all dates derive from it
    digest_dir: Path
    seen: dict = field(default_factory=dict)  # id of a processed video or post -> date
    fetch_rss: Callable[[str], list[dict]] = videos_from_rss  # channel ID -> videos
    fetch_x: Callable[[str], dict] = x_posts.fetch_statuses  # X handle -> raw API reply
    yt_key: str | None = None  # YouTube Data API key, used when RSS fails
    watch: frozenset[str] = frozenset()  # the reader's watchlist
    paths: Paths | None = None  # holdings, state/ and data/; the demo has none
    demo: bool = False  # print the digest; send no email and record nothing


@dataclass
class Collected:
    """What the run has gathered so far."""

    failures: list[str]
    results: list[Result] = field(default_factory=list)
    skipped: list[Result] = field(default_factory=list)  # processed, but not about investing

    def add(self, item: dict, summary: VideoSummary) -> None:
        (self.results if summary.is_market_related else self.skipped).append((item, summary))


def run_digest(rt: Runtime, *, limit: int | None = None, list_only: bool = False, dry_run: bool = False) -> int:
    """Run the whole pipeline and return the exit code.

    The code is 0 even if every video failed: the reasons are in the email and the videos are retried on the next run.
    A non-zero code would keep the scheduled workflow from archiving the digest, and it would be sent again that day.
    """
    started = time.monotonic()
    cfg, llm = rt.cfg, rt.llm
    now = rt.now.astimezone(LOCAL_TZ)
    today = now.date().isoformat()

    videos, failures = find_new_videos(cfg, rt.seen, now=rt.now, fetch_rss=rt.fetch_rss, yt_key=rt.yt_key)
    if limit is not None:
        videos = videos[:max(limit, 0)]
    print(t("pipeline.videos_found", n=len(videos)))
    for v in videos:
        print(f"  - [{v['channel']}] {v['title']}")
    batches, unread = _read_accounts(rt, cfg.get("x_accounts") or [])
    if list_only:
        return 0

    found = Collected(failures)
    minutes = cfg.get("run_minutes", RUN_MINUTES)
    llm.limit_time(max(minutes - WRAP_UP_MINUTES, 5) * 60 - (time.monotonic() - started))
    _watch_videos(rt, videos, found, today, minutes)

    # The free API fails intermittently, so the accounts are read once more after the videos. Outages can last for
    # weeks, hence only a weekly reminder of accounts that still cannot be read.
    late_batches, unread = _read_accounts(rt, unread)
    if now.weekday() == MONDAY:
        found.failures += [t("pipeline.x_unreadable", handle=acc["handle"]) for acc in unread]
    llm.limit_time(POSTS_SECONDS)
    batches += late_batches
    _summarize_posts(rt, batches, found, today)

    names = [ch["name"] for ch in cfg["channels"]] + [x_channel_name(acc) for acc in cfg.get("x_accounts") or []]
    rank = {name: i for i, name in enumerate(names)}
    found.results.sort(key=lambda r: (rank[r[0]["channel"]], r[0]["published"]))
    llm.limit_time(SYNTHESIS_SECONDS)
    synthesis = synthesize(llm, cfg, found.results) if found.results else ""
    rows = call_rows(today, found.results)

    portfolio_md, portfolio_detail, held = "", "", set()
    if cfg.get("portfolio", {}).get("enabled"):
        print(t("pipeline.portfolio_start"), flush=True)
        llm.limit_time(SYNTHESIS_SECONDS)
        portfolio_md, portfolio_detail, held = portfolio_section(cfg, llm, rows, rt.paths)

    md = build_digest(today, found.results, synthesis, failures=found.failures, skipped=found.skipped, watch=rt.watch,
                      held=held, aliases=symbol_aliases(cfg), portfolio_md=portfolio_md,
                      portfolio_detail=portfolio_detail, usage_line=llm.usage_text())
    path = _write_digest(rt.digest_dir, md, now)
    print(t("pipeline.saved", path=path if rt.demo else path.relative_to(rt.paths.root)))

    if rt.demo:
        print(f"{t('pipeline.demo_end')}\n\n{md}")
    elif dry_run:
        print(t("pipeline.dry_run"))
    elif videos or batches or found.failures or cfg.get("send_when_empty", True):
        _send(md, t("mail.subject", title=digest_title(bool(portfolio_md)), date=now, n=len(found.results)))
        save_seen(rt.paths, rt.seen, now.date())
        save_calls(rt.paths, rows)
    return 0


def _read_accounts(rt: Runtime, accounts: list[dict]) -> tuple[list[tuple[dict, list[dict]]], list[dict]]:
    """Returns the accounts with new posts, as ``(account, posts)``, and the accounts that could not be read."""
    since = rt.now - dt.timedelta(hours=rt.cfg["lookback_hours"])
    batches, unread = [], []
    for acc in accounts:
        try:
            posts = x_posts.recent_posts(acc["handle"], since, rt.seen, fetch=rt.fetch_x)
        except Exception as e:
            print(t("pipeline.x_read_failed", handle=acc["handle"], error=short_error(e)), flush=True)
            unread.append(acc)
            continue
        print(t("pipeline.x_posts_found", handle=acc["handle"], n=len(posts)))
        if posts:
            batches.append((acc, posts))
    return batches, unread


def _watch_videos(rt: Runtime, videos: list[dict], found: Collected, today: str, minutes: int) -> None:
    """Have Gemini watch the videos, several at a time, with a second attempt for failures that may be temporary."""
    llm, workers = rt.llm, rt.cfg.get("max_workers", 3)

    def work(v: dict) -> tuple:
        started = time.monotonic()
        return *summarize_video(llm, rt.cfg, v), time.monotonic() - started

    def watch(batch: list[dict]) -> list[tuple[dict, Exception]]:
        failed = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(work, v): v for v in batch}
            for future in as_completed(futures):
                v = futures[future]
                try:
                    summary, model, usage, seconds = future.result()
                except Exception as e:
                    failed.append((v, e))
                    print(t("pipeline.video_failed", channel=v["channel"], title=v["title"],
                            error=short_error(e, video=True)), flush=True)
                    continue
                print(t("pipeline.video_done", channel=v["channel"], title=v["title"], model=model, seconds=seconds),
                      flush=True)
                llm.add_usage(model, usage)
                rt.seen[v["id"]] = today
                found.add(v, summary)
        return failed

    print(t("pipeline.watching", workers=workers, minutes=minutes), flush=True)
    failed = watch(videos)
    again = [v for v, e in failed if is_transient(e)]
    if again and llm.seconds_left() > RETRY_MIN_SECONDS:
        print(t("pipeline.retrying", n=len(again)), flush=True)
        failed = [(v, e) for v, e in failed if not is_transient(e)] + watch(again)
    found.failures += [t("pipeline.video_failure", channel=v["channel"], title=v["title"], url=v["url"],
                         error=short_error(e, video=True)) for v, e in failed]


def _summarize_posts(rt: Runtime, batches: list[tuple[dict, list[dict]]], found: Collected, today: str) -> None:
    for acc, posts in batches:
        try:
            item, summary = summarize_x(rt.llm, rt.cfg, acc, posts, today)
        except Exception as e:
            found.failures.append(t("pipeline.x_failure", channel=x_channel_name(acc), error=short_error(e)))
            continue
        print(t("pipeline.x_done", channel=item["channel"], n=len(posts)), flush=True)
        rt.seen.update((post["key"], today) for post in posts)
        found.add(item, summary)


def portfolio_section(cfg: dict, llm: Gemini, today_rows: list[dict], paths: Paths) -> tuple[str, str, set[str]]:
    """Returns ``(overview, detail, held symbols)``. If the section fails or hangs, the overview is a one-line notice.

    It runs in a daemon thread because the market data libraries have no overall time limit: a stuck request is
    abandoned instead of holding up the digest.
    """
    outcome = []

    def work() -> None:
        try:
            from .portfolio import build_section  # optional: needs the [portfolio] extra

            outcome.append((build_section(cfg, llm.ask, today_rows, holdings_root=paths.holdings_root), None))
        except Exception as e:
            outcome.append((None, f"{type(e).__name__}: {str(e)[:150]}"))

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(PORTFOLIO_SECONDS)
    section, reason = outcome[0] if outcome else (None, t("pipeline.portfolio_timeout", n=PORTFOLIO_SECONDS // 60))
    if reason is None:
        return section
    print(t("pipeline.portfolio_failed", reason=reason), flush=True)
    notice = t("pipeline.portfolio_notice", reason=reason)
    return f"## {t('portfolio.title')}\n\n{notice}\n", "", set()


def _write_digest(digest_dir: Path, md: str, now: dt.datetime) -> Path:
    """Save the digest under its date; a second digest of the same day also gets the time in its name."""
    digest_dir.mkdir(parents=True, exist_ok=True)
    path = digest_dir / f"{now:%Y-%m-%d}.md"
    if path.exists():
        path = digest_dir / f"{now:%Y-%m-%d-%H%M}.md"
    path.write_text(md, encoding="utf-8")
    return path


def _send(md: str, subject: str) -> None:
    sender = os.environ["GMAIL_ADDRESS"]
    to = [address.strip() for address in (os.getenv("EMAIL_TO") or sender).split(",") if address.strip()]
    send_email(subject, md, sender=sender, password=os.environ["GMAIL_APP_PASSWORD"], to=to)
    print(t("pipeline.sent"))
