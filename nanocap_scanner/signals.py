"""Surge-precursor signal computation and scoring.

There is no way to *predict* a surge. What this module does is measure the
conditions that empirically precede sharp intraday moves in very small caps:
a volume blowout, price accelerating, a breakout over a reference level,
trading above VWAP with buyers in control, and range expansion versus the
stock's normal volatility. Each signal is normalised to roughly 0-1 and
combined into a weighted composite the scanner ranks on.

All functions are pure and operate on pandas frames so they can be unit
tested with synthetic data, without any network access.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict

import numpy as np
import pandas as pd

# Composite weights. Volume and momentum dominate because in nanocaps a
# real surge is almost always preceded by a relative-volume explosion.
WEIGHTS = {
    "rvol": 0.30,
    "momentum": 0.25,
    "breakout": 0.15,
    "vwap": 0.12,
    "buy_pressure": 0.10,
    "range_expansion": 0.08,
}


@dataclass
class ScanRow:
    symbol: str
    exchange: str
    name: str
    price: float
    market_cap: float
    avg_dollar_vol: float
    rvol: float
    ret_15m: float
    ret_30m: float
    ret_60m: float
    pct_from_vwap: float
    pct_to_day_high: float
    broke_prior_high: bool
    score: float

    def as_dict(self) -> dict:
        return asdict(self)


def _safe(value: float, default: float = 0.0) -> float:
    return default if value is None or not np.isfinite(value) else float(value)


def _clip01(value: float) -> float:
    return float(min(1.0, max(0.0, value)))


def relative_volume(today_volume: float, adv: float, elapsed_minutes: float) -> float:
    """Volume so far vs the volume we'd expect by this point of the session.

    `adv` is the 20-day average *daily* volume; we scale it by the fraction
    of the 390-minute regular session that has elapsed.
    """
    if adv <= 0 or elapsed_minutes <= 0:
        return 0.0
    expected = adv * min(elapsed_minutes, 390) / 390.0
    if expected <= 0:
        return 0.0
    return today_volume / expected


def vwap(intraday: pd.DataFrame) -> float:
    typical = (intraday["High"] + intraday["Low"] + intraday["Close"]) / 3.0
    vol = intraday["Volume"].replace(0, np.nan)
    denom = vol.sum()
    if not np.isfinite(denom) or denom <= 0:
        return float(intraday["Close"].iloc[-1])
    return float((typical * vol).sum() / denom)


def _return_over(intraday: pd.DataFrame, minutes: int) -> float:
    if len(intraday) < 2:
        return 0.0
    bars = min(len(intraday) - 1, max(1, minutes))
    start = float(intraday["Close"].iloc[-bars - 1])
    end = float(intraday["Close"].iloc[-1])
    if start <= 0:
        return 0.0
    return (end / start - 1.0) * 100.0


def _buy_pressure(intraday: pd.DataFrame, lookback: int = 30) -> float:
    window = intraday.tail(lookback)
    if window.empty:
        return 0.0
    up = window["Close"] >= window["Open"]
    up_vol = float(window.loc[up, "Volume"].sum())
    total = float(window["Volume"].sum())
    if total <= 0:
        return 0.5
    return up_vol / total


def score_row(
    *,
    symbol: str,
    exchange: str,
    name: str,
    intraday: pd.DataFrame,
    adv: float,
    atr: float,
    prior_high: float,
    market_cap: float,
    elapsed_minutes: float,
) -> ScanRow:
    """Compute all signals for one symbol and return a scored row.

    `intraday` must have columns Open/High/Low/Close/Volume, one row per
    1-minute bar for the current session, oldest first.
    """
    price = float(intraday["Close"].iloc[-1])
    today_volume = float(intraday["Volume"].sum())
    avg_dollar_vol = adv * price

    rvol = relative_volume(today_volume, adv, elapsed_minutes)
    ret_15m = _return_over(intraday, 15)
    ret_30m = _return_over(intraday, 30)
    ret_60m = _return_over(intraday, 60)

    vw = vwap(intraday)
    pct_from_vwap = (price / vw - 1.0) * 100.0 if vw > 0 else 0.0

    day_high = float(intraday["High"].max())
    pct_to_day_high = (day_high / price - 1.0) * 100.0 if price > 0 else 0.0
    broke_prior_high = bool(prior_high > 0 and day_high > prior_high)

    buy_pressure = _buy_pressure(intraday)

    last_range = float(intraday["High"].iloc[-1] - intraday["Low"].iloc[-1])
    range_expansion = last_range / atr if atr > 0 else 0.0

    # --- normalise each signal to ~0-1 ------------------------------------
    s_rvol = _clip01((rvol - 1.0) / 5.0)            # 1x -> 0, 6x -> 1
    accel = ret_15m - (ret_60m - ret_15m) / 3.0     # recent vs earlier pace
    s_momentum = _clip01((ret_30m + max(accel, 0.0)) / 12.0)
    s_breakout = 1.0 if broke_prior_high else _clip01(1.0 - pct_to_day_high / 3.0)
    s_vwap = _clip01(pct_from_vwap / 4.0) if pct_from_vwap > 0 else 0.0
    s_buy = _clip01((buy_pressure - 0.5) / 0.3)
    s_range = _clip01((range_expansion - 1.0) / 3.0)

    score = (
        WEIGHTS["rvol"] * s_rvol
        + WEIGHTS["momentum"] * s_momentum
        + WEIGHTS["breakout"] * s_breakout
        + WEIGHTS["vwap"] * s_vwap
        + WEIGHTS["buy_pressure"] * s_buy
        + WEIGHTS["range_expansion"] * s_range
    ) * 100.0

    return ScanRow(
        symbol=symbol,
        exchange=exchange,
        name=name,
        price=round(price, 4),
        market_cap=_safe(market_cap),
        avg_dollar_vol=round(_safe(avg_dollar_vol), 0),
        rvol=round(_safe(rvol), 2),
        ret_15m=round(ret_15m, 2),
        ret_30m=round(ret_30m, 2),
        ret_60m=round(ret_60m, 2),
        pct_from_vwap=round(pct_from_vwap, 2),
        pct_to_day_high=round(pct_to_day_high, 2),
        broke_prior_high=broke_prior_high,
        score=round(score, 2),
    )
