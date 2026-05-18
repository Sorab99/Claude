"""Build the tradeable universe of Nasdaq / NYSE common shares.

Symbol lists are published by Nasdaq Trader as pipe-delimited text files.
We keep only common shares (no ETFs, test issues, warrants, units, rights,
preferred, or non-NYSE/Nasdaq exchanges) because those are the instruments
Trading 212 lists for US equities.
"""

from __future__ import annotations

import io
import time
from dataclasses import dataclass

import requests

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


def _get(url: str, retries: int = 4) -> str:
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            resp = requests.get(url, timeout=30)
            resp.raise_for_status()
            return resp.text
        except Exception as err:  # noqa: BLE001 - surface after retries
            last_err = err
            time.sleep(2 ** attempt)
    raise RuntimeError(f"Failed to download {url}: {last_err}")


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


def fetch_universe() -> list[Listing]:
    """Return the combined Nasdaq + NYSE common-share universe."""
    nasdaq = _parse_pipe_file(_get(NASDAQ_LISTED), "NASDAQ")
    other = _parse_pipe_file(_get(OTHER_LISTED), "NYSE")
    seen: set[str] = set()
    combined: list[Listing] = []
    for listing in nasdaq + other:
        if listing.symbol in seen:
            continue
        seen.add(listing.symbol)
        combined.append(listing)
    return combined
