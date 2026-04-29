# Decisions

ADR-lite log of scope, architecture, and methodology decisions. Newest first.
Every entry records: what was decided, alternatives considered, and why.
If a decision is reversed later, add a new entry — do not edit old ones.

## Entry template

```
## YYYY-MM-DD — <short title>

**Decision:** one sentence.

**Alternatives considered:**
- A — pros / cons
- B — pros / cons

**Rationale:** why we picked this, in 2–4 sentences.

**Revisit when:** the trigger that would make us reopen this.
```

---

## Log

### 2026-04-29 — Lock spec at price-only feature set; skip the EIA / load / weather iteration

**Decision:** Freeze the model spec at the q50 LightGBM baseline reported
in [FINDINGS.md](FINDINGS.md) "q50 LightGBM, price-only features" entry.
No further feature iterations on val before the test reveal.

**Spec frozen:**
- LightGBM, quantile objective at α=0.5, 300 iterations, default params
  otherwise (no hyperparameter tuning on val).
- 16 features: 8 price lags (5min, 15min, 1h, 4h, 1d, 2d, 1w, 2w),
  3 closed='left' rolling stats (1d mean, 1d std, 1w mean), 5 calendar
  (hour, interval_of_day, dow, month, is_weekend).
- Walk-forward retrain every 30 days; train start clamped to
  2023-03-01.
- 5 seeds: 7, 13, 23, 42, 101. Predictions averaged for the ensemble.
- Dispatch: forecast-gated daily-oracle threshold rule, 1 cycle/day cap.

**Alternatives considered:**
- Add EIA-930 CISO demand forecast + actuals → measure on val per the
  "Δ ≥ 2σ" rule (~0.76 pp on this dataset). Rejected for the reason
  below.
- Add HRRR weather forecasts (SoCal bbox). Same rejection.
- Hyperparameter tune LightGBM on val. Rejected: the reference ERCOT
  project deliberately skipped this and the no-tuning-on-val
  discipline is part of the methodology.

**Rationale:** The price-only baseline already lands at 80.77% of LP
ceiling on val, **1.88 pp** below the natural-spread floor (82.65%).
Seed std is 0.38 pp, so the 2σ feature-add threshold is 0.76 pp. Any
single positive feature-add would consume ~40% of the remaining
headroom-above-floor; a sequence of 2-3 feature iterations would be
data-dredging on a margin that's already noise-bounded. Stopping when
the runway is this narrow is more honest than chasing additional pp on
val and inflating the apparent test number.

