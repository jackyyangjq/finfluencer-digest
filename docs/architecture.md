# Architecture

How finfluencer-digest works, and why it is built this way. Each section states the constraint, the decision, the alternative that was rejected and what the decision costs.

Production figures cover 22 September to 27 December 2026 and versions 1.0 and 1.1. The failures behind many of these decisions are described in the [reliability review](reliability-review.md). Values marked "example" come from [`config.example.yaml`](../config.example.yaml) and can be changed there.

## Pipeline

```mermaid
flowchart TD
    find["Find new videos and posts<br/>youtube.py, x_posts.py"] --> watch["Gemini summarizes each one as JSON<br/>summarize.py, llm.py"]
    watch --> tally["Count stances, decide consensus<br/>aggregate.py"]
    tally --> write["Gemini writes up the verdicts<br/>summarize.py"]
    tally -.-> portfolio["Optional portfolio section<br/>portfolio/"]
    write --> render["Build Markdown and HTML<br/>render.py"]
    portfolio -.-> render
    render --> archive[("digests/")]
    archive --> mail["Send through Gmail<br/>mailer.py"]
    mail --> records[("state/seen.json<br/>data/calls.jsonl")]
```

**Constraint.** Every input is outside the program's control: channel feeds, an unofficial X API, an overloaded model, market data with gaps. Any of them can fail on any day, and the digest still has to go out.

**Decision.** One function, `run_digest` in [`pipeline.py`](../src/finfluencer_digest/pipeline.py), runs the same steps in the same order every day. A step that fails does not stop the run. The digest says what is missing; an X outage is mentioned on Mondays only. The exit code is 0 even if every video failed, because an error code would keep the workflow from archiving the digest, and it would be sent again the same day.

Each video, and each batch of posts, becomes one `VideoSummary` ([`schemas.py`](../src/finfluencer_digest/schemas.py)): a one-line conclusion, main points, stock calls, facts and risks. Everything after that step works on structured data. The state is three sets of plain files next to the configuration: the digest archive, the IDs of processed items (kept for 60 days) and a log of every stock call ([`state.py`](../src/finfluencer_digest/state.py)).

A run makes four kinds of request to Gemini. This is all that the prompts contain:

| Request | Data sent | Reply |
|---|---|---|
| Watch a video | Public YouTube URL, channel name, video title | JSON |
| Read an X account's new posts | Handle, account name, text and time of each post | JSON |
| Write the consensus section | The day's summaries with channel names and titles, and the verdicts computed by code | Markdown |
| Sort the evidence on holdings (optional) | Ticker, name, prices, indicators, analyst ratings, P/E ratios, earnings date, news, commentators' views | JSON |

Never part of a prompt: quantities, cost prices, position values, gains, portfolio weights, the broker of a position, the watchlist, email addresses and keys. Longbridge can appear as the source of a news item.

**Alternative rejected.** An agent that chooses its own steps. The steps are known in advance, so a model that plans them would spend scarce requests and add a way to fail.

**Cost.** Processed items are recorded only after the email has gone out. If the process is killed before that, the next run watches the same videos again.

## Watching video

**Constraint.** The sources are long videos in Chinese and English. Gemini's free tier covers about 8 hours of YouTube video a day.

**Decision.** Gemini receives the YouTube URL as `file_data` and watches the video itself; nothing is downloaded or transcribed. The request is built in `summarize_video` ([`summarize.py`](../src/finfluencer_digest/summarize.py)):

| Setting | Value | Reason |
|---|---|---|
| Frame rate | 0.2 per second (example) | Finance videos are mostly talk; this is one frame every 5 seconds |
| Media resolution | low | Fewer tokens per frame |
| `media_processing` | `STATIC` | Without it, recent models choose their own sampling and ignore the frame rate |
| End offset | 50 minutes (example) | One long livestream cannot use up the daily allowance |
| Thinking level | low (example) | New models default to high, which took minutes for the test video. Low took under one minute, with little difference in content |

These settings were measured at about 38 tokens per second of video, so a video that reaches the 50-minute limit costs about 114,000 input tokens.

The reply must match a JSON schema. The field descriptions in that schema are part of the prompt, and so are rules for errors that are typical of spoken numbers: amounts keep the unit that was said, Chinese units are converted explicitly, and an unclear number is left out ([`prompts/en/video.md`](../src/finfluencer_digest/prompts/en/video.md)). A reply that does not parse counts as a temporary failure, and the video gets a second attempt in the same run if time allows.

