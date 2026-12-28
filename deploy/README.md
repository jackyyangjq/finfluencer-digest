# Deploying with GitHub Actions

The digest can run every day on GitHub's free scheduler, with nothing left running on your own machine. The delivery time varies by hours unless you add the [optional timer](#an-exact-delivery-time-optional). The setup is a **private config repository**: a private repo of your own holds your settings, your holdings and the digest archive, and each run installs a pinned release of this package from GitHub.

## What goes in the private repo

| Path | Needed | What it is |
|---|---|---|
| `config.yaml` | yes | Language, channels, X accounts, models and other settings. Start from [`config.example.yaml`](../config.example.yaml). |
| `.github/workflows/daily-digest.yml` | yes | A copy of [`daily-digest.yml`](daily-digest.yml) in this folder. |
| `holdings_manual.yaml`, `portfolio/*.json` | no | Your holdings, only if you turn on the portfolio section (see below). |
| `digests/`, `state/`, `data/` | created by runs | The digest archive, the videos and posts already processed, and every stock call by each commentator. Committed back after each successful run. |

Keys and passwords never go in the repo. Keep `.env` on your own machine (list it in `.gitignore`) and store the values as GitHub Actions secrets.

## Setup

1. Create a private repository and add `config.yaml` and the workflow file. Set `language` in `config.yaml` to `en` or `zh`; it applies to the digest, the email and the prompts, whatever language the videos are in.
2. Add the secrets under Settings → Secrets and variables → Actions. `GEMINI_API_KEY`, `GMAIL_ADDRESS` and `GMAIL_APP_PASSWORD` are required; the rest are optional. [`.env.example`](../.env.example) says what each one is for and where to get it. With the GitHub CLI you can upload a filled-in `.env` in one go; delete the lines you left empty first:

   ```bash
   gh secret set -f .env -R <owner>/<config-repo>
   ```

3. Start a first run from the Actions tab (Daily digest → Run workflow) or with `gh workflow run daily-digest.yml -R <owner>/<config-repo>`. Tick "Only list new videos and posts" for a check that uses no Gemini quota and sends no email.

To try the same config on your own machine first, run these in the folder that holds `config.yaml`:

```bash
pip install "finfluencer-digest[portfolio] @ git+https://github.com/jackyyangjq/finfluencer-digest@v1.2.0"
finfluencer-digest --check                # Gemini key and models, Gmail login, channels, X accounts
finfluencer-digest --limit 1 --dry-run    # one video; the digest is saved to digests/ and not emailed
```

The command reads keys from environment variables, or from a `.env` next to `config.yaml`.

## When it runs

GitHub's free scheduler starts runs late, often by 4 to 12 hours, and keeps only one run waiting at a time. The workflow therefore starts queuing just after midnight UTC, and a gate step (the `finfluencer-digest gate` command) decides whether to go ahead: only after `earliest_hour` in `config.yaml`, and only if today's digest has not been sent yet. If yesterday's digest never went out, it catches up at any hour. The result is normally one email a day. A second one is possible if the archive cannot be pushed after sending, or if you start a run by hand, because manual runs skip the gate.

`earliest_hour` and the digest date follow UK time (Europe/London), which the package fixes for now.

If a run fails, GitHub notifies whoever added the workflow (by email, with default settings); the run log is on the Actions page.

### An exact delivery time (optional)

A free Google Apps Script timer can start the workflow within about 15 minutes of a set time:

1. Create a fine-grained GitHub token under Settings → Developer settings. Give it access to the config repository only, with the Actions permission set to read and write and nothing else.
2. Set `earliest_hour` in `config.yaml` to an hour before the first time in the script (7:45 by default, and Google may fire up to 15 minutes early); otherwise the gate turns that call away.
3. Create a project at [script.google.com](https://script.google.com) and paste in [`timer.gs`](timer.gs).
4. Under Project Settings → Script Properties, add `REPO` (`<owner>/<config-repo>`) and `GH_TOKEN` (the token). Do not put the token in the code.
5. Run `setup` once and approve the permissions Google asks for.

The timer passes `only_if_due`, so the gate applies to it as well. Renew the token before it expires; Google emails you when a call fails, and the GitHub schedule stays in place as a backup.

## Portfolio section (optional)

Set `portfolio.enabled: true` in `config.yaml` to add your holdings to each digest: a position overview with rule-based risk flags and market indices at the top, and, after the commentators' views, one card per holding with technicals, analyst targets, news and what the commentators said about it. A holding without a new price since the last digest gets no card; it is listed in one line, with any new commentator views on it. The workflow already installs the `[portfolio]` extra. Holdings files sit next to `config.yaml`:

- `holdings_manual.yaml` (the name is set by `portfolio.manual_file`), kept up to date by hand:

  ```yaml
  broker: My broker          # label shown in the digest
  updated: 2026-09-01        # when you last edited this file
  positions:
    - {symbol: NVDA.US, name: NVIDIA, quantity: 10, cost_price: 100.0, currency: USD}
  cash: {USD: 1000}
  ```

- `portfolio/*.json`: one snapshot per broker account, with the same position fields plus `broker`, `as_of`, `currency` and `total_cash`. Optional: `funds`, a list of `{name, units, nav, currency}` for money-market and bond funds, counted at the stored net asset value. A script that reads your broker's API can write these files.

Symbols use Longbridge format (`NVDA.US`, `700.HK`). Only public data (tickers, prices, news) is sent to Gemini, never your quantities, costs or amounts. Prices, ratings and earnings dates come from Yahoo Finance through yfinance, a free unofficial library that sometimes lacks a day. When their secrets are set, Longbridge adds live quotes and news, and Finnhub adds news.

## Costs and limits

- Gemini's free tier covers roughly 8 hours of YouTube video a day. Reading YouTube links directly is still a preview feature, and Google may change its rules or pricing.
- In a private repo, every run counts against your account's free monthly Actions minutes: each check is billed as at least one minute. A digest run took about 23 minutes in the median with 16 channels, and version 1.2.0 aims for at most 40.
- The X accounts are read through the free FxTwitter API, which is unofficial and may stop working; a failure is mentioned on Mondays only.
