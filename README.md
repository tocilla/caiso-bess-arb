# CAISO BESS arbitrage — forecast-driven dispatch research

A research investigation into how much of the theoretical arbitrage revenue a
100 MW / 200 MWh battery on CAISO can realistically capture using
forecast-driven dispatch, evaluated under proper walk-forward discipline on a
single-shot held-out test set.

Mirrors the methodology of an earlier ERCOT investigation, applied to a
structurally different market (two-settlement DAM/RTM, heavy solar
penetration, lower price tails).

## Headline result (test window, 2025-05-01 → 2026-04-29)

**The deployable claim:** the model adds **+$820K/year** of arbitrage
revenue on a 100 MW battery over a persistence baseline — **+31.78 pp**
vs. the most relevant deployable comparison.

**The academic-comparable claim:** the model captures **80.80%** of the
perfect-foresight revenue ceiling on a one-shot test reveal, **5.18 pp
below** the natural-spread oracle floor (84.98%). Seed-noise std is
**0.09 pp** across 5 fits; ensemble vs val Δ is **+0.03 pp**, the
strongest possible generalization signal.

| Strategy | Revenue | $/kW-yr | Δ vs persistence | % of ceiling |
|---|---:|---:|---:|---:|
| Do nothing | $0 | $0.00 | −$1.26M | 0.00% |
| Persistence forecast | $1.26M | $12.72 | (baseline) | 49.02% |
| Seasonal-naive forecast | $1.25M | $12.62 | −$11K | 48.60% |
| **This project's ML ensemble** | **$2.08M** | **$20.98** | **+$820K** | **80.80%** |
| Natural-spread floor (oracle, *not deployable*) | $2.19M | $22.06 | +$928K | 84.98% |
| LP ceiling (perfect foresight, *theoretical bound*) | $2.58M | $25.96 | +$1.32M | 100.00% |

> **Note on floor and ceiling.** The bottom two rows are **not strategies you
> can run** — they cheat by using realized prices that wouldn't have been
> knowable at decision time. The natural-spread floor sorts each day's
> *realized* prices and picks the cheapest/most-expensive intervals; the LP
> ceiling solves a perfect-foresight optimization given every future price.
> Both are *benchmarks* that bound how big the arbitrage pie is and how
> much of it is theoretically reachable. The deployable comparison is
> persistence — that's why the headline `Δ vs persistence` claim is
> measured against it, not against the floor or the ceiling.

Full results, regime breakdown, and industry context: [RESULTS.md](RESULTS.md).

## Project structure

```
.
├── PLAN.md          # project charter (what / why / how)
├── METHODOLOGY.md   # evaluation protocol — splits, walk-forward, metrics
├── DATA.md          # data sources, as-of semantics, schema, references
├── FINDINGS.md      # running log of every experiment with TL;DR at top
├── DECISIONS.md     # architecture / scope decisions with rationale
├── RESULTS.md       # final test-set numbers
├── src/             # battery sim, dispatch, baselines, features, models
├── scripts/         # entry points (data fetch, experiments, reveal)
├── tests/           # 25 unit tests incl. anti-leakage tests
├── configs/         # YAML configs (splits, battery spec)
└── data/, results/  # raw data gitignored; headline CSVs committed
```

## What's in scope

- CAISO RTM (5-min RTD) Settlement Point LMPs at TH_SP15
  (`TH_SP15_GEN-APND`), 2023-03-01 → 2026-04-29 (~38 months — the
  CAISO public OASIS API retention window)
- 1 cycle/day cap, 100 MW / 200 MWh / 85% round-trip battery (matches
  ERCOT reference for direct methodological comparability)
- Price-only features (8 lags, 3 rolling stats, 5 calendar)
- Walk-forward evaluation with 30-day retraining cadence
- Threshold-rule + forecast-gate dispatch (no MILP, no DAM/RTM joint
  optimization)

## What's not in scope

- Ancillary services (RegUp/RegDown/Spin/NonSpin) — meaningful in CAISO
  but historically a smaller per-MW share for BESS than ERCOT's AS stack
- Sub-5-min dispatch
- Co-located solar / hybrid configurations
- Real-time generator outage feeds
- Live deployment — this is research, not a product

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

CAISO public OASIS data is anonymous (no API key required).

## Reproducing the headline result

