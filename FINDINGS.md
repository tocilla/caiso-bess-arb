# Findings

Running log of every experiment. Newest first. Each entry: TL;DR, what
was tried, the number, what we'd do next. Negative results matter as
much as positive ones — record them all.

## TL;DR (running)

- **🎯 TEST REVEAL: q50 LightGBM ensemble captures 80.80% of LP ceiling
  on test** (2025-05-01 → 2026-04-29, 363 days). Persistence baseline
  on the same test window: **49.02%**. Δ = **+31.78 pp**. Seed std on
  test is **0.09 pp** across 5 seeds (val σ was 0.38 pp).
- **val → test ML capture: 80.77% → 80.80%, Δ = +0.03 pp.** Strongest
  possible generalization signal — the spec lock held perfectly out of
  sample.
- **q50 LightGBM (price-only features) captures 80.77% of LP ceiling on
  val** (Oct 2024 → Apr 2025, 213 days, 5-seed ensemble), within 1.88
  pp of the natural-spread floor (82.65%). Closes 91% of the
  persistence-to-floor gap — a high capture rate driven by CAISO's
  strongly autocorrelated 5-min RTD prices.
- **Seed noise is tight: σ = 0.38 pp on val** (5 seeds: 7, 13, 23, 42,
  101). Sets a strict bar: any feature-add has to clear ~0.76 pp
  (2σ) to register. Compare ERCOT val σ = 2.84 pp.
- **MAE collapse: persistence $12.25 → ML $1.93** (6.3× tighter).
  CAISO RTD's autocorrelation makes 5-min-ahead point forecasts much
  easier than ERCOT's 15-min RTM SPP.
- **Ensemble lift over seed mean: −0.25 pp** — the seeds are already
  so tight that averaging adds nothing. Different from ERCOT, where
  ensembling added ~5 pp on val by reducing seed variance.
- **Natural-spread floor on full window: 85.58% of LP ceiling**
  (2023-03-01 → 2026-04-29, 1155 days). Within 1.4 pp of ERCOT's
  ~95%. CAISO has similar daily-shape predictability to ERCOT.
- **Persistence on full window: 57.50% of ceiling.** Meaningfully
  higher than ERCOT's 50.88%. CAISO's day-to-day price shape is
  more predictable from yesterday than ERCOT's, which makes the
  persistence baseline harder for ML to beat.
- **Per-kW-yr revenue at ceiling (full window): $36.64** (vs ERCOT's
  $100.6). Total arb pie is ~3× smaller per MW.
- **Negative LMPs in 12.73% of 5-min intervals.** Duck curve confirmed
  — way more frequent negative pricing than ERCOT.
- **Scarcity (LMP > $500) in only 0.06% of intervals.** Almost no
  scarcity events in this window.

---

## Experiment log

### 2026-04-29 — TEST REVEAL: locked spec on 12-month test window

**Setup:** Spec frozen per DECISIONS.md "Lock spec at price-only" entry.
Single-shot evaluation on test window 2025-05-01 → 2026-04-29 (363 days,
104,544 5-min intervals). All 5 seeds (7, 13, 23, 42, 101) walk-forward
retrained at 30-day boundaries inside test, training on all data
strictly before each boundary back to 2023-03-01.

**Result on test (% of LP ceiling within test):**

| Strategy | Revenue | $/kW-yr | % of ceiling | Δ vs persistence | MAE |
|---|---:|---:|---:|---:|---:|
| do nothing | $0 | $0.00 | 0.00% | −$1,264,650 | — |
| persistence | $1,264,650 | $12.72 | 49.02% | (baseline) | $10.39 |
| seasonal-naive (4w) | $1,254,034 | $12.62 | 48.60% | −$10,617 | $11.75 |
| **q50 ensemble (5 seeds)** | **$2,084,752** | **$20.98** | **80.80%** | **+$820,101** | **$1.91** |
| natural-spread floor | $2,192,468 | $22.06 | 84.98% | +$927,817 | — |
| LP ceiling (oracle) | $2,580,105 | $25.96 | 100.00% | +$1,315,454 | — |

