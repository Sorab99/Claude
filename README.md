# Nanocap Surge Scanner

Scans **Nasdaq / NYSE** nanocap stocks for the conditions that typically
precede a sharp intraday move, ranking candidates so you can watch them over
roughly the next hour. Optionally restricts results to instruments you can
actually trade on **Trading 212**.

> **This is not a predictor and not financial advice.** Nothing can predict a
> surge. The tool measures *precursors* (volume blowout, momentum,
> breakouts). Nanocaps are extremely volatile, thinly traded, and prone to
> pump-and-dump. Use it as a watchlist generator, do your own research, and
> manage risk.

## What it measures

For each surviving symbol it computes, from 1-minute intraday bars, a
weighted composite score (0-100):

| Signal | Weight | Idea |
|---|---|---|
| Relative volume | 0.30 | Volume so far vs. expected by this point of the session |
| Momentum / acceleration | 0.25 | 15/30/60-min return, recent pace vs. earlier |
| Breakout | 0.15 | Trading above prior-day high / near day high |
| VWAP | 0.12 | Price extended above session VWAP |
| Buy pressure | 0.10 | Share of volume on up bars |
| Range expansion | 0.08 | Current bar range vs. ATR(14) |

Pre-filters keep only common shares (no ETFs / warrants / units / preferred)
within the configured market-cap, price, and average dollar-volume bands.

## Install

```bash
pip install -r requirements.txt
```

## Usage

```bash
# Full Nasdaq/NYSE nanocap scan, top 25 by score
python -m nanocap_scanner

# Restrict to Trading 212 instruments via an exported ticker list
python -m nanocap_scanner --t212-file my_t212_tickers.txt

# Or via the Trading 212 API (Settings -> API in the app)
T212_API_KEY=xxxx python -m nanocap_scanner

# Tune the bands and re-scan every 5 minutes during market hours
python -m nanocap_scanner --max-market-cap 75000000 --min-rvol 3 \
    --watch 300 --csv out.csv
```

Key options: `--min/max-market-cap`, `--min/max-price`,
`--min-avg-dollar-vol`, `--min-rvol`, `--top`, `--watch SECONDS`, `--csv`.

### Trading 212 filter

Trading 212 has no public unauthenticated instrument list. Provide one of:

* `--t212-file PATH` — a text/CSV file with one ticker per line (or a
  `ticker`/`symbol` column). Maintain it from the app's instrument list.
* `--t212-api-key KEY` / `T212_API_KEY` — queries the official
  `/equity/metadata/instruments` endpoint and keeps US equities.

Without either, the scan runs on the full Nasdaq/NYSE universe and says so.

## Data & limitations

* Market/symbol data comes from public Nasdaq Trader symbol files and Yahoo
  Finance (`yfinance`); both are best-effort and occasionally incomplete.
* Intraday signals are only meaningful while the US market is open
  (09:30-16:00 ET). Outside hours the scanner notes this.
* Market cap for nanocaps is often missing upstream; such symbols still pass
  the cap filter (reported as `n/a`) so they aren't silently dropped.

## Tests

```bash
python -m pytest tests/ -q
```

The scoring logic is covered by offline unit tests using synthetic data.
