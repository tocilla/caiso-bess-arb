"""Backfill CAISO LMPs (RTD 5-min + DAM hourly) at TH_SP15 to a parquet cache.

Iterates 30-day chunks via `src.data.caiso.get_lmp_chunk`. Idempotent — already-
cached chunks are skipped. Safe to interrupt and resume.

Usage:
    python scripts/fetch_caiso_lmp.py --start 2018-01-01 --end 2026-04-27
    python scripts/fetch_caiso_lmp.py --start 2018-01-01 --markets dam   # DAM-only
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from src.data.caiso import (  # noqa: E402
    CHUNK_DAYS,
    DEFAULT_HUB,
    MARKET_DAM,
    MARKET_RTD,
    SUPPORTED_MARKETS,
    _chunk_path,
    _iter_chunks,
    coverage_summary,
    get_lmp_chunk,
    resolve_hub,
)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--start", default="2018-01-01")
    p.add_argument("--end", default=None, help="exclusive upper bound; defaults to today UTC")
    p.add_argument("--location", default=DEFAULT_HUB)
    p.add_argument(
        "--markets",
        nargs="+",
        default=["rtd", "dam"],
        choices=["rtd", "dam"],
        help="which markets to backfill",
    )
    p.add_argument("--refresh", action="store_true", help="re-download even if cached")
    return p.parse_args()


def market_key(short: str) -> str:
    return {"rtd": MARKET_RTD, "dam": MARKET_DAM}[short]


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stdout,
    )
    args = parse_args()

    start = pd.Timestamp(args.start).to_pydatetime()
    end = (
        pd.Timestamp(args.end).to_pydatetime()
        if args.end
        else datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    )
    location = resolve_hub(args.location)

    chunks = list(_iter_chunks(start, end))
    print(f"Backfill plan: {location}, {len(chunks)} chunks of up to {CHUNK_DAYS} days "
          f"× {len(args.markets)} markets = {len(chunks) * len(args.markets)} pulls")
    print(f"Range: {start.date()} → {end.date()}")
    print()

    total_pulls = 0
    total_skipped = 0
    failures: list[tuple[str, datetime]] = []
    t0 = time.time()

    for short in args.markets:
        market = market_key(short)
        print(f"--- {market} ---")
        for i, (cs, ce) in enumerate(chunks, 1):
            path = _chunk_path(market, location, cs)
            if path.exists() and not args.refresh:
                total_skipped += 1
                continue
            try:
                df = get_lmp_chunk(market, location, cs, ce, refresh=args.refresh)
                total_pulls += 1
                expected = (
                    int((ce - cs).total_seconds() / 60 / 5)
                    if market == MARKET_RTD
                    else int((ce - cs).total_seconds() / 3600)
                )
                pct = 100.0 * len(df) / expected if expected else float("nan")
                print(
                    f"  [{i:3d}/{len(chunks)}] {cs.date()} → {ce.date()}: "
                    f"{len(df):>5d} rows ({pct:.1f}% of expected {expected})"
                )
            except Exception as e:  # noqa: BLE001
                failures.append((market, cs))
                print(f"  [{i:3d}/{len(chunks)}] {cs.date()} → {ce.date()}: FAILED — {e}")

    elapsed = time.time() - t0
    print()
    print(f"=== summary ===")
    print(f"pulls:    {total_pulls}")
    print(f"skipped:  {total_skipped}")
    print(f"failures: {len(failures)}")
    print(f"elapsed:  {elapsed:.1f} s ({elapsed/60:.1f} min)")
    if failures:
        print("Failed chunks:")
        for m, cs in failures:
            print(f"  {m} {cs.date()}")

    print()
    for short in args.markets:
        market = market_key(short)
        cov = coverage_summary(market, location)
        print(f"{market} coverage: {len(cov)} chunks, {cov['n_rows'].sum():,} rows total")

    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
