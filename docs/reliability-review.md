# Reliability review, 25 September to 27 December 2026

A review of three months of daily production on versions 1.0 and 1.1, and of the changes it led to in version 1.2.0. It looks at the system, not at people.

## Summary

A digest was due on 94 days. 81 went out and 13 did not.

- On 7 days, one Gemini request without a timeout hung until GitHub cancelled the job at 60 minutes.
- On 6 days, GitHub started the run so late that it was past midnight, and the rule "not before 8:00" turned it away.

The digests that did go out arrived late, at 15:26 UK time in the median. Some new videos were never watched, and some figures and labels were wrong. The program itself reported few of these failures: it had no check that a digest existed for each day, and wrong figures raised no error.

Version 1.2.0 addresses each cause. It has passed simulations and one live trial. It has not yet run in production for weeks, so this review makes no claim about its long-term reliability.

## Impact

| Measure | Result |
|---|---|
| Digests delivered | 81 of 94 (86%) |
| Days lost to a hanging request | 7 |
| Days lost to a start after midnight | 6 |
| Delivery time on the 81 days, UK time | earliest 09:25, median 15:26, latest 23:09 |
| New videos never watched | 24 of the 162 that could still be checked (15%) |
| Requests to the preferred model answered "busy" (503) | about 76% |
| X posts | mostly unreadable since late November |
| Cost of Gemini | $0, on the free tier |

Four kinds of error also reached digests that were delivered:

- When Yahoo Finance lacked a day, a price change over two days was shown as a change over one day.
- During trading hours, the volume of half a day was compared with the volume of full days.
- The view of one commentator was sometimes written up as "consensus".
- TSMC appeared under two tickers, TSM and 2330.TW, which hid a disagreement between commentators.

## Timeline and method

| Date in 2026 | Event |
|---|---|
| 22 September | First digest in production |
| 23 September | Version 1.0.0 published |
| 25 September | Start of the review period |
| 21 October | Version 1.1.0 published: share classes merged, shorter digest |
| Late November | The free X API becomes mostly unreadable |
| 27 December | End of the review period |
| 28 December | Archive and run history analysed, version 1.2.0 tested with real videos |

The figures come from two records that the system leaves behind by itself:

- **The digest archive.** Every run that succeeds commits its digest as a file named after the date. A date without a file is a missed day.
- **The GitHub Actions run history.** It shows when each run started and how it ended. This gives the scheduler's delay and separates cancelled runs from rejected ones.

The number of missed videos is based only on the 162 videos that could still be checked at the time of the review. The share of "busy" answers applies to one model, gemini-3.8-flash, which was first in the list at the time.

## Root causes

| Symptom | Cause | What the program reported | Fix in 1.2.0 | Code |
|---|---|---|---|---|
| No digest on 7 days | A Gemini request had no timeout. One hanging request held the run until the job limit, and finished summaries were lost with it | Nothing: no digest was written, and no check looked for one | Time limits on every request and every stage; the digest goes out with what is ready | [`llm.py`](../src/finfluencer_digest/llm.py), [`pipeline.py`](../src/finfluencer_digest/pipeline.py) |
| No digest on 6 days | The run started after midnight, and the gate accepted nothing before 8:00 | A refused check, which ends as a successful run | A day that was missed completely is made up at any hour | [`gate.py`](../src/finfluencer_digest/gate.py) |
| Median delivery at 15:26 | GitHub starts scheduled runs 4 to 12 hours late and keeps only one waiting, so more cron times in the same window did not help | The date of the digest, not the delay | Queuing starts just after midnight UTC; an outside timer is available for exact times | [`daily-digest.yml`](../deploy/daily-digest.yml), [`timer.gs`](../deploy/timer.gs) |
| 24 videos never watched | The lookback window was 36 hours, and missed days were not made up | Nothing: a video that left the window was not mentioned | A window of 96 hours; the newest video of each channel comes first | [`config.example.yaml`](../config.example.yaml), [`youtube.py`](../src/finfluencer_digest/youtube.py) |
| Daily quota wasted on a busy model | Up to three attempts on one model before the next was tried. Failed attempts count against about 20 requests a day | Successful requests only, in the usage line of the digest | Models take turns, a stuck model rests, and 120 seconds are reserved for a high-quota fallback | [`llm.py`](../src/finfluencer_digest/llm.py) |
| One view reported as "consensus" | The model judged what counts as consensus | Nothing: the text was not compared with the counted stances | Code decides from the structured calls, and the model only writes | [`aggregate.py`](../src/finfluencer_digest/aggregate.py) |
| A hidden disagreement | The alias table covered share classes, not foreign listings | Two separate table rows | TSMC's tickers and common index symbols are merged | [`aggregate.py`](../src/finfluencer_digest/aggregate.py) |
| Two-day change shown as one day | The code took the previous row of the price history as the previous day | The wrong figure, without an error | Gaps are repaired from 30-minute bars or shown as a dash | [`market_data.py`](../src/finfluencer_digest/portfolio/market_data.py) |
| Misleading volume | The volume of an open session was compared with full days | The wrong comparison, without an error | Intraday values are labelled; volume is compared only when the day is complete | [`technicals.py`](../src/finfluencer_digest/portfolio/technicals.py) |
| No X posts | The unofficial API stopped answering for most reads | Each failure, in the digest | Accounts are read a second time after the videos; an outage is mentioned on Mondays only | [`pipeline.py`](../src/finfluencer_digest/pipeline.py) |

