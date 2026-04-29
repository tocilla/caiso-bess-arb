"""Run the natural-spread floor + LP perfect-foresight ceiling + simple
forecast baselines on CAISO TH_SP15 RTD LMPs across the full 2018→present
window.

This is the **phase-1 difficulty-bar measurement** per
[PLAN.md](../PLAN.md) §3 and the project kickoff. It tells us:

  - How much money is in the daily price spread before any forecasting
    skill (floor).
  - The theoretical maximum a perfect-foresight battery could earn (ceiling).
  - What fraction of the ceiling each deployable baseline captures
    (persistence, seasonal-naive, fixed-time, do-nothing).

Output:
  - prints a comparison table
  - writes results/floor_and_ceiling.csv

Usage:
    python scripts/run_floor_and_ceiling.py
    python scripts/run_floor_and_ceiling.py --quick    # first 90 days (smoke)
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402
import yaml  # noqa: E402

from src.baselines import daily_oracle_schedule, daily_spread_gated_schedule  # noqa: E402
from src.battery import BatterySpec  # noqa: E402
from src.data.caiso import DEFAULT_HUB, MARKET_RTD, get_lmp_series  # noqa: E402
from src.dispatch import run_dispatch  # noqa: E402
from src.forecasters import (  # noqa: E402
    persistence_forecast_same_interval_yesterday,
    seasonal_naive_forecast,
)
from src.metrics import summarize  # noqa: E402
from src.optimization import perfect_foresight_schedule  # noqa: E402

INTERVAL_MIN = 5
INTERVAL_HOURS = INTERVAL_MIN / 60.0
INTERVALS_PER_DAY = 24 * 60 // INTERVAL_MIN  # 288 for 5-min
TZ = "US/Pacific"


def load_battery_spec() -> BatterySpec:
    with (ROOT / "configs/battery.yaml").open() as f:
        cfg = yaml.safe_load(f)
    return BatterySpec(**cfg)


def load_splits() -> dict:
    with (ROOT / "configs/splits.yaml").open() as f:
        return yaml.safe_load(f)


def fixed_time_of_day_schedule(prices: pd.Series, spec: BatterySpec) -> pd.Series:
    """Charge at every interval whose local hour matches the most common
    'cheapest hour of day' across the training prefix; discharge at the
    most common 'most-expensive hour' counterpart. No forecast.

    Per METHODOLOGY §4.2. Picks one charge hour and one discharge hour using
    only the training-set prefix to avoid look-ahead.
    """
    local = prices.index.tz_convert(TZ)
    by_day_hour = (
        prices.groupby([local.date, local.hour])
        .mean()
        .rename_axis(["day", "hour"])
        .reset_index()
        .rename(columns={prices.name: "price"})
    )
    # Find each day's argmin / argmax hour, then mode across days.
    cheapest_hour = by_day_hour.loc[by_day_hour.groupby("day")["price"].idxmin(), "hour"].mode().iat[0]
    pricey_hour = by_day_hour.loc[by_day_hour.groupby("day")["price"].idxmax(), "hour"].mode().iat[0]
    schedule = pd.Series(0.0, index=prices.index, name="grid_power_mw")
    schedule.loc[local.hour == cheapest_hour] = spec.power_mw
    schedule.loc[local.hour == pricey_hour] = -spec.power_mw
    return schedule


def run_strategy(
    name: str,
    schedule: pd.Series,
    realized: pd.Series,
    spec: BatterySpec,
) -> dict:
    """Execute a schedule against realized prices and summarize."""
    t0 = time.time()
    result = run_dispatch(schedule, realized, spec, interval_hours=INTERVAL_HOURS)
    s = summarize(result, tz=TZ)
    s["strategy"] = name
    s["dispatch_seconds"] = round(time.time() - t0, 2)
    return s


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stdout,
    )
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--quick", action="store_true",
                    help="run on first 90 days only — smoke test")
    args = ap.parse_args()

    spec = load_battery_spec()
    splits = load_splits()
    location = DEFAULT_HUB

    full_start = splits["train"]["start"]
    full_end = pd.Timestamp(splits["test"]["end"]) + pd.Timedelta(days=1)
    if args.quick:
        full_end = pd.Timestamp(full_start) + pd.Timedelta(days=90)

    print(f"=== CAISO {location} | {full_start} → {full_end.date()} ===")
    print(f"battery: {spec.power_mw} MW / {spec.capacity_mwh} MWh / "
          f"η_rt={spec.roundtrip_eff} / SOC [{spec.soc_min_frac}, {spec.soc_max_frac}] / "
          f"deg ${spec.degradation_cost_per_mwh}/MWh")
    print()

    print("[1/2] loading RTD LMPs from cache...")
    t0 = time.time()
    prices = get_lmp_series(MARKET_RTD, location, str(full_start), str(full_end.date()))
    print(f"      {len(prices):,} rows in {time.time()-t0:.1f}s")
    print(f"      {prices.index.min()} → {prices.index.max()}")
    print(f"      gaps (missing 5-min slots): "
          f"{(pd.date_range(prices.index.min(), prices.index.max(), freq='5min', tz='UTC').size - len(prices)):,}")
    print(f"      negative LMPs: {(prices < 0).sum():,} ({100.0*(prices<0).mean():.2f}%)")
    print(f"      LMPs > $500: {(prices > 500).sum():,} ({100.0*(prices>500).mean():.2f}%)")

    print()
    print("[2/2] computing strategies...")
    runs: list[dict] = []

    # Do nothing
    sched_idle = pd.Series(0.0, index=prices.index, name="grid_power_mw")
    runs.append(run_strategy("do_nothing", sched_idle, prices, spec))
    print(f"  do_nothing            ${runs[-1]['total_revenue']:>14,.0f}")

    # Fixed time of day
    try:
        sched_fixed = fixed_time_of_day_schedule(prices, spec)
        runs.append(run_strategy("fixed_time_of_day", sched_fixed, prices, spec))
        print(f"  fixed_time_of_day     ${runs[-1]['total_revenue']:>14,.0f}")
    except Exception as e:  # noqa: BLE001
        print(f"  fixed_time_of_day     FAILED: {e}")

    # Persistence (yesterday's prices)
    persist = persistence_forecast_same_interval_yesterday(prices, intervals_per_day=INTERVALS_PER_DAY).dropna()
    sched_persist = daily_oracle_schedule(persist, spec, interval_hours=INTERVAL_HOURS, tz=TZ)
    sched_persist = sched_persist.reindex(prices.index, fill_value=0.0)
    runs.append(run_strategy("persistence", sched_persist, prices, spec))
    print(f"  persistence           ${runs[-1]['total_revenue']:>14,.0f}")

    # Seasonal naive (4-week same-DOW median)
    seasonal = seasonal_naive_forecast(prices, lookback_weeks=4, intervals_per_day=INTERVALS_PER_DAY).dropna()
    sched_seasonal = daily_oracle_schedule(seasonal, spec, interval_hours=INTERVAL_HOURS, tz=TZ)
    sched_seasonal = sched_seasonal.reindex(prices.index, fill_value=0.0)
    runs.append(run_strategy("seasonal_naive_4w", sched_seasonal, prices, spec))
    print(f"  seasonal_naive_4w     ${runs[-1]['total_revenue']:>14,.0f}")

    # Natural-spread floor (oracle realized-price min/max sort, ungated)
    print("  natural_spread_floor (computing schedule)...")
    t0 = time.time()
    sched_floor = daily_oracle_schedule(prices, spec, interval_hours=INTERVAL_HOURS, tz=TZ)
    runs.append(run_strategy("natural_spread_floor", sched_floor, prices, spec))
    print(f"  natural_spread_floor  ${runs[-1]['total_revenue']:>14,.0f}  ({time.time()-t0:.1f}s)")

    # Natural-spread floor (gated by realized profitability)
    sched_floor_gated = daily_spread_gated_schedule(
        prices, prices, spec, interval_hours=INTERVAL_HOURS, tz=TZ
    )
    runs.append(run_strategy("natural_spread_gated", sched_floor_gated, prices, spec))
    print(f"  natural_spread_gated  ${runs[-1]['total_revenue']:>14,.0f}")

    # LP perfect-foresight ceiling
    print("  lp_ceiling (solving 1 LP per day; expect ~3-15 min for full window)...")
    t0 = time.time()
    sched_lp = perfect_foresight_schedule(
        prices, spec, interval_hours=INTERVAL_HOURS, cycles_per_day_cap=1.0, tz=TZ,
    )
    runs.append(run_strategy("lp_ceiling", sched_lp, prices, spec))
    print(f"  lp_ceiling            ${runs[-1]['total_revenue']:>14,.0f}  ({time.time()-t0:.1f}s)")

    # Build summary table.
    df = pd.DataFrame(runs).set_index("strategy")
    ceiling = float(df.loc["lp_ceiling", "total_revenue"])
    persistence = float(df.loc["persistence", "total_revenue"])

    n_days = int(df["n_days"].max())
    df["pct_of_ceiling"] = 100.0 * df["total_revenue"] / ceiling
    df["dollar_per_kW_yr"] = df["total_revenue"] / (spec.power_mw * 1000.0) / (n_days / 365.25)
    df["delta_vs_persistence"] = df["total_revenue"] - persistence

    cols = ["total_revenue", "dollar_per_kW_yr", "pct_of_ceiling", "delta_vs_persistence",
            "n_days", "dispatch_seconds"]
    df = df[cols].sort_values("total_revenue")
    print()
    print("=== summary ===")
    with pd.option_context("display.float_format", "{:>15,.2f}".format):
        print(df.to_string())

    out_path = ROOT / "results" / "floor_and_ceiling.csv"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out_path)
    print()
    print(f"saved: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