**Alternative rejected.** Download the audio, transcribe it and summarize the text. That adds a download step and a speech model to operate, and it loses the charts.

**Cost.** Reading YouTube links is a preview feature that Google may change. Only public videos work. No transcript or timestamp is kept, so checking a stock call means watching the video.

## Model rotation

**Constraint.** On the free tier, each of the better models allows about 20 requests a day, and failed requests count. The preferred model in production, gemini-3.8-flash, answered about 76% of requests with 503, "busy".

**Decision.** `Gemini.generate` in [`llm.py`](../src/finfluencer_digest/llm.py) treats the last model in the list as the fallback and lets the others take turns, one attempt each, for at most two rounds. The fallback should have a large daily quota. If it is overloaded, it is retried after 15, 30, 60 and 90 seconds.

An example of one request in which every better model fails:

```mermaid
sequenceDiagram
    participant W as Worker thread
    participant A as gemini-helium
    participant B as gemini-3.6-flash
    participant C as gemini-3.8-flash
    participant F as gemini-3.5-flash-lite
    W->>A: video
    A--xW: no reply within 300 s
    Note over A: rests for 15 minutes
    W->>B: video
    B--xW: 503 busy
    W->>C: video
    C--xW: 429 daily quota spent
    Note over C: out for this run
    Note over W: waits 20 s, then round two
    W->>B: video
    B--xW: 503 busy
    W->>F: video
    F-->>W: JSON summary
```

What one worker learns about a model applies to all workers for the rest of the run. An answer or a 503 leaves the model ready:

```mermaid
stateDiagram-v2
    direction LR
    state "Resting for 15 min" as Long
    state "Resting for 60 s" as Short
    state "Out for this run" as Out
    [*] --> Ready
    Ready --> Long: timeout
    Long --> Ready
    Ready --> Short: limit per minute
    Short --> Ready
    Ready --> Out: daily quota spent
```

| Error | Treatment |
|---|---|
| 503 or another server error | Try the next model; ask this one again in round two |
| Timeout, 504 or dropped connection | The model rests for 15 minutes. That is longer than the request limit on purpose: otherwise several stuck models would be waited for in turn |
| 429, limit per minute | The model rests for 60 seconds |
| 429, limit per day | The model is not asked again in this run |
| 403 | Stop at once: the video is not public or the key lacks permission, so another model would not help |
| Another 4xx | The model is dropped for this request only |

The fallback never rests, because nothing comes after it. A timeout or a spent daily quota on the fallback ends the request.

The order in the example configuration comes from a small comparison on the same 21-minute video on 28 December 2026:

| Model | Time | Observation | Place in the chain |
|---|---|---|---|
| gemini-helium, low thinking | 43 to 53 s | Most complete and accurate notes; a long video took 178 s | First |
| gemini-3.6-flash | 22 to 28 s, once 118 s | Fast | Second |
| gemini-3.8-flash | no answer | Only 503 and 504 that day | Third |
| gemini-3.5-flash-lite | 5 s | Thinner notes, high daily quota | Fallback |
| gemini-4-hydrogen | no answer | Every attempt timed out | Left out |

This is one video, one day and a handful of attempts per model. It is indicative only: enough to order a chain, not a benchmark.

**Alternative rejected.** Retry the best model with growing waits. Versions 1.0 and 1.1 did this, with up to three attempts per model before moving on. Each failed attempt used up part of the daily quota.

**Cost.** Videos in one digest can be summarized by different models. The last line of the digest lists the models that answered, and the run log names the model for each video, but `data/calls.jsonl` does not record it.

## Time budgets

**Constraint.** A Gemini request can hang without an error. In production, one request without a timeout held a run until GitHub cancelled the job at 60 minutes, and finished summaries were lost with it. This happened on 7 days.

**Decision.** Limits are nested, and each inner limit leaves time for the steps that follow it:

| Scope | Limit | Set in |
|---|---|---|
| One request | 300 s (example), or the time left if that is less | `request_timeout` |
| Reserve for the fallback model | 120 s | `Gemini.RESERVE` |
| Watching all videos | the first 30 minutes of a 40-minute run | `run_minutes` (example) minus `WRAP_UP_MINUTES` |
| X posts | 4 minutes | `POSTS_SECONDS` |
| Consensus section | 6 minutes | `SYNTHESIS_SECONDS` |
| Portfolio section | 8 minutes, of which Gemini gets at most 6 | `PORTFOLIO_SECONDS` |
| Workflow step and job | 52 and 60 minutes | [`daily-digest.yml`](../deploy/daily-digest.yml) |

