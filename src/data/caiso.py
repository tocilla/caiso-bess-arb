"""CAISO LMP fetcher (RTD 5-min + DAM hourly) via gridstatus / OASIS.

OASIS has hard per-request limits (30-day windows for most LMP queries) and
is materially slower + flakier than ERCOT's API. This fetcher:

    - chunks every pull into 30-day windows
    - caches each chunk as parquet under data/raw/caiso/
    - retries with exponential backoff on transient errors
    - on read, concatenates cached chunks and returns a tz-aware UTC Series

Markets supported (passed to gridstatus.CAISO.get_lmp):
    "REAL_TIME_5_MIN"     — RTD, 5-minute (primary dispatch target)
    "DAY_AHEAD_HOURLY"    — DAM, hourly (context features)

Locations: trading hubs are "TH_SP15", "TH_NP15", "TH_ZP26".

Schema of cached parquet:
    columns:  timestamp_utc (tz-aware UTC), location (str), lmp (float64)
    one row per (interval_start, location), sorted by (location, timestamp_utc)
"""

from __future__ import annotations

import logging
import socket
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from src.paths import DATA_RAW

# Socket-level read timeout. gridstatus / requests / httpx don't set a default
# timeout, so a stuck OASIS TCP connection hangs the process forever (we
# learned this the hard way — first backfill attempt sat idle on chunk 8 for
# ~10 hours overnight). 120s is comfortably above the ~50s normal RTD chunk
# response time. Set at import time so any HTTP client honors it.
socket.setdefaulttimeout(120)

logger = logging.getLogger(__name__)

CACHE_DIR = DATA_RAW / "caiso"
CAISO_DATA_START = "2018-01-01"  # phase-1 floor; OASIS exposes earlier but we don't need it

TRADING_HUBS = ["TH_NP15_GEN-APND", "TH_SP15_GEN-APND", "TH_ZP26_GEN-APND"]
DEFAULT_HUB = "TH_SP15_GEN-APND"

# Friendly names → canonical Aggregate-PNode IDs (what OASIS expects).
HUB_ALIASES = {
    "TH_NP15": "TH_NP15_GEN-APND",
    "TH_SP15": "TH_SP15_GEN-APND",
    "TH_ZP26": "TH_ZP26_GEN-APND",
    "NP15": "TH_NP15_GEN-APND",
    "SP15": "TH_SP15_GEN-APND",
    "ZP26": "TH_ZP26_GEN-APND",
}


def resolve_hub(name: str) -> str:
    """Map friendly hub names (TH_SP15, SP15) to the canonical OASIS pnode."""
    return HUB_ALIASES.get(name, name)

MARKET_RTD = "REAL_TIME_5_MIN"
MARKET_DAM = "DAY_AHEAD_HOURLY"
SUPPORTED_MARKETS = (MARKET_RTD, MARKET_DAM)

CHUNK_DAYS = 30
RETRY_ATTEMPTS = 5
RETRY_BACKOFF_SECONDS = (5, 15, 45, 120, 300)


def _market_dir(market: str) -> str:
    return {MARKET_RTD: "rtd", MARKET_DAM: "dam"}[market]


def _chunk_path(market: str, location: str, chunk_start: datetime) -> Path:
    sub = CACHE_DIR / _market_dir(market) / location
    sub.mkdir(parents=True, exist_ok=True)
    return sub / f"{chunk_start:%Y%m%d}.parquet"


def _iter_chunks(start: datetime, end: datetime, days: int = CHUNK_DAYS):
    """Yield (chunk_start, chunk_end_exclusive) tuples covering [start, end)."""
    cur = start
    while cur < end:
        nxt = min(cur + timedelta(days=days), end)
        yield cur, nxt
        cur = nxt


def _fetch_chunk_with_retry(
    iso, market: str, location: str, start: datetime, end: datetime
) -> pd.DataFrame:
    """Pull one chunk via gridstatus.CAISO.get_lmp, retrying on transient errors."""
    last_err: Exception | None = None
    for attempt, backoff in enumerate(RETRY_BACKOFF_SECONDS[:RETRY_ATTEMPTS], start=1):
        try:
            return iso.get_lmp(
                start=start,
                end=end,
                market=market,
                locations=[location],
                verbose=False,
            )
        except Exception as e:  # noqa: BLE001 — gridstatus surfaces requests/HTTP errors as generic
            last_err = e
            logger.warning(
                "CAISO fetch attempt %d/%d failed for %s %s [%s, %s): %s",
                attempt, RETRY_ATTEMPTS, market, location, start.date(), end.date(), e,
            )
            if attempt < RETRY_ATTEMPTS:
                time.sleep(backoff)
    raise RuntimeError(
        f"CAISO fetch exhausted retries for {market} {location} [{start.date()}, {end.date()})"
    ) from last_err


