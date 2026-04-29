# Results — final, one-shot test reveal

Test window: **2025-05-01 → 2026-04-29** (363 days, CAISO TH_SP15 RTM
RTD 5-min LMPs). Battery spec: 100 MW / 200 MWh / 85% round-trip /
5–95% SOC / $2/MWh degradation / 1 cycle/day cap. Per-strategy numbers
in [scripts/test_reveal.py](scripts/test_reveal.py) and
[results/test_reveal.csv](results/test_reveal.csv).

## Headline

**Deployable claim:** the locked-spec ML ensemble adds **+$820,101 of
arbitrage revenue over the 12-month test window** vs. a persistence
baseline — equivalent to **+$8.20/kW-yr** on a 100 MW battery, or
**+31.78 pp** of ceiling captured over the most relevant deployable
alternative.

**Academic-comparable framing:** the ensemble captures **80.80%** of
the perfect-foresight revenue ceiling, **5.18 pp below the
natural-spread oracle floor (84.98%)**, with seed-noise standard
deviation of **0.09 pp** across 5 fits. Closes **88.4% of the
persistence-to-floor gap**.

| Strategy | Revenue | $/kW-yr | Δ vs persistence | % of ceiling | Forecast MAE |
|---|---:|---:|---:|---:|---:|
| do nothing | $0 | $0.00 | −$1,264,650 | 0.00% | — |
| persistence forecast (yesterday's prices) | $1,264,650 | $12.72 | (baseline) | 49.02% | $10.39 |
| seasonal-naive forecast (4-week same-DOW median) | $1,254,034 | $12.62 | −$10,617 | 48.60% | $11.75 |
| **q50 LightGBM ensemble (5 seeds, locked spec)** | **$2,084,752** | **$20.98** | **+$820,101** | **80.80%** | **$1.91** |
| natural-spread floor (*oracle, not deployable*) | $2,192,468 | $22.06 | +$927,817 | 84.98% | — |
| LP ceiling (*perfect foresight, theoretical*) | $2,580,105 | $25.96 | +$1,315,454 | 100.00% | — |

> **Why the bottom two rows aren't strategies.** The natural-spread floor
> and the LP ceiling both **cheat** by using realized prices that wouldn't
> have been knowable at decision time:
>
> - The **natural-spread floor** sorts each day's *realized* LMPs after the
>   fact, charges during the cheapest intervals, discharges during the most
>   expensive. Pure post-hoc oracle on the daily price ranks. A real
>   forecaster running threshold-rule dispatch can approach this number
>   but mathematically cannot exceed it.
> - The **LP ceiling** solves a perfect-foresight linear program given the
>   full sequence of true future prices. It's the absolute mathematical
>   maximum a battery with our spec could earn — by construction, no
>   forecasting strategy can ever beat it.
>
> Both are **benchmarks**, not algorithms. They tell us how big the
> arbitrage pie is (ceiling) and how much of it is theoretically reachable
> with perfect knowledge of the daily shape (floor). The only deployable
> comparison in this table is **persistence** — that's why the headline
> `Δ vs persistence` claim is measured against it.

## Stability across seeds (test)

| Metric | Mean | Std | Range |
|---|---:|---:|---:|
| % of ceiling | 80.78% | **0.09 pp** | 80.68 – 80.90% |
| MAE | $1.93 | $0.01 | $1.92 – $1.94 |

The 5-seed ensemble at 80.80% sits **+0.02 pp above the individual-seed
mean** — variance reduction had nothing to reduce, since seeds are
already within ~0.22 pp of each other. Seed std on test (0.09 pp) is
*tighter* than on val (0.38 pp) — the model is converging to a stable
regime regardless of which random seed it's fit with.

## val → test consistency

| Strategy | val (213 days) | test (363 days) | Δ |
|---|---:|---:|---:|
| ML ensemble | 80.77% | 80.80% | +0.03 pp |
| natural-spread floor | 82.65% | 84.98% | +2.33 pp |
| persistence | 60.79% | 49.02% | −11.77 pp |

The ML model's % of ceiling is **essentially identical between val and
test** — the strongest possible evidence the spec-lock approach
generalized. Persistence dropped substantially on test (−11.77 pp);
the test window is structurally less day-over-day repetitive than val,
likely because it includes summer scarcity events that disrupt
yesterday-ago patterns. The ML model's price lags + rolling stats
adapted to that, persistence couldn't.

## Where the ML gap to floor lives — by regime

Test set has 189 negative-price days (52%), 7 pure-scarcity days (2%),
and 4 mixed scarcity-plus-negative days, out of 363 total. Most of the
test revenue comes from negative-price days — that's CAISO's duck
curve in the test window.

| Regime | n_days | Floor revenue | ML revenue | ML/Floor | Floor−ML gap |
|---|---:|---:|---:|---:|---:|
| negative_only | 185 | $1,249,250 | $1,199,070 | 95.98% | $50,180 |
| normal | 171 | $587,995 | $543,341 | 92.40% | $44,654 |
| scarcity_only | 3 | $176,458 | $172,691 | 97.87% | $3,768 |
| both | 4 | $178,765 | $169,650 | 94.90% | $9,115 |

Capture rate is remarkably uniform across regimes (92–98% of floor in
each). Unlike ERCOT — where 78% of the floor-to-ML gap concentrated on
scarcity days — on CAISO the gap is **broadly distributed across
regimes**, with no single failure mode. This is consistent with the
high overall capture rate: the model isn't badly missing any
particular kind of day, it's just leaving a small uniform tax on each.

## Comparison to industry / academic context

| Reference | % of perfect foresight |
|---|---:|
| Commercial production (Ascend Analytics SmartBidder, claimed) | 90–95% |
| Recent academic SOTA (1MW/1MWh CID battery, [arXiv 2501.07121](https://arxiv.org/abs/2501.07121)) | 89% |
| Typical academic forecast-driven results, 1-cycle/day arb | 50–70% |
| **This project on test (CAISO TH_SP15)** | **80.80%** |
| Reference ERCOT version of this project, on test | 77.13% |
| Persistence baseline (this project) | 49.02% |

This project's 80.80% sits above the typical academic 50-70% range and
below commercial production claims. The gap to commercial is largely
scope: production optimizers use real-time data feeds, dynamic
intraday re-bidding, joint DAM + RTM + ancillary-services
optimization, and multi-cycle dispatch — capabilities deliberately
outside this project's bounds.

## Locked-in model spec (what produced the 80.80%)

| Component | Value |
|---|---|
| Algorithm | LightGBM, quantile objective at α=0.5 (median) |
| Iterations | 300 |
| Hyperparameters | Defaults (no tuning on val) |
| Features (16) | 8 price lags (5min, 15min, 1h, 4h, 1d, 2d, 1w, 2w), 3 rolling-price stats (closed='left' 1d mean/std, 1w mean), 5 calendar (hour, interval_of_day, dow, month, is_weekend) |
| Training window | 2023-03-01 → walk-forward boundary (no truncation experiments) |
| Walk-forward | Refit every 30 days |
| Seeds | 7, 13, 23, 42, 101 (predictions averaged for ensemble) |
| Dispatch | Forecast-gated daily-oracle threshold rule, 1 cycle/day cap |

Spec lock rationale: [DECISIONS.md](DECISIONS.md) "Lock spec at
price-only feature set" entry, 2026-04-29.

## What we did NOT touch

- **No hyperparameter tuning** on val. LightGBM defaults throughout
  except for `seed`, `num_iterations=300`, `objective=quantile`,
  `alpha=0.5`.
- **No model selection on test results.** Spec was frozen before reveal.
- **Test set was touched once.** Per [METHODOLOGY.md](METHODOLOGY.md) §1.
- **No load / EIA / weather features.** A deliberate stopping decision
  on val with the val headroom 1.88 pp from floor and a 0.76 pp 2σ
  threshold, see DECISIONS.md.

## What this means in practice

1. **Beating persistence by +31.78 pp** is the productizable claim.
   On a 100 MW battery, that's **~$820K/year** of additional
   arbitrage revenue vs. running the same dispatch logic on a
   yesterday's-prices forecast. Real, robust across seeds (±0.09 pp on
   test), holds out-of-sample.
2. **Below the natural-spread floor by 5.18 pp.** That floor is a
   *theoretical* benchmark requiring known realized prices. Useful as
   a yardstick — "how close can a perfect rank-aware forecast get?" —
   but not a deployable baseline.
3. **CAISO's ML capture rate is higher than ERCOT's despite a smaller
   absolute pie.** ERCOT had a $100/kW-yr ceiling and the model
   captured 77%. CAISO has a $26/kW-yr ceiling and the model captures
   81%. The duck curve is structurally easier to forecast at 5-min
   granularity than ERCOT's RTM volatility, even though there's
   ~3× less total revenue per MW to chase.
