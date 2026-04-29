"""Feature engineering for price forecasting.

Minimal, auditable feature set:
    - Lag features (past prices at fixed offsets, 5-min cadence).
    - Rolling statistics with `closed='left'` so they can't peek at `t`.
    - Calendar features (hour, day-of-week, month, interval-of-day).

Every feature at time *t* is computed only from data strictly before *t*
(respecting the feature-availability rule, METHODOLOGY §3). Publication
delays beyond "strictly before t" are not modeled here — they will matter
once we add real-time features like load forecasts.

CAISO RTD is 5-min, so INTERVALS_PER_DAY = 288 (vs the ERCOT reference
project's 96 at 15-min).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

INTERVALS_PER_DAY = 288  # 5-min CAISO RTD
LAG_INTERVALS = {
    "lag_5min": 1,
    "lag_15min": 3,
    "lag_1h": 12,
    "lag_4h": 48,
    "lag_1d": INTERVALS_PER_DAY,
    "lag_2d": 2 * INTERVALS_PER_DAY,
    "lag_1w": 7 * INTERVALS_PER_DAY,
    "lag_2w": 14 * INTERVALS_PER_DAY,
}


def _rolling_left(x: pd.Series, window: int, fn: str) -> pd.Series:
    """Rolling aggregate that does NOT include the current value — uses only
    prior observations. `closed='left'` means the window is [t-window, t).
    """
    r = x.rolling(window=window, min_periods=1, closed="left")
    return getattr(r, fn)()


def build_features(
    prices: pd.Series,
    tz: str | None = None,
    load: pd.Series | None = None,
    eia: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Build a feature DataFrame with lag + rolling + calendar columns.

    Args:
        prices: tz-aware UTC-indexed price series ($/MWh, 5-min).
        tz: local tz for calendar features (e.g. "US/Pacific" for CAISO).
        load: optional tz-aware UTC-indexed hourly load series (MW). If
            provided, adds load-derived features (lag 1h/1d/1w, rolling
            stats, relative-to-baseline). Load is forward-filled from
            hourly to 5-min and treated as an *actual* that must be
            used only with a lag (no same-time features).
        eia: optional tz-aware EIA-930 DataFrame with columns including
            `demand_forecast_mw`, `demand_actual_mw`, `wind_mw`, `solar_mw`.
            Forecast can be used at-time (already known D-1); actuals
            are lagged.

    Returns:
        DataFrame indexed by the same UTC index with `target` plus feature
        columns.
    """
    if prices.index.tz is None:
        raise ValueError("prices must be tz-aware")
    df = pd.DataFrame(index=prices.index)
    df["target"] = prices.values

    for name, k in LAG_INTERVALS.items():
        df[name] = prices.shift(k)

    df["roll_mean_1d_left"] = _rolling_left(prices, INTERVALS_PER_DAY, "mean")
    df["roll_std_1d_left"] = _rolling_left(prices, INTERVALS_PER_DAY, "std")
    df["roll_mean_1w_left"] = _rolling_left(prices, 7 * INTERVALS_PER_DAY, "mean")

    local_idx = prices.index.tz_convert(tz) if tz else prices.index
    df["hour"] = local_idx.hour.astype("int16")
    df["interval_of_day"] = (
        local_idx.hour * (60 // 5) + local_idx.minute // 5
    ).astype("int16")
    df["dow"] = local_idx.dayofweek.astype("int16")
    df["month"] = local_idx.month.astype("int16")
    df["is_weekend"] = (local_idx.dayofweek >= 5).astype("int8")

    if load is not None:
        df = _add_load_features(df, prices.index, load)

    if eia is not None:
        df = _add_eia_features(df, prices.index, eia)

    return df


def _add_load_features(
    df: pd.DataFrame, target_index: pd.DatetimeIndex, load: pd.Series,
) -> pd.DataFrame:
    """Add load-derived features. Load is hourly; reindex to the 5-min
    target grid via forward-fill (each hour applies to its 12 intervals)."""
    if load.index.tz is None:
        raise ValueError("load must be tz-aware")

    # Forward-fill to target (5-min) grid. Limit to 11 intervals so a gap > 1h
    # stays NaN.
    load_5 = load.reindex(target_index, method="ffill", limit=11)

    # Lag 1h (=12 intervals), 1d, 1w.
    df["load_lag_1h"] = load_5.shift(12)
    df["load_lag_1d"] = load_5.shift(INTERVALS_PER_DAY)
    df["load_lag_1w"] = load_5.shift(7 * INTERVALS_PER_DAY)

    # Rolling mean (24h, closed='left'): trailing-day demand baseline.
    df["load_roll_mean_1d_left"] = _rolling_left(load_5, INTERVALS_PER_DAY, "mean")

    # Relative: load_lag_1h vs trailing-7d mean (excluding current value).
    trailing_7d = _rolling_left(load_5, 7 * INTERVALS_PER_DAY, "mean")
    df["load_rel_to_7d_mean"] = df["load_lag_1h"] / trailing_7d
    return df


def _add_eia_features(
    df: pd.DataFrame, target_index: pd.DatetimeIndex, eia: pd.DataFrame,
) -> pd.DataFrame:
    """Add EIA-930 derived features. The day-ahead forecast is published the
    day before, so using the forecast for hour t is legitimate at time t.
    Actuals are lagged.
    """
    if eia.index.tz is None:
        raise ValueError("eia must be tz-aware")
    # Forward-fill hourly to the 5-min target grid, limit to 11 intervals (1h).
    eia_5 = eia.reindex(target_index, method="ffill", limit=11)

    if "demand_forecast_mw" in eia_5.columns:
        df["eia_demand_forecast_mw"] = eia_5["demand_forecast_mw"]
    if "demand_actual_mw" in eia_5.columns:
        df["eia_demand_actual_lag_1d"] = eia_5["demand_actual_mw"].shift(INTERVALS_PER_DAY)
    if "demand_forecast_mw" in eia_5.columns and "demand_actual_mw" in eia_5.columns:
        prev_err = (
            eia_5["demand_forecast_mw"].shift(INTERVALS_PER_DAY)
            - eia_5["demand_actual_mw"].shift(INTERVALS_PER_DAY)
        )
        df["eia_forecast_error_lag_1d"] = prev_err
    if "wind_mw" in eia_5.columns:
        df["eia_wind_lag_1d"] = eia_5["wind_mw"].shift(INTERVALS_PER_DAY)
        df["eia_wind_lag_1w"] = eia_5["wind_mw"].shift(7 * INTERVALS_PER_DAY)
    if "solar_mw" in eia_5.columns:
        df["eia_solar_lag_1d"] = eia_5["solar_mw"].shift(INTERVALS_PER_DAY)
        df["eia_solar_lag_1w"] = eia_5["solar_mw"].shift(7 * INTERVALS_PER_DAY)
    return df


def feature_columns(df: pd.DataFrame) -> list[str]:
    """All columns except the target."""
    return [c for c in df.columns if c != "target"]
