"""Orchestration: build universe, pre-screen cheaply, then score survivors."""

from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from .signals import ScanRow, score_row
from .universe import Listing, fetch_universe

EASTERN = ZoneInfo("America/New_York")
MARKET_OPEN = dtime(9, 30)
MARKET_CLOSE = dtime(16, 0)


@dataclass
class ScanConfig:
    min_market_cap: float = 1_000_000
    max_market_cap: float = 50_000_000
    min_price: float = 0.50
    max_price: float = 25.0
    min_avg_dollar_vol: float = 100_000
    min_rvol: float = 2.0
    top_n: int = 25
    max_workers: int = 16
    chunk_size: int = 180


def _elapsed_session_minutes(now_et: datetime) -> float:
    open_dt = now_et.replace(hour=9, minute=30, second=0, microsecond=0)
    close_dt = now_et.replace(hour=16, minute=0, second=0, microsecond=0)
    if now_et <= open_dt:
        return 0.0
    if now_et >= close_dt:
        return 390.0
    return (now_et - open_dt).total_seconds() / 60.0


def market_is_open(now_et: datetime | None = None) -> bool:
    now_et = now_et or datetime.now(EASTERN)
    if now_et.weekday() >= 5:
        return False
    return MARKET_OPEN <= now_et.time() <= MARKET_CLOSE


def _bulk_daily(symbols: list[str], chunk: int):
    """Download ~1mo of daily bars in chunks; yield (symbol, frame)."""
    import yfinance as yf

    for i in range(0, len(symbols), chunk):
        batch = symbols[i : i + chunk]
        try:
            data = yf.download(
                batch,
                period="1mo",
                interval="1d",
                group_by="ticker",
                auto_adjust=False,
                threads=True,
                progress=False,
            )
        except Exception as err:  # noqa: BLE001
            print(f"  warn: daily batch failed ({err})", file=sys.stderr)
            continue
        for sym in batch:
            try:
                frame = data[sym] if len(batch) > 1 else data
                frame = frame.dropna(how="all")
                if not frame.empty:
                    yield sym, frame
            except Exception:  # noqa: BLE001 - symbol missing in response
                continue


def _atr(daily: pd.DataFrame, period: int = 14) -> float:
    high, low, close = daily["High"], daily["Low"], daily["Close"]
    prev_close = close.shift(1)
    tr = pd.concat(
        [high - low, (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    return float(tr.tail(period).mean())


def _prescreen(universe: list[Listing], cfg: ScanConfig) -> list[tuple[Listing, dict]]:
    by_symbol = {lst.symbol.replace(".", "-"): lst for lst in universe}
    symbols = list(by_symbol)
    survivors: list[tuple[Listing, dict]] = []
    print(f"Pre-screening {len(symbols)} symbols on daily data...", file=sys.stderr)

    for sym, daily in _bulk_daily(symbols, cfg.chunk_size):
        if len(daily) < 5:
            continue
        last_close = float(daily["Close"].iloc[-1])
        if not (cfg.min_price <= last_close <= cfg.max_price):
            continue
        adv = float(daily["Volume"].tail(20).mean())
        if not np.isfinite(adv) or adv <= 0:
            continue
        if adv * last_close < cfg.min_avg_dollar_vol:
            continue
        survivors.append(
            (
                by_symbol[sym],
                {
                    "adv": adv,
                    "atr": _atr(daily),
                    "prior_high": float(daily["High"].iloc[-2]),
                    "last_close": last_close,
                },
            )
        )
    print(f"  {len(survivors)} symbols pass price / liquidity filter", file=sys.stderr)
    return survivors


def _market_cap(sym: str, last_close: float) -> float:
    import yfinance as yf

    try:
        fi = yf.Ticker(sym).fast_info
        mc = getattr(fi, "market_cap", None)
        if mc:
            return float(mc)
        shares = getattr(fi, "shares", None)
        if shares:
            return float(shares) * last_close
    except Exception:  # noqa: BLE001
        pass
    return float("nan")


def _score_symbol(
    listing: Listing, ctx: dict, elapsed: float, cfg: ScanConfig
) -> ScanRow | None:
    import yfinance as yf

    sym = listing.symbol.replace(".", "-")
    try:
        intraday = yf.Ticker(sym).history(
            period="1d", interval="1m", auto_adjust=False
        )
    except Exception:  # noqa: BLE001
        return None
    if intraday is None or intraday.empty or len(intraday) < 5:
        return None
    intraday = intraday.dropna(subset=["Close", "Volume"])
    if intraday.empty:
        return None

    market_cap = _market_cap(sym, ctx["last_close"])
    if np.isfinite(market_cap):
        if not (cfg.min_market_cap <= market_cap <= cfg.max_market_cap):
            return None

    row = score_row(
        symbol=listing.symbol,
        exchange=listing.exchange,
        name=listing.name,
        intraday=intraday,
        adv=ctx["adv"],
        atr=ctx["atr"],
        prior_high=ctx["prior_high"],
        market_cap=market_cap,
        elapsed_minutes=elapsed,
    )
    if row.rvol < cfg.min_rvol:
        return None
    return row


def run_scan(
    cfg: ScanConfig,
    t212_symbols: set[str] | None = None,
) -> list[ScanRow]:
    universe = fetch_universe()
    if t212_symbols is not None:
        universe = [
            l for l in universe if l.symbol.replace(".", "-") in t212_symbols
        ]
        print(
            f"Trading 212 filter -> {len(universe)} symbols", file=sys.stderr
        )

    survivors = _prescreen(universe, cfg)
    now_et = datetime.now(EASTERN)
    elapsed = _elapsed_session_minutes(now_et)
    if elapsed <= 0:
        print(
            "Note: US market is not open yet; intraday signals will be empty.",
            file=sys.stderr,
        )

    rows: list[ScanRow] = []
    with ThreadPoolExecutor(max_workers=cfg.max_workers) as pool:
        futures = {
            pool.submit(_score_symbol, lst, ctx, elapsed, cfg): lst
            for lst, ctx in survivors
        }
        for fut in as_completed(futures):
            try:
                row = fut.result()
            except Exception:  # noqa: BLE001
                row = None
            if row is not None:
                rows.append(row)

    rows.sort(key=lambda r: r.score, reverse=True)
    return rows[: cfg.top_n]
