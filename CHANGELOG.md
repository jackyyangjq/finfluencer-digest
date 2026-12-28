# Changelog

All notable changes to this project are documented in this file. The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [1.2.0] - 2026-12-28

This release responds to a [review of three months in production](docs/reliability-review.md) and adds English output.

### Upgrade notes

- **Language.** A configuration without `language` now produces an English digest. Set `language: zh` to keep Chinese.
- **Models.** The model names in `config.example.yaml` changed. Videos now use gemini-helium, gemini-3.6-flash, gemini-3.8-flash and gemini-3.5-flash-lite, in this order. Put the model with the largest daily quota last, because it is the fallback. Run `finfluencer-digest --check` to see which models your key can use.
- **Settings to copy.** An existing `config.yaml` keeps its old values. Copy `lookback_hours: 96`, `video_thinking: low`, `synth_thinking: medium` and `earliest_hour` from the example to get the new behaviour.
- **Workflow.** Copy `deploy/daily-digest.yml` again. The schedule, the gate step and the inputs changed, and the version is now set in one place, `VERSION`.
- **Dependency.** google-genai 3.12 or later is required, below version 4.

### Added

- Digest, email, prompts and messages in English or Chinese, set with `language` or `--lang`.
- Time limits for each request (`request_timeout`) and each stage, and a target for the whole run (`run_minutes`). When time is up, the digest goes out with what is ready.
- `video_thinking` and `synth_thinking` set how long the models think.
- `earliest_hour` sets the hour from which a scheduled run may send the digest.
- An optional Google Apps Script timer for an exact delivery time (`deploy/timer.gs`) and the workflow input `only_if_due`.
- A second attempt in the same run for videos that failed for a temporary reason, and up to three attempts to send the email.
- Portfolio: funds are counted at the net asset value stored in the snapshot.
- An English demo and sample digest, and documentation of the [architecture](docs/architecture.md).
- CI measures coverage, runs the tests on Python 3.13 and without the portfolio extra, and runs the demo from a built wheel and on Windows.

### Changed

- The better models take turns for two rounds before the fallback answers. A model that times out rests for 15 minutes, and one without daily quota is not asked again in that run.
- Consensus and disagreement are decided by code from the structured calls. The model only writes them up, and the computed lists are printed if it fails.
- A day with a single commentator gets a list of key points instead of a consensus section.
- The lookback window in the example configuration is 96 hours instead of 36, and the newest video of each channel is watched first.
- The schedule starts queuing just after midnight UTC. A day that was missed completely is made up at any hour.
- X accounts are read a second time after the videos, and an outage is mentioned on Mondays only.
- Tickers of TSMC and of common indices are merged, in addition to share classes.
- Portfolio: the overview stays at the top and the cards follow the commentary. Holdings without a new price get no card.
- `portfolio/section.py` is split into modules for holdings, market data, analysis, commentary and the report.
- The example configuration follows 10 YouTube channels instead of 16.
- A missing key, mailbox or `config.yaml` is reported in one line before any request is sent, and `--list` works without a key.
- The test suite grew from 43 to 210 tests.

### Removed

- The workflow input `portfolio_only`. The command line option `--portfolio-only` remains.

### Fixed

- A hanging Gemini request no longer blocks the run until the job is cancelled.
- A run in which every video fails is archived, so later checks on the same day no longer send another digest.
- A missing day in Yahoo Finance data no longer turns a change over two days into a daily change.
- The volume of an open session is no longer compared with full days, and intraday prices are labelled.
- Earnings dates in the past are ignored.
- A portfolio section that hangs no longer holds up the digest.
- Time zone data is installed on Windows, where the program could not start without it.
- A news point whose citation is only the word "news" is dropped.

## [1.1.0] - 2026-10-21

### Added

- `symbol_aliases` in the configuration merges further tickers of one company.
- `portfolio.snapshot_stale_days` sets when the digest warns about an outdated holdings file. The default is 14 days.
- A complete Chinese README.

### Changed

- The digest is shorter. Holding cards have about six lines, the consensus section has at most six items, and each video shows at most three points.
- The stock table lists only tickers named by two or more commentators, held or on the watchlist.
- All risk flags of one stock share a line.
- The portfolio analysis prefers the forward P/E and is warned when the trailing P/E is lower.

### Fixed

- Share classes of one company, such as GOOG and GOOGL, are counted together.
- The consensus prompt contains the stances counted by the program and tells the model to match them.
- The video prompt keeps amounts and units as spoken and corrects words that sound alike.
- HTTP errors of other services are no longer attributed to Gemini.

## [1.0.0] - 2026-09-23

First public release, extracted from a private deployment that had been running since 22 September 2026.

### Added

- New videos are found through channel RSS feeds, with the YouTube Data API as a fallback. Posts from X accounts are read through the FxTwitter API.
- Gemini watches each video from its URL and returns structured stock calls. Several models are tried in order.
- A count of bullish, bearish and neutral commentators per stock, and a section on consensus and disagreement.
- Delivery through Gmail as HTML and plain text, with an archive of digests and a log of every stock call.
- An optional portfolio section with prices, technical indicators, news with checked citations, and rule-based risk flags.
- A GitHub Actions workflow with a gate that allows one digest a day.
- A demo that runs the whole pipeline on fictional recordings, without keys or a network.

[1.2.0]: https://github.com/jackyyangjq/finfluencer-digest/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/jackyyangjq/finfluencer-digest/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/jackyyangjq/finfluencer-digest/releases/tag/v1.0.0