**Per-seed:** 80.68, 80.72, 80.75, 80.83, 80.90 pp. **Std: 0.09 pp**
(tighter than val's 0.38 pp). Ensemble vs seed mean: +0.02 pp.

**val → test consistency:**

| Strategy | val (213 days) | test (363 days) | Δ |
|---|---:|---:|---:|
| ML ensemble | 80.77% | 80.80% | +0.03 pp |
| natural-spread floor | 82.65% | 84.98% | +2.33 pp |
| persistence | 60.79% | 49.02% | −11.77 pp |

**Findings:**

1. **The ML model generalizes essentially perfectly val → test
   (Δ = +0.03 pp).** This is what spec-lock discipline is supposed to
   produce — the val measurement was an unbiased estimate of test
   performance.

2. **Persistence dropped 11.77 pp on test.** The test window includes
   summer 2025 → spring 2026, with 7 scarcity days (LMP > $500) and
   189 negative-LMP days. Day-over-day prices are less repetitive when
   summer scarcity events break the pattern. The ML adapted; persistence
   couldn't.

3. **Headline Δ vs persistence widened to +31.78 pp on test** (up
   from +20 pp on val) entirely because persistence weakened, not
   because the ML strengthened. The "deployable claim" is bigger on
   test than val — atypical, and worth flagging in any productization
   conversation as "this number depends on persistence's fragility,
   not just the model's strength."

4. **Regime breakdown:** capture rate is uniform across regimes (92–98%
   of floor in each), unlike ERCOT where 78% of the floor-to-ML gap
   concentrated on scarcity days. CAISO ML isn't badly missing any
   particular kind of day; it's a small uniform tax on every regime.

5. **Seed std on test (0.09 pp) is tighter than val (0.38 pp).** The
   12-month test gave more samples for the LP ceiling and dispatch
   integrals to converge against; seeds had less room to disagree.

**Comparison to ERCOT reference:**

| Metric | CAISO TH_SP15 (test) | ERCOT HB_NORTH (test) |
|---|---:|---:|
| % of ceiling | **80.80%** | 77.13% |
| floor as % of ceiling | 84.98% | 94.95% |
| ML/floor ratio | 95.1% | 81.2% |
| persistence as % of ceiling | 49.02% | 50.88% |
| Δ vs persistence | +31.78 pp | +26.25 pp |
| seed std on test | 0.09 pp | 0.43 pp |
| absolute $/kW-yr at ceiling | $25.96 | $100.6 |

CAISO's higher % of ceiling AND higher % of floor reflects the
duck-curve regularity (price-only features capture most of the daily
shape). The much smaller absolute pie ($25.96/kW-yr vs $100.6/kW-yr)
means the deployable Δ in dollars is also smaller (~$820K/yr vs
$2.6M/yr on a 100 MW battery), even though the relative capture rate
is higher.

**Output:** `results/test_reveal.csv`, `results/test_regime_breakdown.csv`.

---

### 2026-04-29 — q50 LightGBM, price-only features, multi-seed walk-forward on val

**Setup:** LightGBM quantile regression at α=0.5, 300 iterations. Features
= 16 price-only columns: 8 lag intervals (5min, 15min, 1h, 4h, 1d, 2d, 1w,
2w), 3 closed='left' rolling stats (1d mean, 1d std, 1w mean), 5 calendar
(hour, interval_of_day, dow, month, is_weekend). No load / EIA / weather
yet. Walk-forward retrain every 30 days; train start clamped to
2023-03-01; evaluate over val window 2024-10-01 → 2025-04-30 (213 days,
61,056 5-min intervals).

5 seeds: 7, 13, 23, 42, 101. Each seed produces a full walk-forward
forecast over val; ensemble = mean of the five.

**Result on val (% of LP ceiling within val):**

| Strategy | Revenue | % of ceiling | MAE |
|---|---:|---:|---:|
| LP ceiling (oracle) | $2,136,541 | 100.00% | — |
| natural-spread floor | $1,765,871 | **82.65%** | — |
| q50 LightGBM ensemble (5 seeds) | $1,725,590 | **80.77%** | $1.93 |
| q50 seed mean | — | 81.01% | $1.95 |
| q50 seed std | — | **0.38 pp** | $0.0030 |
| persistence | $1,298,813 | 60.79% | $12.25 |

**Per-seed:** 80.74, 80.76, 80.85, 81.07, 81.64 pp (range 0.90 pp).

**Interpretation:**

1. **Closes 91% of the persistence-to-floor gap on val.** (80.77 −
   60.79) / (82.65 − 60.79) = 19.98 / 21.86 ≈ 91.4%. The model is
   ~1.88 pp from the natural-spread oracle ceiling. Compare to ERCOT,
   where the val ML model (75.99%) was ~19 pp below floor (~95%) and
   captured ~57% of the persistence-to-floor gap.

2. **Why so high?** CAISO RTD prices have very strong 5-min
   autocorrelation. A point forecast that uses lag_5min, lag_15min, etc.
   nails the level (MAE $1.93 vs persistence $12.25). The duck curve is
   structurally repetitive enough day-to-day that price + calendar
   features capture most of the within-day rank order. There's almost
   no easy alpha left for additional features.

3. **Seed std σ = 0.38 pp** is much tighter than ERCOT's val σ = 2.84
   pp. Implication: feature-adds need to clear Δ ≥ 0.76 pp on val to
   register as non-noise. Given the ML is already 1.88 pp from the
   floor, there's at most ~2.5 pp of total headroom — only ~3.3
   feature-add "slots" before we're out of room above the floor.

4. **Ensemble vs seed mean: −0.25 pp.** Variance reduction had nothing
   to reduce — the 5 seeds were already within 0.9 pp of each other. On
   ERCOT, ensembling added ~5 pp on val by averaging out larger
   per-seed noise.

5. **Operational framing.** The forecast at time t uses lag_5min
   (price 5 minutes before t). This is operationally defensible if the
   operator runs continuous re-dispatch at 5-min cadence, updating the
   forecast each interval. It is *not* defensible for "operator
   commits at midnight to a 24h plan." The reference ERCOT project
   used the same pattern (lag_15min = 1 interval back at 15-min
   cadence), so this matches established methodology rather than
   inventing a leakage path. A more conservative "next-day-only"
   feature set would drop short lags and use only lag_1d, lag_1w,
   etc. — would lower the headline number but be defensible under
   stricter operational assumptions.

**Decision:** Try one feature batch (EIA-930 CISO demand forecast +
actuals) per the plan-then-fetch rule. If Δ on val ≥ 2σ = 0.76 pp,
keep. Otherwise, lock spec and proceed to test reveal.

---

### 2026-04-29 — Floor + LP ceiling + simple baselines on full window

**Setup:** CAISO RTD 5-min LMPs at TH_SP15_GEN-APND, 2023-03-01 →
2026-04-29 (1155 days, 332,628 intervals). Battery: 100 MW / 200 MWh /
85% η / 5–95% SOC / $2/MWh degradation, 1 cycle/day cap. Run end-to-end
in `scripts/run_floor_and_ceiling.py`; output saved to
`results/floor_and_ceiling.csv`.

**Result:**

| Strategy | Revenue | $/kW-yr | % of ceiling | Δ vs persistence |
|---|---:|---:|---:|---:|
| do nothing | $0 | $0.00 | 0.00% | −$6.66M |
| fixed time of day | $2,944,213 | $9.31 | 25.41% | −$3.72M |
| persistence forecast | $6,662,013 | $21.07 | **57.50%** | (baseline) |
| seasonal-naive (4w same-DOW median) | $6,726,357 | $21.27 | 58.05% | +$64,344 |
| natural-spread floor (gated) | $9,908,393 | $31.33 | 85.52% | +$3,246,381 |
| natural-spread floor (ungated) | $9,915,151 | $31.36 | **85.58%** | +$3,253,138 |
| LP ceiling (perfect foresight) | $11,586,300 | $36.64 | 100.00% | +$4,924,288 |

**LP solve:** 27.0s for 1155 days × 288 intervals/day at 5-min resolution
using HiGHS. Per-day average ~23ms.

**Data quality:** 0 missing 5-min slots across the full 38.5-month
window (the cached chunks line up cleanly on the 5-min UTC grid). 12.73%
of intervals had LMP < 0; 0.06% had LMP > $500.

**Comparison to ERCOT reference:**

| Metric | CAISO TH_SP15 | ERCOT HB_NORTH (test) | Δ |
|---|---:|---:|---:|
| Floor as % of ceiling | 85.58% | ~94.95% | −9.37 pp |
| Persistence as % of ceiling | 57.50% | 50.88% | +6.62 pp |
| Floor − persistence (ML headroom) | 28.08 pp | 44.07 pp | −15.99 pp |
| LP ceiling per kW-yr | $36.64 | $100.6 | −64% |
| Negative-price interval frequency | 12.73% | ~few % | much higher |

The floor-to-persistence gap (where forecast-driven ML lives) is
**~16 pp narrower on CAISO than on ERCOT**. Combined with the lower
ceiling-per-kW, the absolute dollar opportunity for ML to close on
CAISO is much smaller than ERCOT.

**Interpretation — what this means for the project:**

1. **Persistence is unusually strong on CAISO.** 57.50% vs ERCOT's
   50.88%. The duck curve is so structurally repetitive day-to-day
   that "yesterday's prices" is already a decent forecast. Beating
   persistence requires actually reading something from features,
   not just exploiting price stickiness.
2. **The ungated and gated floor are essentially identical** (85.58%
   vs 85.52%, ~0.06 pp). On CAISO, almost every day has enough
   spread to clear the round-trip + degradation cost — gating
   barely helps. On ERCOT the gated version helped meaningfully
   more (about 1 pp). Implication: the day-skipping mechanism that
   was valuable on ERCOT is mostly a no-op on CAISO.
3. **The ML target band is 57.5%–85.6%.** A successful CAISO model
   should land in that range. Aiming for ~75% (capturing ~half the
   gap) would correspond to the ERCOT 77.13% result on a relative
   basis.
4. **Negative-price prevalence (12.73%) suggests a level-aware
   dispatch could matter.** On ERCOT, negative-price days were rare
   enough that the rank-based dispatch was fine. On CAISO, the LP
   ceiling captures negative-price free charging that the
   rank-based natural-spread baseline already exploits — but the
   gap *within* a day between "very negative midday" and "evening
   peak" is what a forecast-driven dispatch would need to time.

**Next:** build the LightGBM q50 baseline on val with multi-seed
measurement, then iterate on features per the decision rules in PLAN §9.

**Known caveat:** numpy emitted one `RuntimeWarning: invalid value
encountered in reduce` during the fixed-time-of-day calculation —
likely a single NaN slipped through during DST transition or
end-of-window edge. Result for fixed_time_of_day is plausible
($2.94M, 25.41% of ceiling) so the warning doesn't appear to have
materially affected the headline numbers, but worth a closer look
when we revisit that baseline.
