"""Build the tradeable universe of Nasdaq / NYSE common shares.

Primary source is the SEC's ``company_tickers_exchange.json`` (ticker,
name, exchange) which is reliably reachable and lists SEC-registered
operating companies. The Nasdaq Trader pipe-delimited files are kept as a
fallback. Either way we keep only Nasdaq / NYSE common shares (no ETFs,
test issues, warrants, units, rights, or preferred) because those are the
instruments Trading 212 lists for US equities.
"""

from __future__ import annotations

import io
import time
from dataclasses import dataclass

import requests

SEC_TICKERS = "https://www.sec.gov/files/company_tickers_exchange.json"
SEC_HEADERS = {"User-Agent": "nanocap-scanner research contact@example.com"}

NASDAQ_LISTED = "https://www.nasdaqtrader.com/dynamic/SymbolDirectory/nasdaqlisted.txt"
OTHER_LISTED = "https://www.nasdaqtrader.com/dynamic/SymbolDirectory/otherlisted.txt"

# Suffix letters that mark non-common securities in the 5th position of a
# Nasdaq symbol (warrants, units, rights, preferred, when-issued, etc).
_BAD_SUFFIXES = set("WURPQ")


@dataclass(frozen=True)
class Listing:
    symbol: str
    name: str
    exchange: str  # "NASDAQ" or "NYSE"


def _get(url: str, retries: int = 4, headers: dict | None = None) -> str:
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            resp = requests.get(url, timeout=30, headers=headers)
            resp.raise_for_status()
            return resp.text
        except Exception as err:  # noqa: BLE001 - surface after retries
            last_err = err
            time.sleep(2 ** attempt)
    raise RuntimeError(f"Failed to download {url}: {last_err}")


def _parse_sec(text: str) -> list[Listing]:
    import json

    data = json.loads(text)
    fields = data["fields"]
    ci = fields.index("ticker")
    ni = fields.index("name")
    ei = fields.index("exchange")
    exch_map = {"nasdaq": "NASDAQ", "nyse": "NYSE"}
    out: list[Listing] = []
    for row in data["data"]:
        raw_exch = (row[ei] or "").strip().lower()
        if raw_exch not in exch_map:
            continue
        symbol = (row[ci] or "").strip().upper()
        if not _looks_like_common(symbol):
            continue
        out.append(
            Listing(symbol=symbol, name=row[ni], exchange=exch_map[raw_exch])
        )
    return out


def _looks_like_common(symbol: str) -> bool:
    if not symbol or not symbol.isalpha():
        # Reject symbols with dots/dashes (preferred, class shares oddities,
        # warrants like "ABCD.WS") which Trading 212 generally does not list.
        return False
    if len(symbol) == 5 and symbol[-1] in _BAD_SUFFIXES:
        return False
    return True


def _parse_pipe_file(text: str, exchange_default: str) -> list[Listing]:
    out: list[Listing] = []
    reader = io.StringIO(text)
    header = reader.readline().strip().split("|")
    idx = {col: i for i, col in enumerate(header)}
    for line in reader:
        line = line.rstrip("\n")
        if not line or line.startswith("File Creation Time"):
            continue
        parts = line.split("|")
        if len(parts) < len(header):
            continue

        def field(name: str) -> str:
            return parts[idx[name]].strip() if name in idx else ""

        if field("Test Issue") == "Y":
            continue
        if field("ETF") == "Y":
            continue

        if "ACT Symbol" in idx:  # otherlisted.txt format
            symbol = field("ACT Symbol")
            name = field("Security Name")
            exch_code = field("Exchange")
            # otherlisted Exchange codes: A=NYSE MKT, N=NYSE, P=NYSE Arca,
            # Z=BATS, V=IEX. Trading 212 US equities are NYSE / Nasdaq.
            if exch_code != "N":
                continue
            exchange = "NYSE"
        else:  # nasdaqlisted.txt format
            symbol = field("Symbol")
            name = field("Security Name")
            exchange = exchange_default

        if not _looks_like_common(symbol):
            continue
        out.append(Listing(symbol=symbol, name=name, exchange=exchange))
    return out


def _dedupe(listings: list[Listing]) -> list[Listing]:
    seen: set[str] = set()
    combined: list[Listing] = []
    for listing in listings:
        if listing.symbol in seen:
            continue
        seen.add(listing.symbol)
        combined.append(listing)
    return combined


def _from_sec() -> list[Listing]:
    return _dedupe(_parse_sec(_get(SEC_TICKERS, headers=SEC_HEADERS)))


def _from_nasdaq_trader() -> list[Listing]:
    nasdaq = _parse_pipe_file(_get(NASDAQ_LISTED), "NASDAQ")
    other = _parse_pipe_file(_get(OTHER_LISTED), "NYSE")
    return _dedupe(nasdaq + other)


def fetch_universe() -> list[Listing]:
    """Return the combined Nasdaq + NYSE common-share universe.

    Tries the SEC source first, then Nasdaq Trader. A source that returns
    an unusable payload (e.g. an HTML error stub) yields few/zero rows, so
    we fall back when a source produces an implausibly small list.
    """
    errors: list[str] = []
    for name, loader in (("SEC", _from_sec), ("NasdaqTrader", _from_nasdaq_trader)):
        try:
            listings = loader()
        except Exception as err:  # noqa: BLE001 - try next source
            errors.append(f"{name}: {err}")
            continue
        if len(listings) >= 500:
            return listings
        errors.append(f"{name}: only {len(listings)} symbols (likely blocked)")
    raise RuntimeError(
        "Could not build universe from any source -> " + "; ".join(errors)
    )