This is exactly the kind of stopping rule the methodology was built
for — see PLAN.md §9 ("Stop adding features when two consecutive
features come back within noise"). We're invoking the spirit of that
rule one step earlier: we can already see the 2σ bar is unreachable
inside the available headroom.

**Revisit when:** an extension of the data window (via the CAISO bulk
historical archive) gives us a wider train series and a different
floor-vs-persistence shape, or if we change the dispatch model in a
way that opens new headroom (e.g. multi-cycle, DAM/RTM joint
optimization).

### 2026-04-29 — Test ratio of 32% on a small dataset

**Decision:** Splits are 19/7/12 months (50/18/32) on the ~38-month window,
*not* the conventional 70/15/15. The 12-month test runs 2025-05-01 →
2026-04-29 to cover a full annual cycle including CAISO summer scarcity.

**Alternatives considered:**
- 70/15/15 → train 27mo / val 6mo / test 6mo. Test would land entirely in
  winter (2025-11 → 2026-04), missing CAISO's heat-driven scarcity peak.
  Headline numbers on a non-representative test window are misleading.
- 60/20/20 → train 23mo / val 8mo / test 8mo. Better val coverage but test
  still doesn't include a full summer cycle.
- Walk-forward expanding-window across the full 38mo with no fixed test
  cut. Powerful, but harder to explain and compare against the reference
  project's spec-lock framing.

**Rationale:** With limited data, a non-representative test set is worse
than a slightly larger representative one. Annual seasonality matters for
CAISO BESS arbitrage (duck curve in summer vs winter, scarcity events
clustered in heat waves). A 12-month test makes the headline number
robust across regimes; the larger ratio is the cost of doing it honestly.

**Revisit when:** project gets extended via the CAISO bulk historical
archive (which would restore enough total data to run a conventional
70/15/15 split with a multi-year representative test).

### 2026-04-29 — Data window: ~38 months on free public OASIS API

**Decision:** Use CAISO's public OASIS API, which retains the most recent
~39 months of LMP data. Effective project window: **2023-03-01 → today**.
This supersedes the earlier "2018-01-01 → present" decision (logged
2026-04-27 below), which assumed the full historical archive was
publicly available without auth.

**Alternatives considered:**
- CAISO Historical OASIS Data Downloader
  (https://oasis-bulk.caiso.com/, requester-pays S3 in us-west-1).
  Provides the full archive back to ~1998; estimated ~$5–15 in AWS
  egress for an 8-year TH_SP15 backfill. Rejected for now because it
  requires an AWS account and the public-API window is sufficient for a
  research-grade phase-1 evaluation.
- gridstatus.io paid hosted API (~$200–1000/mo). Rejected: cost out of
  proportion to project scope.
- Other ISOs with longer public retention (e.g. ERCOT). Already done in
  the reference project; this project is specifically about CAISO.

**Rationale:** ~38 months is enough for one full annual cycle in the test
set, ~7 walk-forward retrain points in val, and a defensible headline
number. Methodology mirrors the reference ERCOT project; the smaller
data depth is disclosed in the README and DATA.md, not glossed over.
The test set covers the recent BESS-saturated CAISO regime, which is
the world a deployed model would actually run in.

**Revisit when:** results motivate a follow-up on a longer window
(e.g. the model adds clear value above persistence and we want
multi-year robustness).

### 2026-04-27 — *(superseded)* Data window: 2018-01-01 → present

**Decision:** Train/val/test span 2018-01-01 → present (~8.3 years), with
70/14/16 split.

**Status:** Superseded 2026-04-29. The plan assumed CAISO's public API
exposed the full nodal-market history. It doesn't — there's a 39-month
rolling-retention window. Older data is available via the bulk historical
archive (requester-pays S3) but is deferred. See "Data window: ~38 months
on free public OASIS API" entry above.

### 2026-04-27 — RTM resolution: 5-min RTD (not 15-min FMM)

**Decision:** All dispatch simulations use 5-minute RTD intervals.

**Rationale:** CAISO's 5-min RTD is the price stream that dispatches
storage resources in real time; the 15-min FMM is the financial-binding
interval for some products but BESS resources participating as
NGRs/PDRs typically settle at the 5-min RTD level. This contrasts with
ERCOT, where 15-min RTM SPPs are the settlement price (and the ERCOT
reference project chose 15-min for that reason). The CAISO market is
structurally different and the resolution choice flows from that.

**Revisit when:** we discover settlement nuance specific to a BESS
participation model that argues for 15-min instead, or when modeling
sub-5-min ancillary-services response.

### 2026-04-27 — ISO: CAISO, hub: TH_SP15

**Decision:** Use CAISO RTD LMPs at the TH_SP15 trading hub
(canonical OASIS pnode `TH_SP15_GEN-APND`). Data via `gridstatus.CAISO` /
OASIS.

**Alternatives considered:**
- Hub — TH_NP15 (Bay Area / Sacramento): less congested, cleaner LMP
  signal, equivalent in geographic balance to ERCOT's HB_NORTH. Rejected:
  TH_SP15 hosts the bulk of CAISO's utility-scale BESS fleet and is the
  hub most public CAISO BESS analyses (Modo, GridStatus posts) benchmark
  against, which makes our results comparable to published work.
- Hub — TH_ZP26 (Central Valley): smaller, less liquid. Rejected: less
  reference material.

**Rationale:** TH_SP15 maximizes external comparability. The reference
hub for the most-published CAISO BESS work is where we want our numbers
to land for like-for-like comparison.

**Revisit when:** generalization testing (run the same pipeline on
TH_NP15 and TH_ZP26 to test hub-dependence), or if SP15 turns out to
have data-quality issues the others don't.

### 2026-04-27 — Project scope

**Decision:** One ISO (CAISO), one hub (TH_SP15), 5-min RTD LMPs as the
primary dispatch target with hourly DAM LMPs pulled for context, point
forecast, threshold-rule dispatch. Full evaluation protocol
([METHODOLOGY.md](METHODOLOGY.md)) applies from day one.

**Alternatives considered:**
- Start with deep models and distributional forecasts — rejected:
  complexity hides leakage and debugging is harder when we haven't
  verified the data.
- Joint DAM + RTM optimization — rejected: the rank-based one-cycle
  dispatch from the reference project is already a tight scope.
- Skip evaluation protocol to move faster — rejected: the discipline is
  the whole point; sloppy early numbers poison the project.

**Rationale:** Code generation is fast, but understanding data and
avoiding leakage is not. Keep the code surface small until the data is
trustworthy and the natural-spread baseline is measured.

**Revisit when:** floor + ceiling + persistence + ML baseline are
honestly evaluated on val.
