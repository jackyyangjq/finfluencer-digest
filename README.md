<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.svg">
    <img src="docs/assets/banner-light.svg" width="1280" alt="finfluencer-digest. Gemini watches the videos. Code counts the calls. You read one email.">
  </picture>
</p>

**English** | [简体中文](README.zh-CN.md)

[![CI](https://github.com/jackyyangjq/finfluencer-digest/actions/workflows/ci.yml/badge.svg)](https://github.com/jackyyangjq/finfluencer-digest/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/jackyyangjq/finfluencer-digest?label=release)](https://github.com/jackyyangjq/finfluencer-digest/releases/latest)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**One email a day that shows which stocks finance commentators are bullish or bearish on, and where they disagree.**

Designed and built by [Jiaqi Yang](https://github.com/jackyyangjq).

| **84** | **431** | **2,066** | **$0** |
|:---:|:---:|:---:|:---:|
| digests delivered | videos watched | stock calls extracted | Gemini cost (free tier) |

In production from 22 September to 27 December 2026, on versions 1.0 and 1.1.

Gemini watches each new video straight from its YouTube URL, with no download and no transcript, and returns structured stock calls. Code counts those calls and decides which stocks show consensus or disagreement; the model only writes up the result. The pipeline runs unattended on free infrastructure, where models are often overloaded and scheduled jobs start hours late. Reliability is therefore a large part of the engineering, and version 1.2.0 responds to what three months in production showed.

<p align="center">
  <a href="docs/sample-digest.md"><img src="docs/assets/digest.png" width="100%" alt="The demo digest as an email: consensus and disagreements on the left, and a table of bullish, bearish and neutral calls per stock on the right"></a>
</p>

<p align="center"><em>The demo digest. The tickers are real; every channel, opinion and figure in it is invented, and so are the calls in the banner. <a href="docs/sample-digest.md">Read it in full.</a></em></p>

## Engineering highlights

- **Gemini watches the video itself.** It receives the YouTube link and returns each stock call in a fixed format: the stock, the stance (bullish, bearish or neutral) and the reason. [`summarize.py`](src/finfluencer_digest/summarize.py) · [Watching video](docs/architecture.md#watching-video)
- **Code decides what counts as consensus.** At least two commentators on one side and nobody on the other. In production the model sometimes called one person's view "consensus", so version 1.2.0 no longer lets it decide. [`stance_roster`](src/finfluencer_digest/aggregate.py) · [Consensus](docs/architecture.md#consensus)
- **An overloaded model does not end the run.** In production the first-choice model answered about 76% of requests with "busy". Version 1.2.0 alternates between the better models and keeps one with a large daily quota in reserve. [`llm.py`](src/finfluencer_digest/llm.py) · [Model rotation](docs/architecture.md#model-rotation)
- **A stuck request no longer blocks the email.** Every request and every stage has a time limit. When time is up, the digest goes out with what is ready. [`pipeline.py`](src/finfluencer_digest/pipeline.py) · [Time budgets](docs/architecture.md#time-budgets)
- **News needs a real source.** On the News line of the optional portfolio section, an item written by the model appears only if the program fetched the source it cites. Quantities and costs never enter a prompt, and [a test](tests/test_analysis.py) enforces it. [`analysis.py`](src/finfluencer_digest/portfolio/analysis.py) · [Portfolio section](docs/architecture.md#portfolio-section)

## How it works

A stock call is one commentator's view on one stock. Gemini returns it in a fixed format. This one is from the fictional demo:

```json
{
  "symbol": "NVDA",
  "name": "NVIDIA",
  "stance": "bearish",
  "reason": "The price already assumes years of flawless growth"
}
```

Two other demo commentators are bullish on NVDA, so the code reports a disagreement.

```mermaid
flowchart TD
    gate(["Scheduled start<br/>Gate: is a digest due?"]) --> collect["Collect new YouTube videos<br/>and X posts"]
    collect --> watch["Gemini watches the videos<br/>and reads the posts"]
    watch --> calls["Structured summaries:<br/>ticker, stance, reason"]
    calls --> tally["Code counts the stances,<br/>decides consensus<br/>and disagreement"]
    calls --> write
    tally --> write["Gemini writes the<br/>consensus section"]
    calls -.-> portfolio["Optional portfolio section:<br/>prices, indicators, news"]
    tally --> build["Build the digest"]
    write --> build
    portfolio -.-> build
    build --> email(["Email"])
    build --> archive[("Digest archive<br/>and call log")]
    classDef gemini fill:#6d28d9,stroke:#a78bfa,color:#ffffff
    classDef plain fill:transparent,stroke:#8b949e
    class watch,write gemini
    class gate,collect,calls,tally,portfolio,build,email,archive plain
```

The two solid purple steps are Gemini requests; the optional portfolio section makes one more. Everything else is plain Python. Real runs, the demo and the tests share one function, [`run_digest`](src/finfluencer_digest/pipeline.py), which receives the model client, the clock and the feed readers as arguments. An unreadable channel, an overloaded model or a broken portfolio section is reported in the digest and does not stop it. The [architecture document](docs/architecture.md) covers each stage.

## Three months in production

- **Sources:** 16 YouTube channels (10 Chinese, 6 English) and 1 X account, which added 39 batches of posts.
- **Stock calls:** 883 bullish, 350 bearish and 833 neutral, on 390 tickers.
- **Model use:** 642 successful Gemini requests across three models, 27.8M input and 1.2M output tokens.
- **Run time:** a median of about 23 minutes on a GitHub-hosted runner, 3 videos at a time.

The [reliability review](docs/reliability-review.md) covers 25 September to 27 December 2026. A digest was due on 94 days and went out on **81 (86%)**. The other 3 of the 84 digests were sent before the review period.

| What went wrong | Days lost | Change in 1.2.0 |
|---|:---:|---|
| One Gemini request hung until the job was cancelled | 7 | Every request has a time limit |
| GitHub started the run after midnight, and the "not before 8:00" rule rejected it | 6 | A missed day is made up at any hour |

GitHub typically starts a scheduled run 4 to 12 hours late. The workflow is therefore scheduled 12 times a day, and a [gate](src/finfluencer_digest/gate.py) lets a run through only if today's digest is not in the archive yet. Version 1.2.0 also looks back 96 hours instead of 36, so that later runs pick up missed videos.

These figures describe versions 1.0 and 1.1; version 1.2.0 is the response. In a simulation with all three better models hanging, it still finished all 15 videos in 23.9 minutes. The [changelog](CHANGELOG.md) lists the changes.

## Quick start

The demo runs the whole pipeline on recorded model replies. It needs no configuration, keys or network access once installed. With [uv](https://docs.astral.sh/uv/), one command is enough:

```bash
uvx --from git+https://github.com/jackyyangjq/finfluencer-digest finfluencer-digest --demo
```

With pip, on Python 3.12 or later:

```bash
pip install git+https://github.com/jackyyangjq/finfluencer-digest
finfluencer-digest --demo
```

The digest is printed and saved to `demo-output/`. Prompts, messages and digests exist in English and Chinese; add `--lang zh` for the Chinese version.

Real use needs a Gemini API key (the free tier is enough) and a Gmail account with an app password:

```bash
# 1. Get the two settings files, then edit the channels in config.yaml and fill in the keys in .env
curl -fsSLo config.yaml https://raw.githubusercontent.com/jackyyangjq/finfluencer-digest/main/config.example.yaml
curl -fsSLo .env https://raw.githubusercontent.com/jackyyangjq/finfluencer-digest/main/.env.example

# 2. Check the key, the models, the mailbox and every channel
finfluencer-digest --check

# 3. Process one video and save the digest without sending an email
finfluencer-digest --limit 1 --dry-run
```

`finfluencer-digest` without options then produces and sends the full digest. To run it every day on GitHub Actions, follow the [deployment guide](deploy/README.md), which also covers the portfolio section and exact delivery times.

## Quality

- **210 tests, 96% coverage** with branches counted. The suite needs no keys and passes with networking disabled.
- **The demo is also a regression test.** [Tests](tests/test_demo.py) compare its output in both languages, character for character, with the published [English](docs/sample-digest.md) and [Chinese](docs/sample-digest.zh-CN.md) samples.
- **[CI](.github/workflows/ci.yml)** runs Ruff, the tests on Python 3.12 and 3.13, the tests again without the optional portfolio dependencies, the demo from a built wheel, and the demo on Windows.

```bash
git clone https://github.com/jackyyangjq/finfluencer-digest && cd finfluencer-digest
pip install -e ".[dev,portfolio]"
ruff check . && pytest -q --cov
```

<details>
<summary>Repository layout</summary>

```text
src/finfluencer_digest/
├── cli.py              command line: run, gate, --check, --demo
├── pipeline.py         one digest run from start to finish
├── youtube.py          new videos from channel feeds, with the YouTube Data API as backup
├── x_posts.py          new posts from X accounts
├── web.py              the HTTP GET shared by feeds, posts and news
├── summarize.py        the Gemini requests for videos, posts and the consensus section
├── schemas.py          the structured output Gemini must return
├── llm.py              model rotation, time limits, token counts, recorded replies
├── aggregate.py        stances per stock, consensus and disagreement, ticker aliases
├── render.py           the digest as Markdown and as email HTML
├── mailer.py           delivery through Gmail
├── gate.py             whether a digest is due now
├── state.py            processed items, call log, digest archive
├── check.py, config.py, i18n.py
├── locales/, prompts/  every message and prompt, in en/ and zh/
├── demo/               invented feeds and recorded replies, in en/ and zh/
└── portfolio/          optional: holdings, market_data, technicals, news, longbridge,
                        commentary, analysis, report
tests/                  the test suite
deploy/                 GitHub Actions workflow, outside timer, setup guide
docs/                   architecture, reliability review, sample digests, images
```

</details>

## Limitations

- The digest reports what commentators say. It is not investment advice, and neither the commentators' hit rates nor the accuracy of the extracted calls has been measured yet.
- Reading YouTube URLs is a preview feature of Gemini. It works for public videos only, and the free tier covers about 8 hours of video a day.
- X posts come through FxTwitter, a free unofficial API that has been mostly unreadable since late November 2026.
- Portfolio prices come from Yahoo Finance through yfinance, a free unofficial library that sometimes lacks a day. Longbridge quotes are used when credentials are set.
- The email is sent before the archive is committed. If that commit fails, a later run may send the digest twice.
- The digest date and the earliest hour follow UK time.

## Related projects

- **Call tracker.** Scores each call in `data/calls.jsonl` against the prices that followed and reports a hit rate per commentator. It works in the author's [fork](https://github.com/jackyyangjq/catfolio) of catfolio, an open-source project by another developer, and was submitted upstream as [PR #7](https://github.com/irrwood/catfolio/pull/7).
- **[filings-qa-agent](https://github.com/jackyyangjq/filings-qa-agent).** A separate project for answering questions about companies from their SEC filings.

## License

[MIT](LICENSE)