Two causes made each other worse. A missed day pushed videos out of the 36-hour window, so a delivery failure also became a gap in the content.

## What changed in 1.2.0

- **Bounded time.** In the example configuration a request gets 300 seconds and the run aims for 40 minutes. The portfolio section gets 8 minutes. See [Time budgets](architecture.md#time-budgets).
- **Rotation instead of repetition.** The better models take turns for two rounds before the fallback answers. A timeout rests a model for 15 minutes, and a spent daily quota removes it for the run. See [Model rotation](architecture.md#model-rotation).
- **Catching up.** The schedule queues early, the gate makes up a missed day, and the longer window recovers videos over the following days. See [Scheduling and the gate](architecture.md#scheduling-and-the-gate).
- **Verdicts from code.** Consensus and disagreement follow fixed rules. See [Consensus](architecture.md#consensus).
- **Visible gaps.** A value that cannot be computed is shown as a dash, and partial days are labelled. See [Portfolio section](architecture.md#portfolio-section).

These points remain open:

- Without the outside timer, the delivery time still depends on GitHub's scheduler.
- The program sends no alert when a digest is missing. The next run makes up for it without saying so.
- X posts still depend on the same unofficial API.
- The accuracy of the summaries themselves has not been measured.

## Verification

**Simulated failures.** The "before" column is a release candidate of 1.2.0 before the last round of fixes, not version 1.1.

| Scenario | Before | 1.2.0 |
|---|---|---|
| All three better models hang | 41.6 minutes, 3 of 15 videos finished | 23.9 minutes, 15 of 15 finished |
| Gemini and the market data hang, feeds are slow | 52.9 minutes | 44.1 minutes |

The workflow stops the digest step at 52 minutes and the job at 60. In the second scenario the release candidate would have passed the step limit before the digest went out. Version 1.2.0 finishes about 8 minutes before it.

**Live trial.** On 28 December, eight real videos were processed, limited to the first 10 minutes of each. During the trial Gemini returned 503 errors, some requests timed out, and two daily quotas were spent. All eight videos finished, in about 7 minutes in total.

**Regression.** While the code was moved to English and the second language was added, a separate harness ran the old and the new code on scripted scenarios to confirm that the Chinese output did not change. The harness is not part of this repository. The public suite has 210 tests with 96% coverage, including tests for [time limits and rotation](../tests/test_llm.py), [catching up](../tests/test_gate.py) and [failures during a run](../tests/test_pipeline.py).

**Still to come.** Simulations and one trial do not replace weeks of production. The measures to repeat are the ones in this review: digests delivered out of digests due, delivery time, and videos never watched.

## Lessons

1. **A timeout on the job is not a timeout on the work.** An outer limit ends the process and discards its results. Put the limit on each model call and each stage, so that the run can still deliver what it has.
2. **Monitor the outcome, not the exit code.** A rejected check was as green in the run history as a delivered digest. The question that finds the problem is whether today's output exists.
3. **Let code decide what can be computed, and let the model write.** Counting who agrees is arithmetic. A model that does it will sometimes be wrong in fluent sentences.
4. **On a limited quota, every retry has a price.** Failed calls count too. Spread attempts over several models, remember which ones are down, and keep a reserve for the fallback.
5. **Make gaps visible.** A dash or a line about a failed video costs little trust. A plausible wrong number costs much more, because nobody looks for it.
