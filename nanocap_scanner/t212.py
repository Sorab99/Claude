"""Restrict the universe to instruments tradeable on Trading 212.

Trading 212 does not publish an unauthenticated instrument list. Two ways
to supply one:

1. A local text/CSV file with one ticker per line (or a column named
   "ticker"/"symbol"). Export this from the Trading 212 app or maintain
   it by hand. Pass it with --t212-file.

2. The Trading 212 public API. Create an API key in the app
   (Settings -> API) and pass it with --t212-api-key (or the
   T212_API_KEY env var). We query the /equity/metadata/instruments
   endpoint and keep US equities, mapping their tickers back to the
   plain Nasdaq/NYSE symbol.

If neither is provided the scanner runs on the full Nasdaq/NYSE universe
and simply notes that the Trading 212 filter was skipped.
"""

from __future__ import annotations

import csv
import os
import time

import requests

_LIVE = "https://live.trading212.com/api/v0/equity/metadata/instruments"
_DEMO = "https://demo.trading212.com/api/v0/equity/metadata/instruments"


def load_from_file(path: str) -> set[str]:
    symbols: set[str] = set()
    with open(path, newline="") as fh:
        sample = fh.read(2048)
        fh.seek(0)
        has_header = "ticker" in sample.lower() or "symbol" in sample.lower()
        if "," in sample or has_header:
            reader = csv.DictReader(fh) if has_header else csv.reader(fh)
            for row in reader:
                if isinstance(row, dict):
                    val = row.get("ticker") or row.get("symbol") or row.get("Ticker") or row.get("Symbol")
                else:
                    val = row[0] if row else None
                if val:
                    symbols.add(_normalise(val))
        else:
            for line in fh:
                line = line.strip()
                if line:
                    symbols.add(_normalise(line))
    symbols.discard("")
    return symbols


def load_from_api(api_key: str, demo: bool = False) -> set[str]:
    url = _DEMO if demo else _LIVE
    last_err: Exception | None = None
    for attempt in range(4):
        try:
            resp = requests.get(url, headers={"Authorization": api_key}, timeout=60)
            resp.raise_for_status()
            data = resp.json()
            break
        except Exception as err:  # noqa: BLE001
            last_err = err
            time.sleep(2 ** attempt)
    else:
        raise RuntimeError(f"Trading 212 API request failed: {last_err}")

    symbols: set[str] = set()
    for inst in data:
        if inst.get("type") != "STOCK":
            continue
        # T212 tickers look like "AAPL_US_EQ"; the leading token is the
        # underlying exchange symbol.
        ticker = inst.get("ticker", "")
        if "_US_EQ" not in ticker:
            continue
        symbols.add(_normalise(ticker.split("_", 1)[0]))
    symbols.discard("")
    return symbols


def _normalise(value: str) -> str:
    return value.strip().upper().replace(".", "-")


def resolve_t212_symbols(
    file_path: str | None,
    api_key: str | None,
    demo: bool = False,
) -> set[str] | None:
    """Return the allowed symbol set, or None if filtering is disabled."""
    if file_path:
        return load_from_file(file_path)
    api_key = api_key or os.environ.get("T212_API_KEY")
    if api_key:
        return load_from_api(api_key, demo=demo)
    return None
