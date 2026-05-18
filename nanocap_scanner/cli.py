"""Command line entrypoint."""

from __future__ import annotations

import argparse
import csv
import sys
import time

from .scanner import ScanConfig, market_is_open, run_scan
from .t212 import resolve_t212_symbols


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="nanocap-scanner",
        description=(
            "Scan Nasdaq / NYSE nanocaps for intraday surge precursors "
            "(unusual volume, momentum, breakouts) over a ~1h window."
        ),
    )
    p.add_argument("--min-market-cap", type=float, default=1_000_000)
    p.add_argument("--max-market-cap", type=float, default=50_000_000)
    p.add_argument("--min-price", type=float, default=0.50)
    p.add_argument("--max-price", type=float, default=25.0)
    p.add_argument("--min-avg-dollar-vol", type=float, default=100_000)
    p.add_argument("--min-rvol", type=float, default=2.0)
    p.add_argument("--top", type=int, default=25, dest="top_n")
    p.add_argument("--workers", type=int, default=16, dest="max_workers")
    p.add_argument("--t212-file", default=None,
                   help="Local file of Trading 212 tickers (one per line/CSV).")
    p.add_argument("--t212-api-key", default=None,
                   help="Trading 212 API key (or set T212_API_KEY env var).")
    p.add_argument("--t212-demo", action="store_true",
                   help="Use the Trading 212 demo API host.")
    p.add_argument("--csv", default=None, help="Write results to this CSV path.")
    p.add_argument("--watch", type=int, default=0, metavar="SECONDS",
                   help="Re-run every N seconds while the market is open.")
    return p


def _print_table(rows) -> None:
    if not rows:
        print("\nNo candidates matched the filters.")
        return
    hdr = (
        f"{'SYM':<8}{'EXCH':<7}{'PRICE':>8}{'MCAP$M':>9}"
        f"{'RVOL':>7}{'15m%':>8}{'30m%':>8}{'60m%':>8}"
        f"{'vsVWAP':>8}{'BRK':>5}{'SCORE':>8}  NAME"
    )
    print("\n" + hdr)
    print("-" * len(hdr))
    for r in rows:
        mcap = f"{r.market_cap/1e6:.1f}" if r.market_cap == r.market_cap else "  n/a"
        print(
            f"{r.symbol:<8}{r.exchange:<7}{r.price:>8.3f}{mcap:>9}"
            f"{r.rvol:>7.1f}{r.ret_15m:>8.2f}{r.ret_30m:>8.2f}{r.ret_60m:>8.2f}"
            f"{r.pct_from_vwap:>8.2f}{('Y' if r.broke_prior_high else '-'):>5}"
            f"{r.score:>8.2f}  {r.name[:40]}"
        )


def _write_csv(rows, path: str) -> None:
    with open(path, "w", newline="") as fh:
        writer = csv.DictWriter(
            fh, fieldnames=list(rows[0].as_dict().keys()) if rows else ["symbol"]
        )
        writer.writeheader()
        for r in rows:
            writer.writerow(r.as_dict())
    print(f"\nWrote {len(rows)} rows to {path}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    cfg = ScanConfig(
        min_market_cap=args.min_market_cap,
        max_market_cap=args.max_market_cap,
        min_price=args.min_price,
        max_price=args.max_price,
        min_avg_dollar_vol=args.min_avg_dollar_vol,
        min_rvol=args.min_rvol,
        top_n=args.top_n,
        max_workers=args.max_workers,
    )

    try:
        t212 = resolve_t212_symbols(
            args.t212_file, args.t212_api_key, demo=args.t212_demo
        )
    except Exception as err:  # noqa: BLE001
        print(f"Trading 212 filter error: {err}", file=sys.stderr)
        return 2
    if t212 is None:
        print(
            "Trading 212 filter skipped (no --t212-file / API key). "
            "Scanning full Nasdaq/NYSE universe.",
            file=sys.stderr,
        )

    print(
        "DISCLAIMER: heuristic screen of surge precursors, NOT a prediction "
        "or financial advice. Nanocaps are highly volatile and illiquid.",
        file=sys.stderr,
    )

    def once() -> None:
        rows = run_scan(cfg, t212)
        _print_table(rows)
        if args.csv:
            _write_csv(rows, args.csv)

    if args.watch <= 0:
        once()
        return 0

    while True:
        if not market_is_open():
            print("Market closed; waiting...", file=sys.stderr)
        else:
            print(f"\n=== scan @ {time.strftime('%H:%M:%S')} ===", file=sys.stderr)
            once()
        time.sleep(args.watch)


if __name__ == "__main__":
    raise SystemExit(main())