```bash
# 1. Cache CAISO LMPs (DAM hourly + RTM 5-min, ~40 minutes, anonymous)
python scripts/fetch_caiso_lmp.py --start 2023-03-01 --end 2026-04-29

# 2. Compute the natural-spread floor + LP perfect-foresight ceiling
python scripts/run_floor_and_ceiling.py

# 3. q50 LightGBM walk-forward, 5 seeds, on val
python scripts/run_ml_baseline.py

# 4. Test reveal — locked spec, single-shot
python scripts/test_reveal.py
```

The walk-forward harness re-fits the model at every 30-day boundary
inside the test window, so each run is multi-minute regardless of
whether anything is cached.

## Methodology highlights

- **Chronological 50/18/32 split** on a small dataset. Train
  2023-03 → 2024-09, val 2024-10 → 2025-04, test 2025-05 → 2026-04.
  Test ratio is larger than the conventional 70/15/15 because the
  alternative is a 6-month winter-only test that misses CAISO's
  summer-scarcity regime — see [DECISIONS.md](DECISIONS.md).
- **Test set touched once.** Every model selection, hyperparameter, and
  feature decision was made on val. Test was revealed after the spec
  was frozen.
- **Walk-forward retraining** at 30-day boundaries. Each retrain uses
  only data strictly before the boundary.
- **Anti-leakage tests** verify no future data influences current-time
  features (see [tests/test_forecasters_and_gate.py](tests/test_forecasters_and_gate.py)).
- **Multi-seed evaluation.** 5 seeds (7, 13, 23, 42, 101); ±σ of seed
  noise measured on val (0.38 pp) before the test reveal, where it
  came in even tighter (0.09 pp).

## Notable findings

Documented in [FINDINGS.md](FINDINGS.md):

- **Persistence is unusually strong on CAISO** — 57.5% of ceiling on
  the full window, vs ERCOT's 50.9%. The duck curve is structurally
  repetitive day-to-day, so "yesterday's prices" is already a decent
  forecast.
- **Negative LMPs in 12.7% of 5-min intervals** across the full
  window. CAISO duck curve confirmed at scale; on the test window
  (May 2025 – Apr 2026), 52% of days had at least one negative LMP.
- **The natural-spread floor is 85.6% of LP ceiling** — within 1.4 pp
  of ERCOT. CAISO has similar daily-shape predictability.
- **Locked-spec ML hits 80.80% on test, val→test Δ of +0.03 pp.**
  Strongest possible generalization signal — the model's % of ceiling
  is essentially identical on val and test despite the test set
  containing the summer-scarcity regime (7 days with LMP > $500).
- **Spec-lock decision: skipped the EIA / load / weather feature
  iteration** because val headroom above floor (1.88 pp) was below
  the 2σ feature-add threshold (0.76 pp) by less than a 3-feature
  margin. Iterating in that band would be data-dredging. The
  reasoning is recorded in [DECISIONS.md](DECISIONS.md).

## Data window — context

CAISO's public OASIS API retains the most recent ~39 months of LMPs
(rolling). Older data exists in CAISO's [Historical OASIS Data
Downloader](https://oasis-bulk.caiso.com/) (a Requester-Pays S3 bucket
launched November 2025, ~$5–15 in AWS egress for an 8-year backfill)
but requires AWS credentials and is deferred. The public window is
sufficient for a research-grade evaluation:

- Full annual cycle in test (May → April)
- ~7 walk-forward retrain points in val, ~12 in test
- Test set covers the BESS-saturated 2025–2026 regime — the world a
  deployed model would actually run in

## License

[MIT](LICENSE).

## Things you should NOT trust this project for

- A deployable, real-time BESS dispatch system. This isn't engineered
  for production.
- Tomorrow's price prediction. The forecaster is good enough to inform
  daily charge/discharge selection but not for prop trading or hedging.
- Generalization beyond CAISO TH_SP15. The reference ERCOT version of
  this project hit 77.13% on its test; the same methodology lands at
  80.80% on CAISO. Different ISOs / hubs will have different floors,
  ceilings, and ML capture rates.
- Short-duration batteries. The setup is tuned for a 2-hour battery.
- Multi-year forecasts. The ~38-month data window is enough for a
  defensible single-shot result, not enough to cross-validate over
  multiple climate regimes.