def _normalize(raw: pd.DataFrame, location: str) -> pd.DataFrame:
    """Normalize gridstatus output to (timestamp_utc, location, lmp) schema."""
    if raw.empty:
        return pd.DataFrame(columns=["timestamp_utc", "location", "lmp"])

    # gridstatus typically returns: Interval Start, Interval End, Location, Market, LMP, ...
    # column casing has varied across versions; be defensive.
    cols_lower = {c.lower(): c for c in raw.columns}
    interval_col = cols_lower.get("interval start")
    location_col = cols_lower.get("location")
    lmp_col = cols_lower.get("lmp")
    if interval_col is None or lmp_col is None:
        raise RuntimeError(
            f"Unexpected gridstatus columns: {list(raw.columns)} — expected at least Interval Start + LMP"
        )

    out = pd.DataFrame(
        {
            "timestamp_utc": pd.to_datetime(raw[interval_col], utc=True),
            "location": (
                raw[location_col].astype("string") if location_col is not None else location
            ),
            "lmp": raw[lmp_col].astype("float64"),
        }
    )
    out = out.sort_values(["location", "timestamp_utc"]).reset_index(drop=True)
    return out


def get_lmp_chunk(
    market: str,
    location: str,
    chunk_start: datetime,
    chunk_end: datetime,
    refresh: bool = False,
) -> pd.DataFrame:
    """Fetch (or load from cache) a single chunk for one location.

    Cache key is `chunk_start` only — callers must use consistent CHUNK_DAYS
    windows aligned to a fixed origin (e.g. always iterate via `_iter_chunks`)
    so the cache stays coherent. Mixing a 7-day pull and a 30-day pull at the
    same start date will silently return whichever was stored first.
    """
    if market not in SUPPORTED_MARKETS:
        raise ValueError(f"Unsupported market {market!r}; expected one of {SUPPORTED_MARKETS}")
    location = resolve_hub(location)

    path = _chunk_path(market, location, chunk_start)
    if path.exists() and not refresh:
        return pd.read_parquet(path)

    import gridstatus  # heavy dep — import lazily

    iso = gridstatus.CAISO()
    logger.info(
        "Fetching CAISO %s %s [%s, %s) from OASIS",
        market, location, chunk_start.date(), chunk_end.date(),
    )
    raw = _fetch_chunk_with_retry(iso, market, location, chunk_start, chunk_end)
    out = _normalize(raw, location)

    out.to_parquet(path, index=False)
    logger.info("Cached %d rows to %s", len(out), path)
    return out


def get_lmp_series(
    market: str,
    location: str,
    start: str | datetime,
    end: str | datetime,
    refresh: bool = False,
) -> pd.Series:
    """Concatenate chunks across [start, end) and return a tz-aware UTC Series.

    Args:
        market: MARKET_RTD or MARKET_DAM.
        location: e.g. "TH_SP15".
        start: inclusive lower bound (date or ISO string).
        end:   exclusive upper bound (date or ISO string).
        refresh: if True, re-download each chunk even if cached.

    Returns:
        pd.Series indexed by `timestamp_utc`, named f"lmp_{market}_{location}".
        Duplicate timestamps (DST quirks) are dropped, keeping the first.
    """
    start_dt = pd.Timestamp(start).to_pydatetime()
    end_dt = pd.Timestamp(end).to_pydatetime()
    if end_dt <= start_dt:
        raise ValueError("end must be > start")
    location = resolve_hub(location)

    frames: list[pd.DataFrame] = []
    for chunk_start, chunk_end in _iter_chunks(start_dt, end_dt):
        df = get_lmp_chunk(market, location, chunk_start, chunk_end, refresh=refresh)
        frames.append(df)

    if not frames:
        return pd.Series(name=f"lmp_{market}_{location}", dtype="float64")

    all_df = pd.concat(frames, ignore_index=True)
    all_df = all_df[all_df["location"] == location] if "location" in all_df else all_df
    all_df = all_df.sort_values("timestamp_utc")

    s = all_df.set_index("timestamp_utc")["lmp"].rename(f"lmp_{market}_{location}")
    s = s[~s.index.duplicated(keep="first")]

    # Trim to [start, end) — chunks can overlap the requested window edges.
    start_utc = pd.Timestamp(start_dt, tz="UTC")
    end_utc = pd.Timestamp(end_dt, tz="UTC")
    s = s.loc[(s.index >= start_utc) & (s.index < end_utc)]
    return s


def coverage_summary(market: str, location: str) -> pd.DataFrame:
    """Audit cached chunks: chunk_start, n_rows, file size. Useful for spotting
    short / partial pulls during a backfill."""
    sub = CACHE_DIR / _market_dir(market) / location
    if not sub.exists():
        return pd.DataFrame(columns=["chunk_start", "n_rows", "size_kb"])
    rows = []
    for path in sorted(sub.glob("*.parquet")):
        chunk_start = pd.to_datetime(path.stem, format="%Y%m%d")
        df = pd.read_parquet(path)
        rows.append(
            {
                "chunk_start": chunk_start,
                "n_rows": len(df),
                "size_kb": round(path.stat().st_size / 1024, 1),
            }
        )
    return pd.DataFrame(rows)