`Gemini.limit_time` sets a deadline before each stage. With less than 30 seconds left, no request is sent. When the time is up, the digest goes out with what is ready, the remaining videos are listed as failed, and later runs pick them up while they are inside the lookback window. The portfolio section runs in a daemon thread, because the market data libraries have no overall time limit; a stuck call is abandoned.

**Alternative rejected.** Rely on the job timeout. It limits the runner minutes, but it throws away the work that is already done.

**Cost.** `run_minutes` is a target and not a hard stop. The stages after the videos can take up to 18 minutes together, so a run in which everything hangs ends around minute 48, plus any email retries. In a simulation with Gemini and the market data both hanging and slow feeds, the run took 44.1 minutes. A slow but healthy request is also cut off at 300 seconds.

## Scheduling and the gate

**Constraint.** GitHub's free scheduler typically starts a run 4 to 12 hours late (median about 8, worst almost 24) and keeps only one run waiting. More cron times in the same window therefore did not help.

**Decision.** Queue early and decide late. The [workflow](../deploy/daily-digest.yml) has 12 cron times, starting at 00:37 UTC. Whenever a run does start, `finfluencer-digest gate` ([`gate.py`](../src/finfluencer_digest/gate.py)) decides whether a digest is due:

```mermaid
flowchart TD
    start["A run starts"] --> manual{"Started by hand,<br/>without only_if_due?"}
    manual -- yes --> go["Build and send"]
    manual -- no --> sent{"Today's file<br/>in digests/?"}
    sent -- yes --> stop["Stop"]
    sent -- no --> hour{"earliest_hour reached,<br/>UK time?"}
    hour -- yes --> go
    hour -- no --> missed{"Yesterday's file<br/>missing?"}
    missed -- yes --> go
    missed -- no --> stop
```

The archive doubles as the lock. A run commits its digest back to the repository, a queued run checks out the latest `main` before it asks the gate, and the workflow's `concurrency` setting keeps two runs from overlapping.

Missed content is made up separately. The lookback window is 96 hours (example), and processed videos are skipped by ID. The queue takes the newest video of every channel first, then the second newest, so the channels at the end of the list are not always the ones left out ([`youtube.py`](../src/finfluencer_digest/youtube.py)).

For an exact time, an optional [Google Apps Script timer](../deploy/timer.gs) starts the workflow from outside with `only_if_due`, so the same gate applies.

**Alternative rejected.** A small server with cron. It would be punctual, but it has to be paid for, patched and monitored for one job a day.

**Cost.** Without the outside timer, the delivery time still depends on GitHub. A catch-up digest carries the date on which it runs, so the missed date stays empty in the archive. If the archive cannot be pushed after three attempts, a later run can send a second digest that day. The clock is UK time, fixed in [`config.py`](../src/finfluencer_digest/config.py).

## Consensus

**Constraint.** A model that is asked to find agreement tends to find some. In production, one commentator's view was sometimes written up as "consensus", and one company under two tickers (TSM and 2330.TW) hid a disagreement.

**Decision.** Code decides and the model writes. `stance_roster` in [`aggregate.py`](../src/finfluencer_digest/aggregate.py) applies fixed rules to the structured calls:

| Bullish commentators | Bearish commentators | Verdict |
|---|---|---|
| 2 or more | none | Consensus |
| none | 2 or more | Consensus |
| 1 or more | 1 or more | Disagreement |
| 1 | none | No verdict |
| none | 1 | No verdict |

- Neutral mentions are not a position and do not count.
- A commentator who appears on both sides, which can happen when a run covers several days, counts for neither.
- Tickers of one company or one index are merged first. The built-in table can be extended with `symbol_aliases`.

Gemini receives the finished lists and is told to take verdicts on stocks only from them. A day with a single commentator gets a different prompt that does not ask for consensus. If the request fails, the digest prints the computed lists instead.

**Alternative rejected.** Give the model the counts and stricter instructions. Version 1.1 worked that way. A rule that can be computed does not need to be requested.

**Cost.** Views on the economy have no ticker, so agreement on them is still the model's judgment. The prose is not checked against the lists afterwards; the stock table in the same digest, which code renders from the same counts, is the reference. A stance outside the three known labels counts as neutral.

## Portfolio section

**Constraint.** Holdings are private, free market data has gaps, and a model can present an indicator as news or name a source that does not exist.

