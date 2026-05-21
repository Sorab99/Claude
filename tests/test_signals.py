"""Offline unit tests for the scoring logic (no network)."""

import numpy as np
import pandas as pd

from nanocap_scanner.signals import (
    relative_volume,
    score_row,
    vwap,
)


def _frame(closes, volumes):
    closes = np.asarray(closes, dtype=float)
    volumes = np.asarray(volumes, dtype=float)
    return pd.DataFrame(
        {
            "Open": closes,
            "High": closes * 1.01,
            "Low": closes * 0.99,
            "Close": closes,
            "Volume": volumes,
        }
    )


def test_relative_volume_scales_with_session_progress():
    # Half the day elapsed, already done a full day's average volume => 2x.
    assert relative_volume(1_000_000, adv=1_000_000, elapsed_minutes=195) == 2.0
    assert relative_volume(0, adv=1_000_000, elapsed_minutes=195) == 0.0
    assert relative_volume(500_000, adv=0, elapsed_minutes=195) == 0.0


def test_vwap_within_price_range():
    df = _frame([10, 11, 12], [100, 100, 100])
    vw = vwap(df)
    assert 9.0 < vw < 13.0


def test_surging_stock_scores_higher_than_flat_stock():
    n = 90
    surging = _frame(
        np.linspace(1.0, 1.6, n),  # +60% climb
        np.r_[np.full(60, 5_000), np.full(30, 80_000)],  # volume blowout
    )
    flat = _frame(
        np.full(n, 1.0),
        np.full(n, 5_000),
    )
    common = dict(
        exchange="NASDAQ",
        name="Test",
        adv=1_000_000,
        atr=0.05,
        prior_high=1.2,
        market_cap=20_000_000,
        elapsed_minutes=90,
    )
    hot = score_row(symbol="HOT", intraday=surging, **common)
    cold = score_row(symbol="COLD", intraday=flat, **common)

    assert hot.score > cold.score
    assert hot.broke_prior_high is True
    assert hot.rvol > cold.rvol
    assert 0.0 <= cold.score <= 100.0
    assert 0.0 <= hot.score <= 100.0


def test_score_row_handles_nan_market_cap():
    df = _frame(np.linspace(1.0, 1.1, 30), np.full(30, 10_000))
    row = score_row(
        symbol="X",
        exchange="NYSE",
        name="X Corp",
        intraday=df,
        adv=500_000,
        atr=0.03,
        prior_high=1.05,
        market_cap=float("nan"),
        elapsed_minutes=30,
    )
    assert row.market_cap == 0.0  # NaN coerced for CSV safety
    assert isinstance(row.score, float)
