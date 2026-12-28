"""Command line of finfluencer-digest.

    finfluencer-digest                          produce and send today's digest (what a scheduled job runs)
    finfluencer-digest --check                  verify the Gemini key, models, mailbox, channels and accounts
    finfluencer-digest --list                   list new videos and posts without calling Gemini
    finfluencer-digest --limit 1 --dry-run      process one video and save the digest, but send no email
    finfluencer-digest --find-channel @handle   look up a channel ID for config.yaml
    finfluencer-digest gate                     print run=true or run=false: is a digest due now?
    finfluencer-digest --demo [--lang zh]       run the full pipeline on bundled fictional recordings,
                                                without a configuration, keys or a network

Every command except the demo accepts ``--config PATH`` (default ``./config.yaml``). The directories state/, data/ and
digests/ and the holdings files live next to that file.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from pathlib import Path

from . import demo, i18n
from .check import check
from .config import LOCAL_TZ, load_config, load_env
from .gate import should_run
from .i18n import t
from .llm import Gemini
from .pipeline import Runtime, portfolio_section, run_digest
from .state import Paths, load_seen
from .youtube import find_channel_id

SUBCOMMANDS = ("run", "gate")
DESCRIPTION = "Daily digest of finance commentary on YouTube and X, summarized by Gemini."
CONFIG_HELP = "configuration file (default: ./config.yaml); state/, data/ and digests/ are kept in its directory"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="finfluencer-digest", description=DESCRIPTION)
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="produce and send the digest (default command, may be omitted)",
                         description=DESCRIPTION,
                         epilog="A second command, 'finfluencer-digest gate [--config PATH]', tells a scheduled job "
                                "whether a digest is due.")
    run.add_argument("--config", type=Path, default=Path("config.yaml"), metavar="PATH", help=CONFIG_HELP)
    run.add_argument("--lang", choices=i18n.LANGUAGES,
                     help="language of the digest, prompts and messages; overrides 'language' in the configuration")
    run.add_argument("--check", action="store_true",
                     help="verify the key, models, mailbox, channels and accounts, then exit")
    run.add_argument("--list", action="store_true", help="list new videos and posts, then exit")
    run.add_argument("--limit", type=int, metavar="N", help="process at most N videos")
    run.add_argument("--dry-run", action="store_true",
                     help="save the digest, but send no email and mark nothing as processed")
    run.add_argument("--find-channel", metavar="@HANDLE", help="print the channel ID of a YouTube handle, then exit")
    run.add_argument("--channel", metavar="TEXT", help="only process channels and accounts whose name contains TEXT")
    run.add_argument("--lookback-hours", type=int, metavar="N", help="override lookback_hours for this run")
    run.add_argument("--per-channel", type=int, metavar="N", help="override max_videos_per_channel for this run")
    run.add_argument("--max-minutes", type=int, metavar="N",
                     help="override max_minutes, the part of each video that is watched, for this run")
    run.add_argument("--portfolio-only", action="store_true",
                     help="print the portfolio section only; no video is processed and no email is sent")
    run.add_argument("--demo", action="store_true",
                     help="run the full pipeline on bundled fictional recordings; needs no configuration, keys or "
                          "network, and sends no email")
    run.add_argument("--out", type=Path, default=Path("demo-output"), metavar="DIR",
                     help="directory for the demo digest (default: ./demo-output/)")

    gate = sub.add_parser("gate", help="tell a scheduled job whether a digest is due",
                          description="Prints run=true or run=false, followed by the reason if no digest is due. "
                                      "A digest is due once earliest_hour (UK time, default 8) has passed and none "
                                      "has been written today, or at any hour if yesterday's is missing.")
    gate.add_argument("--config", type=Path, default=Path("config.yaml"), metavar="PATH", help=CONFIG_HELP)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")  # redirected output on Windows cannot encode every character
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in SUBCOMMANDS:
        argv.insert(0, "run")
    args = build_parser().parse_args(argv)
    if args.command == "gate":
        return gate_command(args.config)
    return demo_command(args) if args.demo else run_command(args)


def gate_command(config: Path) -> int:
    """The exit code is always 0; a scheduled job reads the first line of the output."""
    cfg = load_config(config) if config.exists() else {}
    i18n.use(cfg.get("language"))
    due, reason = should_run(dt.datetime.now(LOCAL_TZ), Paths.from_config(config).digest_dir,
                             cfg.get("earliest_hour", 8))
    print(f"run={'true' if due else 'false'}")
    if reason:
        print(reason)
    return 0


def demo_command(args: argparse.Namespace) -> int:
    """Reads neither the environment nor .env, state/ or data/, and writes only to ``--out``."""
    i18n.use(args.lang)
    print(t("pipeline.demo_start"))
    d = demo.load_demo(i18n.language())
    apply_overrides(d.cfg, args)
    rt = Runtime(cfg=d.cfg, llm=d.llm, now=d.now, digest_dir=args.out, fetch_rss=d.fetch_rss, fetch_x=d.fetch_x,
                 watch=d.watch, demo=True)
    return run_digest(rt, limit=args.limit, list_only=args.list, dry_run=args.dry_run)


def run_command(args: argparse.Namespace) -> int:
    i18n.use(args.lang)
    if not args.config.exists():
        print(t("check.no_config", path=args.config))
        return 1
    paths = Paths.from_config(args.config)
    load_env(paths.root)
    cfg = load_config(args.config)
    i18n.use(args.lang or cfg.get("language"))

    if args.find_channel:
        channel_id = find_channel_id(args.find_channel)
        print(channel_id or t("pipeline.channel_not_found"))
        return 0 if channel_id else 1
    if args.check:
        ok = check(cfg, api_key=os.getenv("GEMINI_API_KEY"), sender=os.getenv("GMAIL_ADDRESS"),
                   password=os.getenv("GMAIL_APP_PASSWORD"), email_to=os.getenv("EMAIL_TO"))
        return 0 if ok else 1

    apply_overrides(cfg, args)
    # A missing key is reported now, not after every video has been watched
    api_key = os.getenv("GEMINI_API_KEY")
    if not (api_key or args.list):
        print(t("check.no_api_key"))
        return 1
    sends = not (args.list or args.dry_run or args.portfolio_only)
    if sends and not (os.getenv("GMAIL_ADDRESS") and os.getenv("GMAIL_APP_PASSWORD")):
        print(t("check.no_mail_credentials"))
        return 1
    llm = Gemini(api_key, timeout=cfg.get("request_timeout", 360)) if api_key else None
    if args.portfolio_only:
        overview, detail, _ = portfolio_section(cfg, llm, [], paths)
        print(f"{overview}\n{detail}\n\n{llm.usage_text()}")
        return 0

    watch = frozenset(s.strip().upper() for s in os.getenv("WATCHLIST", "").split(",") if s.strip())
    rt = Runtime(cfg=cfg, llm=llm, now=dt.datetime.now(dt.UTC), digest_dir=paths.digest_dir, seen=load_seen(paths),
                 yt_key=os.getenv("YOUTUBE_API_KEY"), watch=watch, paths=paths)
    return run_digest(rt, limit=args.limit, list_only=args.list, dry_run=args.dry_run)


def apply_overrides(cfg: dict, args: argparse.Namespace) -> None:
    """Apply the temporary settings and the ``--channel`` filter to ``cfg`` in place."""
    for setting, value in (("lookback_hours", args.lookback_hours), ("max_videos_per_channel", args.per_channel),
                           ("max_minutes", args.max_minutes)):
        if value:
            cfg[setting] = value
    if args.channel:
        text = args.channel.lower()
        cfg["channels"] = [ch for ch in cfg["channels"] if text in ch["name"].lower()]
        cfg["x_accounts"] = [acc for acc in cfg.get("x_accounts") or []
                             if text in acc["name"].lower() or text in acc["handle"].lower()]


if __name__ == "__main__":
    sys.exit(main())