**Decision.** Code does the arithmetic and Gemini sorts public evidence. Positions stay in files next to the configuration, and [`report.py`](../src/finfluencer_digest/portfolio/report.py) computes values, weights and risk flags locally. Gemini contributes one input to the flags, a theme name for each stock, unless the configuration sets it. The single Gemini request is built by `holding_payload` in [`analysis.py`](../src/finfluencer_digest/portfolio/analysis.py) from public facts only. [`test_only_public_data_is_sent`](../tests/test_analysis.py) fails if a quantity, cost, value, gain or broker name reaches the prompt.

The numbers and the news pass through three checks:

- **An item on the News line must cite a fetched source.** `cited_only` drops an item if its citation matches none of the sources collected for that stock. If nothing is left, the card shows the latest headlines. The bull and bear cases are not checked in this way.
- **A missing price stays visible.** `fill_missing_days` in [`market_data.py`](../src/finfluencer_digest/portfolio/market_data.py) repairs a gap in the daily history from 30-minute bars. A gap that cannot be repaired is shown as a dash, not as a two-day change under a one-day label.
- **Partial days are labelled.** A price from an open session is marked as intraday, and its volume is not compared with full days.

The prompt forbids trading instructions and price targets of the model's own. Longbridge credentials are used for quotes and news only.

**Alternative rejected.** Send the weights for a personal assessment. Concentration is a sum and a threshold, so code handles it and the weights are never sent to the model.

**Cost.** Tickers and company names are sent, so Gemini, like the news and price services, can see which stocks are looked up. On GitHub Actions, the holdings and the digest archive are stored in the reader's private repository, and the digest passes through Gmail. `cited_only` confirms that the source was fetched, not that the article supports the point. Trading hours and currencies are implemented for the United States and Hong Kong only.

## Localisation

**Constraint.** Videos arrive in two languages and readers use two languages. Labels, prompts and schema descriptions all influence the model's reply, so they have to match.

**Decision.** Text is data. Messages, labels and schema descriptions live in [`locales/`](../src/finfluencer_digest/locales), prompts live in [`prompts/`](../src/finfluencer_digest/prompts), and the code refers to both by key ([`i18n.py`](../src/finfluencer_digest/i18n.py)). Gemini writes in the language of the digest whatever language the video is in. The logic works on three codes, `bullish`, `bearish` and `neutral`; `stance_code` recognizes the labels of either language.

[`test_i18n.py`](../tests/test_i18n.py) keeps the catalogs in step. It fails if the languages differ in keys or placeholders, if the code asks for a message that does not exist, if a message is no longer used, or if Chinese text appears in the code.

**Alternative rejected.** Translate the finished digest with another request. That uses quota and adds a second place where names and numbers can change.

**Cost.** Every prompt exists twice, and the tests compare structure, not meaning. The language is set once per process, so one run writes one language.

## Testing

**Constraint.** The services cost quota, need keys and behave differently every day. The failures that matter most, such as a hanging request or a spent quota, cannot be produced on demand.

**Decision.** The outside world enters through a few replaceable parts: `Gemini._call`, its `sleep` and `clock`, and the feed readers and the time in `Runtime`. The suite has 210 tests, covers 96% of statements and branches, and finishes in a few seconds without a network or keys.

| What is tested | How | Where |
|---|---|---|
| Rotation, quotas, deadlines | Scripted replies and a fake clock | [`test_llm.py`](../tests/test_llm.py) |
| Delivery when parts fail | Every video fails, the portfolio section hangs, X is down | [`test_pipeline.py`](../tests/test_pipeline.py) |
| The gate | Too early, due, already sent, previous day missed | [`test_gate.py`](../tests/test_gate.py) |
| Market data gaps | Price histories with missing days | [`test_market_data.py`](../tests/test_market_data.py) |
| The whole pipeline | The demo runs with the network blocked; its output must equal the published samples in [English](sample-digest.md) and [Chinese](sample-digest.zh-CN.md) | [`test_demo.py`](../tests/test_demo.py) |

[CI](../.github/workflows/ci.yml) runs the linter, the tests on Python 3.12 and 3.13, the tests without the portfolio dependencies, the demo from the built wheel, and the demo on Windows. Real services are checked by hand with `--check`, `--list` and `--limit 1 --dry-run`.

**Alternative rejected.** Call Gemini in CI. A public repository would need a key, and builds would fail whenever the model is busy.

**Cost.** The tests cover the program, not the quality of the summaries. There is no labelled set of videos that measures how accurately stock calls are extracted, and the hit rates of the commentators are not measured yet. `data/calls.jsonl` records the calls needed for the second question.
