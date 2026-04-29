"""Test-set reveal — single-shot evaluation of the locked spec.

Per [METHODOLOGY.md](../METHODOLOGY.md) §1, the test window is touched
once after the spec is frozen on val. Spec is recorded in
[DECISIONS.md](../DECISIONS.md) ("Lock spec at price-only feature set"
entry, 2026-04-29). The numbers from this run go into
[RESULTS.md](../RESULTS.md) — *whatever they are*.

Mirrors `scripts/run_ml_baseline.py` but evaluates on test, with the
same walk-forward harness re-fit at every 30-day boundary inside the
test window.

Output:
    - prints per-seed + ensemble + benchmark metrics on test
    - writes results/test_reveal.csv (committable, per .gitignore allowlist)
    - writes a regime breakdown by scarcity / negative-price / normal days
"""

from __future__ import annotations

import logging
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import yaml  # noqa: E402

from src.baselines import daily_oracle_schedule  # noqa: E402
from src.battery import BatterySpec  # noqa: E402
from src.data.caiso import DEFAULT_HUB, MARKET_RTD, get_lmp_series  # noqa: E402
from src.dispatch import run_dispatch  # noqa: E402
from src.evaluation import walk_forward_predict  # noqa: E402
from src.features import build_features  # noqa: E402
from src.forecasters import (  # noqa: E402
    persistence_forecast_same_interval_yesterday,
    seasonal_naive_forecast,
)
from src.metrics import classify_days, regime_breakdown  # noqa: E402
from src.ml.lgbm import make_quantile_fit_fn  # noqa: E402
from src.optimization import perfect_foresight_schedule  # noqa: E402

INTERVAL_HOURS = 5 / 60.0
INTERVALS_PER_DAY = 288
TZ = "US/Pacific"
SEEDS = (7, 13, 23, 42, 101)


def load_battery_spec() -> BatterySpec:
    with (ROOT / "configs/battery.yaml").open() as f:
        return BatterySpec(**yaml.safe_load(f))


def load_splits() -> dict:
    with (ROOT / "configs/splits.yaml").open() as f:
        return yaml.safe_load(f)


def revenue_pct(schedule: pd.Series, prices: pd.Series, spec: BatterySpec, ceiling: float):
    res = run_dispatch(schedule, prices, spec, interval_hours=INTERVAL_HOURS)
    rev = float(res["net_revenue"].sum())
    return rev, 100.0 * rev / ceiling if ceiling > 0 else float("nan"), res


def mae(y_true: pd.Series, y_pred: pd.Series) -> float:
    common = y_pred.dropna().index.intersection(y_true.dropna().index)
    return float((y_true.loc[common] - y_pred.loc[common]).abs().mean())


