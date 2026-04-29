"""LightGBM q50 walk-forward baseline on the validation window.

Multi-seed (5 seeds: 7, 13, 23, 42, 101). Each seed produces a full
walk-forward forecast across val with 30-day retrain cadence; the final
"ensemble" forecast is the mean of the 5 seed forecasts (variance
reduction). All five seeds also reported individually so we can quote
the seed-noise standard deviation, which is the bar every later
"feature X helps by Δ" claim has to clear.

Features in this baseline are price-only:
    - 8 lag intervals (5min, 15min, 1h, 4h, 1d, 2d, 1w, 2w)
    - 3 closed='left' rolling stats (1d mean, 1d std, 1w mean)
    - 5 calendar features (hour, interval_of_day, dow, month, is_weekend)

Adding load / EIA / weather features comes later, and only after this
baseline + seed noise are measured.

Output:
    - prints per-seed + ensemble + baseline metrics on val
    - writes results/ml_baseline_val.csv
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
from src.features import build_features, feature_columns  # noqa: E402
from src.forecasters import persistence_forecast_same_interval_yesterday  # noqa: E402
from src.metrics import summarize  # noqa: E402
from src.ml.lgbm import make_quantile_fit_fn  # noqa: E402
from src.optimization import perfect_foresight_schedule  # noqa: E402

INTERVAL_HOURS = 5 / 60.0
INTERVALS_PER_DAY = 288
TZ = "US/Pacific"
SEEDS = (7, 13, 23, 42, 101)


def load_battery_spec() -> BatterySpec:
    with (ROOT / "configs/battery.yaml").open() as f:
        cfg = yaml.safe_load(f)
    return BatterySpec(**cfg)


def load_splits() -> dict:
    with (ROOT / "configs/splits.yaml").open() as f:
        return yaml.safe_load(f)


def revenue_pct_of_ceiling(
    schedule: pd.Series, prices: pd.Series, spec: BatterySpec, ceiling: float,
) -> tuple[float, float]:
    """Run dispatch on `schedule` against `prices`. Return (revenue, % ceiling)."""
    result = run_dispatch(schedule, prices, spec, interval_hours=INTERVAL_HOURS)
    rev = float(result["net_revenue"].sum())
    return rev, 100.0 * rev / ceiling if ceiling > 0 else float("nan")


def mae(y_true: pd.Series, y_pred: pd.Series) -> float:
    common = y_pred.dropna().index.intersection(y_true.dropna().index)
    return float((y_true.loc[common] - y_pred.loc[common]).abs().mean())


def main() -> int:
    logging.basicConfig(
        level=logging.WARNING,
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stdout,
    )
    spec = load_battery_spec()
    splits = load_splits()

    train_start = pd.Timestamp(splits["train"]["start"], tz=TZ)
    val_start = pd.Timestamp(splits["val"]["start"], tz=TZ)
    val_end = pd.Timestamp(splits["val"]["end"], tz=TZ) + pd.Timedelta(days=1)
    val_end_inclusive = val_end - pd.Timedelta(seconds=1)
    full_end = pd.Timestamp(splits["test"]["end"], tz=TZ) + pd.Timedelta(days=1)

    # Load the full RTD series (train + val + test) from cache. We feed all of
    # it to build_features so warm-up lags / rolling stats are populated, but
    # walk_forward_predict will still only train on data strictly before each
    # boundary (so test prices don't leak into val predictions).
    print(f"=== loading RTD LMPs {train_start.date()} → {full_end.date()} ===")
    t0 = time.time()
    prices = get_lmp_series(MARKET_RTD, DEFAULT_HUB, str(train_start.date()), str(full_end.date()))
    print(f"  {len(prices):,} rows in {time.time()-t0:.1f}s | "
          f"{prices.index.min()} → {prices.index.max()}")

    # Restrict to val window for evaluation.
    val_mask = (prices.index >= val_start.tz_convert("UTC")) & (prices.index < val_end.tz_convert("UTC"))
    val_prices = prices.loc[val_mask]
    print(f"  val window: {val_prices.index.min()} → {val_prices.index.max()} ({len(val_prices):,} rows)")

    print()
    print("=== building features ===")
    t0 = time.time()
    features = build_features(prices, tz=TZ)
    print(f"  {features.shape} in {time.time()-t0:.1f}s | "
          f"{len(feature_columns(features))} feature cols")

    # ----- Reference benchmarks on the val window only -----
    print()
    print("=== val-window benchmarks (LP ceiling, floor, persistence) ===")
    t0 = time.time()
    sched_lp = perfect_foresight_schedule(
        val_prices, spec, interval_hours=INTERVAL_HOURS,
        cycles_per_day_cap=1.0, tz=TZ,
    )
    res_lp = run_dispatch(sched_lp, val_prices, spec, interval_hours=INTERVAL_HOURS)
    rev_ceiling = float(res_lp["net_revenue"].sum())
    print(f"  lp_ceiling:           ${rev_ceiling:>12,.0f}  ({time.time()-t0:.1f}s)")

    sched_floor = daily_oracle_schedule(val_prices, spec, interval_hours=INTERVAL_HOURS, tz=TZ)
    rev_floor, pct_floor = revenue_pct_of_ceiling(sched_floor, val_prices, spec, rev_ceiling)
    print(f"  natural_spread_floor: ${rev_floor:>12,.0f}  ({pct_floor:6.2f}% of ceiling)")

    persist_full = persistence_forecast_same_interval_yesterday(
        prices, intervals_per_day=INTERVALS_PER_DAY,
    )
    persist_val = persist_full.loc[val_prices.index]
    sched_persist = daily_oracle_schedule(
        persist_val.dropna(), spec, interval_hours=INTERVAL_HOURS, tz=TZ,
    ).reindex(val_prices.index, fill_value=0.0)
    rev_persist, pct_persist = revenue_pct_of_ceiling(sched_persist, val_prices, spec, rev_ceiling)
    persist_mae = mae(val_prices, persist_val)
    print(f"  persistence:          ${rev_persist:>12,.0f}  ({pct_persist:6.2f}% of ceiling)  MAE ${persist_mae:6.2f}")

    # ----- Multi-seed q50 LightGBM walk-forward -----
    print()
    print("=== q50 LightGBM walk-forward, 5 seeds ===")
    seed_results: list[dict] = []
    seed_predictions: dict[int, pd.Series] = {}

    for seed in SEEDS:
        t0 = time.time()
        fit_fn = make_quantile_fit_fn(alpha=0.5, num_iterations=300, seed=seed)
        preds_full = walk_forward_predict(
            features=features,
            target_col="target",
            fit_fn=fit_fn,
            test_start=val_start.tz_convert("UTC"),
            test_end=val_end_inclusive.tz_convert("UTC"),
            retrain_every_days=splits["walk_forward"]["retrain_every_days"],
            min_train_rows=1000,
            allow_nan_features=True,  # LGBM handles NaN; keep early-window features
            train_start=train_start.tz_convert("UTC"),
        )
        preds_val = preds_full.loc[val_prices.index]
        seed_predictions[seed] = preds_val

        sched_seed = daily_oracle_schedule(
            preds_val.dropna(), spec, interval_hours=INTERVAL_HOURS, tz=TZ,
        ).reindex(val_prices.index, fill_value=0.0)
        rev_seed, pct_seed = revenue_pct_of_ceiling(sched_seed, val_prices, spec, rev_ceiling)
        seed_mae = mae(val_prices, preds_val)
        elapsed = time.time() - t0
        print(f"  seed {seed:>3}:  rev ${rev_seed:>11,.0f}  ({pct_seed:6.2f}% ceiling)  "
              f"MAE ${seed_mae:6.2f}  ({elapsed:5.1f}s)")
        seed_results.append({
            "strategy": f"q50_seed{seed}",
            "revenue": rev_seed,
            "pct_of_ceiling": pct_seed,
            "mae": seed_mae,
            "fit_seconds": elapsed,
        })

    # Ensemble: mean of seed predictions.
    ens_pred = pd.concat(seed_predictions.values(), axis=1).mean(axis=1)
    sched_ens = daily_oracle_schedule(
        ens_pred.dropna(), spec, interval_hours=INTERVAL_HOURS, tz=TZ,
    ).reindex(val_prices.index, fill_value=0.0)
    rev_ens, pct_ens = revenue_pct_of_ceiling(sched_ens, val_prices, spec, rev_ceiling)
    ens_mae = mae(val_prices, ens_pred)
    print(f"  ensemble:    rev ${rev_ens:>11,.0f}  ({pct_ens:6.2f}% ceiling)  MAE ${ens_mae:6.2f}")

    # ----- Summary table -----
    rows = [
        {"strategy": "lp_ceiling", "revenue": rev_ceiling, "pct_of_ceiling": 100.0, "mae": float("nan")},
        {"strategy": "natural_spread_floor", "revenue": rev_floor, "pct_of_ceiling": pct_floor, "mae": float("nan")},
        {"strategy": "persistence", "revenue": rev_persist, "pct_of_ceiling": pct_persist, "mae": persist_mae},
        *[{**r, "mae": r["mae"]} for r in seed_results],
        {"strategy": "q50_ensemble", "revenue": rev_ens, "pct_of_ceiling": pct_ens, "mae": ens_mae},
    ]
    df = pd.DataFrame(rows).set_index("strategy")

    seed_pct = np.array([r["pct_of_ceiling"] for r in seed_results])
    print()
    print("=== seed noise (q50, 5 seeds) ===")
    print(f"  pct_of_ceiling  mean: {seed_pct.mean():.2f}  std: {seed_pct.std(ddof=1):.2f}  "
          f"range: {seed_pct.min():.2f} – {seed_pct.max():.2f}")
    print(f"  ensemble lift over seed mean: {pct_ens - seed_pct.mean():+.2f} pp")

    print()
    print("=== summary ===")
    with pd.option_context("display.float_format", "{:>14,.2f}".format):
        print(df.to_string())

    out = ROOT / "results" / "ml_baseline_val.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out)
    print()
    print(f"saved: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
