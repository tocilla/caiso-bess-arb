# CAISO BESS arbitrage — project plan

> Project charter, written before the headline number is in. Records the
> framing and discipline this repo set out with. Outcomes live in
> [RESULTS.md](RESULTS.md); the experiment log lives in [FINDINGS.md](FINDINGS.md);
> design decisions made along the way are in [DECISIONS.md](DECISIONS.md).

## 1. Goal

Apply a forecast-driven BESS arbitrage research methodology — chronological
splits, walk-forward retraining, multi-seed evaluation, single-shot test
reveal — to **CAISO** (California ISO). Mirrors an earlier ERCOT-version
methodology applied to a structurally different market.

## 2. Why CAISO is different from ERCOT

- **Two-settlement DAM + RTM with CRRs.** ERCOT has a DAM (since Dec
  2010) but it's financial-only and lightly used; most ERCOT BESS
  revenue routes through RTM + AS. CAISO DAM clears physical schedules
  and is the dominant settlement, with RTM (5-min RTD inside 15-min FMM)
  handling deviations.
- **Heavy solar penetration.** Pronounced "duck curve": deep midday
  troughs from solar surplus, sharp evening ramps. More predictable
  daily structure *might* lift the natural-spread floor, but duck-curve
  days also produce frequent negative midday LMPs that the rank-based
  one-cycle baseline can mishandle. Floor could go either direction —
  measure first, no prior.
- **Lower price tails.** Offer cap ~$1000–2000/MWh vs ERCOT's historical
  $9000/MWh (now $5000/MWh). Less upside per scarcity hour.
- **Less concentrated AS revenue stack.** RegUp/RegDown/Spin/NonSpin
  exist but are historically a smaller per-MW share for BESS than
  ERCOT's RegUp/RRS/ECRS. Out of scope.

## 3. Scope

1. One ISO (CAISO), one hub (TH_SP15 / `TH_SP15_GEN-APND`), 5-min RTD
   LMPs as the primary dispatch target, hourly DAM LMPs pulled for
   context features, 1 cycle/day cap.
2. Battery: 100 MW / 200 MWh / 85% round-trip / 5–95% SOC / $2/MWh
   degradation. Same spec as the ERCOT reference project for direct
   methodological comparability.
3. Data window: **2023-03-01 → 2026-04-29** (~38 months) — the full
   public-OASIS retention window. See [DATA.md](DATA.md) §1 for why this
   is what's available without authentication.
4. Splits: train ~19mo / val ~7mo / **test 12mo** (full annual cycle
   including summer scarcity). Non-conventional ratio — see
   [DECISIONS.md](DECISIONS.md) for why.
5. Build:
   - Data pipeline (CAISO LMPs + load actuals + EIA-930 + HRRR for SoCal bbox)
   - Floor + LP ceiling + persistence + seasonal-naive
   - q50 LightGBM baseline on val with multi-seed
6. **Headline question:** does a forecast-driven LightGBM model
   meaningfully beat persistence on CAISO RTM, evaluated honestly on a
   one-shot 12-month test, with seed noise quantified?

## 4. Problem definition

Two coupled sub-problems — keep them separate so we always know whether
gains come from better forecasts or better dispatch logic.

**4a. Price forecasting.** Given information available at time *t*,
forecast 5-min RTM LMPs at TH_SP15 over the next 24h.

**4b. Dispatch optimization.** Given a forecast + battery physics, choose
a charge/discharge schedule.

## 5. Baselines

Same five-strategy evaluation as the ERCOT reference; details in
[METHODOLOGY.md](METHODOLOGY.md) §4. Deployable: do nothing, fixed time
of day, persistence, seasonal-naive. Theoretical ceilings: natural-spread
floor, LP perfect foresight.

## 6. Modeling approach

Strict progression. Do not skip ahead until the previous step has been
measured on val.

1. Floor + LP ceiling on full window → measures the difficulty bar.
2. Persistence + seasonal-naive → deployable baselines.
3. q50 LightGBM with price lags + calendar + rolling stats → first ML.
4. Multi-seed measurement of seed noise on val before any comparative
   claims.
5. Add feature classes one at a time only if Δ ≥ 2σ on val.
6. Lock the spec on val. Reveal test once.

## 7. Operating principles (applied from day 1)

1. **Measure seed noise BEFORE any comparative claim.** Run a 5-seed
   measurement of the LightGBM baseline as one of the first 2-3
   experiments. Every later "Δ = X pp" claim is evaluated against that
   noise floor.
2. **Define decision rules per experiment-class, not per batch.** Group
   features by signal type (smooth daily forecast vs discrete-event
   indicator vs hourly-vintage forecast); don't bucket structurally
   different signals under one exit rule.
3. **Plan-then-fetch for features.** Commit to using a feature *before*
   fetching, or don't fetch. Speculative pulls become unfinished
   integrations after the decision-rule exit fires.
4. **Stable doc structure.** Seven docs: README, PLAN, METHODOLOGY,
   DATA, FINDINGS, DECISIONS, RESULTS. Resist new top-level docs.

## 8. Pitfalls to avoid

- **Seed noise.** Likely larger on this 7-month val than on the ERCOT
  2-year val. Measure it before publishing any "this feature helps"
  claim.
- **MAE is decoupled from dispatch revenue.** The forecast-gate ranks
  intervals within each day; daily aggregate features that improve MAE
  often do nothing for revenue. Don't trust point-forecast metrics as
  proof-of-improvement.
- **Daily-vintage exogenous features mostly don't help rank-based
  dispatch** (per ERCOT findings — wind/solar/HRRR/outage all came up
  null). Hourly-vintage forecasts are the natural next move if daily
  fails.
- **Decision-aware loss weighting hurts** in rank-based dispatch
  framing. Don't bother unless we change the dispatch to use levels.
- **Don't peek at the test set.** Lock the spec on val first, reveal
  test once, accept the number whatever it is.

## 9. Decision rules

- **Done when:** floor + ceiling measured, persistence + naive
  measured, at least one fitted ML baseline measured on val with
  multi-seed.
- **Add a new feature only if:** delta on val ≥ 2σ of seed noise.
- **Stop adding features when:** two consecutive features come back
  within noise. The pattern is real.
- **Touch test set when:** spec is fully frozen (architecture +
  features + hyperparameters all decided on val).