def main() -> int:
    logging.basicConfig(level=logging.WARNING, stream=sys.stdout,
                        format="%(asctime)s %(levelname)s %(message)s")
    spec = load_battery_spec()
    splits = load_splits()

    train_start = pd.Timestamp(splits["train"]["start"], tz=TZ)
    test_start = pd.Timestamp(splits["test"]["start"], tz=TZ)
    test_end = pd.Timestamp(splits["test"]["end"], tz=TZ) + pd.Timedelta(days=1)
    test_end_inclusive = test_end - pd.Timedelta(seconds=1)

    print(f"=== TEST REVEAL — CAISO TH_SP15 | {test_start.date()} → {test_end.date()} ===")
    print(f"Battery: {spec.power_mw} MW / {spec.capacity_mwh} MWh / "
          f"η_rt={spec.roundtrip_eff} / SOC [{spec.soc_min_frac}, {spec.soc_max_frac}] / "
          f"deg ${spec.degradation_cost_per_mwh}/MWh, 1 cycle/day cap")
    print()

    # Load full series so the walk-forward sees all available training history.
    print("[1/4] loading RTD LMPs from cache...")
    t0 = time.time()
    prices = get_lmp_series(MARKET_RTD, DEFAULT_HUB,
                            str(train_start.date()), str(test_end.date()))
    print(f"  {len(prices):,} rows in {time.time()-t0:.1f}s")

    test_mask = (prices.index >= test_start.tz_convert("UTC")) & (prices.index < test_end.tz_convert("UTC"))
    test_prices = prices.loc[test_mask]
    print(f"  test window: {test_prices.index.min()} → {test_prices.index.max()} "
          f"({len(test_prices):,} rows)")

    print()
    print("[2/4] building features...")
    t0 = time.time()
    features = build_features(prices, tz=TZ)
    print(f"  {features.shape} in {time.time()-t0:.1f}s")

    # ---- Reference benchmarks on test ----
    print()
    print("[3/4] computing benchmarks (LP ceiling, floor, persistence, seasonal-naive)...")
    t0 = time.time()
    sched_lp = perfect_foresight_schedule(
        test_prices, spec, interval_hours=INTERVAL_HOURS,
        cycles_per_day_cap=1.0, tz=TZ,
    )
    res_lp = run_dispatch(sched_lp, test_prices, spec, interval_hours=INTERVAL_HOURS)
    rev_ceiling = float(res_lp["net_revenue"].sum())
    print(f"  lp_ceiling:           ${rev_ceiling:>12,.0f}  (100.00%)  ({time.time()-t0:.1f}s)")

    sched_floor = daily_oracle_schedule(test_prices, spec, interval_hours=INTERVAL_HOURS, tz=TZ)
    rev_floor, pct_floor, _ = revenue_pct(sched_floor, test_prices, spec, rev_ceiling)
    print(f"  natural_spread_floor: ${rev_floor:>12,.0f}  ({pct_floor:6.2f}%)")

    persist_full = persistence_forecast_same_interval_yesterday(
        prices, intervals_per_day=INTERVALS_PER_DAY,
    )
    persist_test = persist_full.loc[test_prices.index]
    sched_persist = daily_oracle_schedule(
        persist_test.dropna(), spec, interval_hours=INTERVAL_HOURS, tz=TZ,
    ).reindex(test_prices.index, fill_value=0.0)
    rev_persist, pct_persist, _ = revenue_pct(sched_persist, test_prices, spec, rev_ceiling)
    persist_mae = mae(test_prices, persist_test)
    print(f"  persistence:          ${rev_persist:>12,.0f}  ({pct_persist:6.2f}%)  MAE ${persist_mae:6.2f}")

    season_full = seasonal_naive_forecast(prices, lookback_weeks=4,
                                          intervals_per_day=INTERVALS_PER_DAY)
    season_test = season_full.loc[test_prices.index]
    sched_season = daily_oracle_schedule(
        season_test.dropna(), spec, interval_hours=INTERVAL_HOURS, tz=TZ,
    ).reindex(test_prices.index, fill_value=0.0)
    rev_season, pct_season, _ = revenue_pct(sched_season, test_prices, spec, rev_ceiling)
    season_mae = mae(test_prices, season_test)
    print(f"  seasonal_naive_4w:    ${rev_season:>12,.0f}  ({pct_season:6.2f}%)  MAE ${season_mae:6.2f}")

    # ---- Locked-spec ML walk-forward on test ----
    print()
    print("[4/4] q50 LightGBM walk-forward on test, 5 seeds (locked spec)...")
    seed_rows: list[dict] = []
    seed_preds: dict[int, pd.Series] = {}
    seed_results: dict[int, pd.DataFrame] = {}

    for seed in SEEDS:
        t0 = time.time()
        fit_fn = make_quantile_fit_fn(alpha=0.5, num_iterations=300, seed=seed)
        preds_full = walk_forward_predict(
            features=features,
            target_col="target",
            fit_fn=fit_fn,
            test_start=test_start.tz_convert("UTC"),
            test_end=test_end_inclusive.tz_convert("UTC"),
            retrain_every_days=splits["walk_forward"]["retrain_every_days"],
            min_train_rows=1000,
            allow_nan_features=True,
            train_start=train_start.tz_convert("UTC"),
        )
        preds_test = preds_full.loc[test_prices.index]
        seed_preds[seed] = preds_test

        sched_seed = daily_oracle_schedule(
            preds_test.dropna(), spec, interval_hours=INTERVAL_HOURS, tz=TZ,
        ).reindex(test_prices.index, fill_value=0.0)
        rev_seed, pct_seed, res_seed = revenue_pct(sched_seed, test_prices, spec, rev_ceiling)
        seed_mae = mae(test_prices, preds_test)
        seed_results[seed] = res_seed
        elapsed = time.time() - t0
        print(f"  seed {seed:>3}:  rev ${rev_seed:>11,.0f}  ({pct_seed:6.2f}%)  "
              f"MAE ${seed_mae:6.2f}  ({elapsed:5.1f}s)")
        seed_rows.append({
            "strategy": f"q50_seed{seed}",
            "revenue": rev_seed,
            "pct_of_ceiling": pct_seed,
            "delta_vs_persistence": rev_seed - rev_persist,
            "mae": seed_mae,
        })

    # Ensemble.
    ens_pred = pd.concat(seed_preds.values(), axis=1).mean(axis=1)
    sched_ens = daily_oracle_schedule(
        ens_pred.dropna(), spec, interval_hours=INTERVAL_HOURS, tz=TZ,
    ).reindex(test_prices.index, fill_value=0.0)
    rev_ens, pct_ens, res_ens = revenue_pct(sched_ens, test_prices, spec, rev_ceiling)
    ens_mae = mae(test_prices, ens_pred)
    print(f"  ensemble:    rev ${rev_ens:>11,.0f}  ({pct_ens:6.2f}%)  MAE ${ens_mae:6.2f}")

    # Seed stats.
    seed_pct = np.array([r["pct_of_ceiling"] for r in seed_rows])
    print()
    print("=== seed noise on test ===")
    print(f"  pct_of_ceiling  mean: {seed_pct.mean():.2f}  std: {seed_pct.std(ddof=1):.2f}  "
          f"range: {seed_pct.min():.2f} – {seed_pct.max():.2f}")
    print(f"  ensemble lift over seed mean: {pct_ens - seed_pct.mean():+.2f} pp")

    # Summary table — committable.
    n_days = len(test_prices.groupby(test_prices.index.tz_convert(TZ).date))
    rows = [
        {"strategy": "do_nothing", "revenue": 0.0, "pct_of_ceiling": 0.0,
         "delta_vs_persistence": -rev_persist, "mae": float("nan")},
        {"strategy": "persistence", "revenue": rev_persist, "pct_of_ceiling": pct_persist,
         "delta_vs_persistence": 0.0, "mae": persist_mae},
        {"strategy": "seasonal_naive_4w", "revenue": rev_season, "pct_of_ceiling": pct_season,
         "delta_vs_persistence": rev_season - rev_persist, "mae": season_mae},
        *seed_rows,
        {"strategy": "q50_ensemble", "revenue": rev_ens, "pct_of_ceiling": pct_ens,
         "delta_vs_persistence": rev_ens - rev_persist, "mae": ens_mae},
        {"strategy": "natural_spread_floor", "revenue": rev_floor, "pct_of_ceiling": pct_floor,
         "delta_vs_persistence": rev_floor - rev_persist, "mae": float("nan")},
        {"strategy": "lp_ceiling", "revenue": rev_ceiling, "pct_of_ceiling": 100.0,
         "delta_vs_persistence": rev_ceiling - rev_persist, "mae": float("nan")},
    ]
    df = pd.DataFrame(rows).set_index("strategy")
    df["dollar_per_kW_yr"] = df["revenue"] / (spec.power_mw * 1000.0) / (n_days / 365.25)

    print()
    print("=== test summary ===")
    with pd.option_context("display.float_format", "{:>14,.2f}".format):
        print(df.to_string())

    out = ROOT / "results" / "test_reveal.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out)
    print(f"\nsaved: {out}")

    # Regime breakdown for the ML ensemble + floor.
    print()
    print("=== regime breakdown — ML ensemble vs floor ===")
    flags = classify_days(test_prices, tz=TZ)
    print(f"  scarcity days (max LMP > $500):    {int(flags['has_scarcity'].sum()):>3d}")
    print(f"  negative-price days (min LMP < 0): {int(flags['has_negative'].sum()):>3d}")
    print(f"  total test days:                   {len(flags):>3d}")
    print()
    rb_ml = regime_breakdown(res_ens, test_prices, tz=TZ)
    rb_floor = regime_breakdown(
        run_dispatch(sched_floor, test_prices, spec, interval_hours=INTERVAL_HOURS),
        test_prices, tz=TZ,
    )
    print("ML ensemble:")
    print(rb_ml.to_string())
    print()
    print("Natural-spread floor:")
    print(rb_floor.to_string())

    rb_path = ROOT / "results" / "test_regime_breakdown.csv"
    rb_combined = pd.concat({"ml_ensemble": rb_ml, "floor": rb_floor}, names=["strategy", "regime"])
    rb_combined.to_csv(rb_path)
    print(f"\nsaved: {rb_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
