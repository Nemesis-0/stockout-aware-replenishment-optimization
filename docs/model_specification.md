# Multi-Period Replenishment Optimization Model

## 1. Scope

This study formulates a deterministic seven-day replenishment problem
for the 25-product portfolio selected at Store 274. Demand inputs are the
stockout-aware forecasts produced in `02_demand_analysis.ipynb`.

The model focuses on replenishment rather than price optimization. The public
dataset does not provide observed procurement costs, absolute selling prices,
inventory quantities, replenishment quantities, or experimentally identified
price-demand response. Capacity and inventory-carryover parameters introduced
below are therefore treated as explicit planning-scenario assumptions rather
than retailer-specific estimates.

The final decision rule uses a two-stage lexicographic linear program:

1. maximize total fulfilled forecast demand;
2. among maximum-service solutions, maximize the minimum weekly product-level
   fill rate.

A candidate inventory-minimization tie-breaker was evaluated separately but
was found to be redundant under the base scenario and is not part of the final
decision rule.

## 2. Sets and Indices

- $i \in \mathcal{I}$: products, with $|\mathcal{I}| = 25$
- $t \in \mathcal{T}$: planning days, with $|\mathcal{T}| = 7$

The planning horizon covers July 14–20, 2025.

## 3. Demand Inputs

Let

$$ d_{it} \ge 0 $$

denote the forecast demand for product $i$ on day $t$.

Notebook 02 averages the four most recent available observations of reconstructed demand for product $i$ on the same day of the week as $t$. The history ends before the forecast week. A missing date extends the lookback. Rolling validation selected this rule before the July 14–20, 2025 holdout.

Demand is treated as deterministic within each optimization scenario.

## 4. Decision Variables

For each product $i$ and day $t$:

$$ x_{it} \ge 0 $$

is the replenishment quantity arriving at the beginning of day $t$,

$$ s_{it} \ge 0 $$

is fulfilled demand during day $t$, and

$$ I_{it} \ge 0 $$

is usable end-of-day inventory.

The Stage 2 fairness model additionally introduces

$$ 0 \le z \le 1, $$

where $z$ is the minimum weekly product-level fill rate guaranteed across
the portfolio.

## 5. Scenario Parameters

The optimization uses the following planning parameters:

- $\alpha \in [0,1]$: fraction of end-of-day inventory remaining usable on
  the following day;
- $R_t \ge 0$: total replenishment capacity available on day $t$;
- $I_{i0} \ge 0$: usable initial inventory for product $i$.

The dataset does not directly identify these quantities. They are therefore
specified transparently and varied through sensitivity analysis.

## 6. Scenario Calibration

Daily replenishment-capacity scenarios are anchored to empirical quantiles of
historical portfolio-level recovered demand using only dates for which all 25
study products are observed. This balanced calibration period contains 193
days spanning July 11, 2024 through July 13, 2025.

The four capacity scenarios are:

| Scenario | Historical Quantile | Daily Capacity |
|---|---:|---:|
| Tight | 50th percentile | 53.367548 |
| Base | 60th percentile | 56.867736 |
| Adequate | 75th percentile | 62.850277 |
| Relaxed | 90th percentile | 70.481525 |

These values provide reproducible planning scales. They are not estimates of
the retailer's actual replenishment capacity.

Inventory-carryover scenarios are:

| Scenario | $\alpha$ |
|---|---:|
| High perishability | 0.60 |
| Base | 0.80 |
| No decay benchmark | 1.00 |

The base planning experiment therefore uses

$$ R_t = 56.867736 \qquad \text{for all } t, $$

$$ \alpha = 0.80, $$

and

$$ I_{i0} = 0 \qquad \text{for all } i. $$

The zero-initial-inventory condition is a planning assumption rather than a
claim about the retailer's actual inventory position.

## 7. Inventory Dynamics

Replenishment $x_{it}$ is assumed to arrive at the beginning of day $t$
and is therefore available to satisfy demand on that day.

For the first planning day,

$$ I_{i1} = I_{i0} + x_{i1} - s_{i1}. $$

For subsequent days,

$$ I_{it} = \alpha I_{i,t-1} + x_{it} - s_{it}, \qquad t=2,\ldots,T. $$

The carryover factor $\alpha$ represents the fraction of previous
end-of-day inventory that remains usable on the following day.

## 8. Demand-Fulfillment Constraints

Fulfilled demand cannot exceed forecast demand:

$$ 0 \le s_{it} \le d_{it}, \qquad \forall i,t. $$

No backlogging is allowed. Unfulfilled demand on one day is not transferred
to later days.

## 9. Shared Replenishment-Capacity Constraint

Total replenishment on each day cannot exceed the daily planning capacity:

$$ \sum_{i \in \mathcal{I}} x_{it} \le R_t, \qquad \forall t. $$

This shared constraint creates competition for replenishment capacity across
products and links the allocation problem to the intertemporal inventory
dynamics.

## 10. Stage 1: Maximum Total Service

The first optimization stage maximizes total fulfilled demand:

$$ S^* = \max \sum_{i \in \mathcal{I}} \sum_{t \in \mathcal{T}} s_{it}, $$

subject to the inventory-balance, demand, capacity, and nonnegativity
constraints.

This objective identifies the maximum aggregate service level achievable
under the planning scenario.

Because the objective depends only on aggregate fulfilled demand, multiple
product-level allocations may attain the same value $S^*$.

## 11. Stage 2: Max-Min Product Fairness

Define weekly forecast demand for product $i$ as

$$ D_i = \sum_{t \in \mathcal{T}} d_{it}. $$

The second stage preserves the Stage 1 optimum:

$$ \sum_{i \in \mathcal{I}} \sum_{t \in \mathcal{T}} s_{it} = S^*. $$

For every product,

$$ \sum_{t \in \mathcal{T}} s_{it} \ge z D_i. $$

The Stage 2 objective is

$$ z^* = \max z. $$

Because

$$ z \le \frac{\sum_t s_{it}}{\sum_t d_{it}} $$

for every product, maximizing $z$ maximizes the minimum weekly product-level
fill rate.

The final decision rule therefore follows the lexicographic priority

$$ \text{maximum aggregate service} \;\longrightarrow\; \text{maximum minimum product service}. $$

Aggregate efficiency is never sacrificed to improve fairness.

## 12. Candidate Inventory-Minimization Tie-Breaker

A candidate third objective was evaluated after fixing both

$$ \sum_{i,t}s_{it}=S^* $$

and

$$ z=z^*. $$

The proposed tie-breaker was

$$ \min \sum_{i,t} I_{it}. $$

Under the base scenario, this objective did not reduce aggregate carried
inventory.

Summing the inventory-balance equations across all products and planning days
gives

$$ \sum_i\sum_t x_{it} = \sum_i\sum_t s_{it} + (1-\alpha) \sum_i\sum_{t=1}^{T-1} I_{it} + \sum_i I_{iT} - \sum_i I_{i0}. $$

In the base solution, all seven daily replenishment-capacity constraints are
binding, so aggregate replenishment is fixed. Aggregate service is also fixed
at the Stage 1 optimum, initial inventory is zero, and aggregate terminal
inventory is zero. The aggregate inventory-carryover term is therefore fixed
as well.

The candidate objective consequently cannot reduce total carried inventory.
It selects a different product-day allocation from the same optimal set rather
than improving the aggregate inventory profile. It is retained as a model
diagnostic but omitted from the final optimization rule.

## 13. Capacity Shadow Values

Capacity sensitivity is analyzed using the Stage 1 maximum-service model.

For the constraint

$$ \sum_i x_{it} \le R_t, $$

the capacity shadow value measures the local change in maximum fulfilled
demand associated with a small increase in $R_t$.

Because the numerical solver minimizes the negative Stage 1 service objective,
the reported service shadow value is the negative of the solver marginal.

These values are interpreted only as local marginal quantities within the
specified deterministic planning scenario.

The solver dual values are also checked through finite-difference
perturbations of individual daily capacity limits.

## 14. Sensitivity Analysis

The service model is re-solved over the Cartesian product of the four
capacity scenarios and three carryover scenarios.

The primary sensitivity outcomes are:

- total fulfilled demand;
- portfolio fill rate;
- unmet forecast demand.

Allocation-specific inventory quantities are not treated as identified
sensitivity outcomes because the service-only Stage 1 objective may admit
multiple optimal replenishment and inventory allocations once maximum service
has been achieved.

The sensitivity analysis therefore focuses on service-side consequences of
capacity scarcity and inventory carryover rather than on arbitrary
solver-selected allocations.

## 15. Myopic Policy Benchmark

The optimized multi-period plan is compared with a proportional same-day
replenishment policy.

For day $t$, define total forecast demand as

$$ D_t = \sum_i d_{it}. $$

The myopic allocation factor is

$$ q_t = \min \left( 1, \frac{R_t}{D_t} \right). $$

The benchmark fulfills

$$ s^{\text{myopic}}_{it} = q_t d_{it}. $$

The policy therefore allocates capacity proportionally across current-day
demand but does not build inventory in anticipation of future demand.

This benchmark is designed to isolate the value of intertemporal planning
rather than compare the optimization model with an intentionally weak policy.

## 16. Interpretation Boundary

All demand, replenishment, inventory, and capacity quantities are expressed
in normalized planning units.

The model does not estimate or claim:

- actual Dingdong procurement costs;
- actual retail prices or profits;
- actual replenishment capacity;
- actual starting inventory;
- actual spoilage or shelf-life parameters;
- deployed retailer decisions.

The carryover and capacity values are explicit scenario assumptions used to
study the structure and implications of a replenishment decision problem.

Optimization improvements relative to the myopic benchmark are therefore
model-implied results under the stated planning scenario rather than observed
business-performance gains.
---

## Retrospective Forecast-to-Decision Evaluation

The original seven-day LP is the common optimizer for the full study. The retrospective policy evaluation freezes each forecast's replenishment decisions before examining the corresponding target week. The fixed cohort has 25 products. Seventeen weekly forecasting origins are evaluated, with thirteen complete-product weeks for policy comparisons.

### Information available at each origin

Each week, the recovery rule, Random Forest and XGBoost use only data recorded before the forecast origin. The two weekday means use the same four observation dates for a given product and weekday. One averages sales and the other averages reconstructed demand. The daily capacity limit is a quantile of reconstructed demand totals on earlier days with all 25 products present. Product selection used the full sample.

**Gaps in the weekday history.** The label `4-Week Weekday Mean` refers to four observations for the same weekday. For example, the April 25 forecast for product 199 used the four Fridays from January 10 through January 31, 2025. A gap affected 28 of the 2,275 product-days in the 13 complete weeks, all for this product in the four weeks starting April 21 through May 12.

### Inventory simulation and outcomes

For a *frozen plan* $x_{it}$ and chosen evaluation demand $d^{\mathrm{eval}}_{it}$, the simulator starts from zero inventory and uses

$$
A_{it} = x_{it}+\alpha I_{i,t-1}, \qquad
s_{it} = \min(A_{it},d^{\mathrm{eval}}_{it}), \qquad
I_{it} = A_{it}-s_{it}.
$$

Expired inventory between dates is $(1-\alpha)I_{i,t-1}$. Demand remaining unmet on a day is not carried as a backorder. The simulator checks both demand conservation and inventory conservation. Aggregate fill rate is total served divided by total evaluation demand. Product fairness uses only products with strictly positive evaluation demand.

Evaluation views are observed sales, the reference-fitted reconstructed-demand proxy, and a 1.5× multiplier on the reconstructed portion above observed sales. These are *sensitivity cases*, not estimates or confidence limits for true lost demand.

### Common procurement and allocation

In the native comparison, raw and reconstructed forecasts may cause different total purchase volumes. To examine allocation conditional on equal total procurement, the planning LP adds an exact weekly equality:

$$\sum_{i,t}x_{it}=B.$$

The common budget $B$ depends only on pre-origin forecasts and capacity. The baseline matched comparison uses the minimum of the two forecast totals and seven times daily capacity. A supplementary grid sets $B$ to 60%, 70%, 80%, 90%, and 100% of the modeled seven-day capacity, fixing the total **as an equality** in both LPs.

When $B$ exceeds the total demand forecast by either model, the equality forces replenishment beyond forecast needs. Such rows are retained and marked as non-eligible for an at-or-below-forecast *allocation* interpretation. A sign change at these budgets confounds allocation with the forced overpurchase.

### Degenerate optima and policy identification

The Stage 2 service/fairness optimum need not select a unique procurement plan. Two deterministic allocations are examined: the solver's Stage 2 allocation and an additional just-in-time tertiary objective that preserves both planned optima within numerical tolerance. The difference between selectors is an identification sensitivity, not a statistical interval or an exhaustive bound over every optimal action.

### Limitations and provenance

All additional policy comparisons are exploratory and post-hoc. In particular, the original July evaluation week had already been inspected before the added policies and models were considered. Historical product-weeks should not be counted as independent product-day randomized trials. The underlying data do not provide actual counterfactual customer demand, purchase orders, inventory, or economic costs; comparisons are normalized simulated service and inventory outcomes, not demonstrated retailer savings.

## Timing among equally good plans

For each complete week, let $B$ be the minimum of the two forecast totals and seven times daily capacity. Each model first maximizes total service and then the minimum product fill rate subject to that service level. The third step keeps both optima and minimizes

$$
\sum_{i,t}\left|x_{it} - B \frac{d_{it}}{\sum_{j,s}d_{js}}\right|.
$$

Here $d$ is the model's own seven-day forecast and $x$ is its purchase schedule. Nonnegative deviations bound each signed difference in both directions. No realized demand enters the program. Daily capacity and 80% retention are unchanged. The additional criterion can itself have ties and was chosen after the original study. It differs from the earlier just-in-time sensitivity.

| Mean weekly difference, reconstructed minus raw (pp) | Archived two-stage | Re-solved two-stage | Proportional tie-break |
|---|---:|---:|---:|
| Recorded sales | −3.13 | −3.02 | −0.36 |
| Reconstructed proxy | −1.55 | −1.51 | +0.59 |
| Proxy with 1.5× uplift | −1.13 | −1.09 | +0.64 |
| Worst product, proxy | +4.66 | +4.66 | +5.09 |

Six of the 26 two-stage purchase schedules changed by more than 0.000001 in at least one cell between archive and rerun. The same forecasts and budgets pass the checks on flow, capacity and both planning objectives. A different allocation can produce a different replay even when the optimization has succeeded. The original two-stage solution was negative in all 13 weeks on the proxy. The proportional solution was positive in 10.

**How unusual is the reversal?** Run with `--directions 200` to minimize random linear purchase costs after fixing both original objectives. For each week a direction assigns the same independent standard-normal costs to both models. The 200 means across 13 weeks ranged from −1.994 to −1.166 pp, with a median of −1.546 and no positive means. Random directions favor exposed vertices. They do not sample all feasible optima uniformly. The proportional result provides a counterexample to invariance, not evidence that most schedules favor reconstruction.

The following common-budget comparisons use the fresh solve. Eligible weeks are those where the required purchase fits both forecasts. Entries are mean weekly proxy fill differences in percentage points. The earlier chart uses the archived two-stage and just-in-time solutions.

| Budget | Eligible | Two-stage, all | Two-stage, eligible | Proportional, all | Proportional, eligible |
|---|---:|---:|---:|---:|---:|
| 60% | 13 | −1.15 | −1.15 | +0.20 | +0.20 |
| 70% | 10 | −0.51 | −1.42 | +0.44 | +0.30 |
| 80% | 7 | +1.46 | −1.57 | +0.76 | +0.33 |
| 90% | 0 | +4.40 | — | +1.19 | — |
| 100% | 0 | +7.76 | — | +0.80 | — |

## Varying the demand used for evaluation

For recorded sales $s$ and reconstructed demand $r$, use $y(a)=s+a(r-s)$, with a common multiplier from 0 to 1.5 in steps of 0.001. This post-hoc analysis holds fixed both weekday forecasts, daily capacity, common weekly purchase quantity, 80% retention and the purchase schedules. Only the outcome used in the replay varies.

Compute WAPE as total absolute error divided by total demand within each week. Compute fill as total quantity served divided by the same denominator. Average the weekly ratios with equal weights. A positive contrast favors the recovered forecast. The WAPE column subtracts the recovered error from the raw error. Fill columns subtract raw service from recovered service.

| Uplift multiplier | WAPE reduction | Archived fill difference | Fresh solve | Proportional timing |
|---|---:|---:|---:|---:|
| 0 | −4.086 | −3.127 | −3.016 | −0.357 |
| 0.25 | −1.510 | −2.621 | −2.507 | +0.061 |
| 0.50 | +0.718 | −2.169 | −2.100 | +0.381 |
| 0.75 | +2.480 | −1.856 | −1.816 | +0.523 |
| 1.00 | +3.738 | −1.550 | −1.507 | +0.588 |
| 1.25 | +4.535 | −1.329 | −1.292 | +0.616 |
| 1.50 | +5.049 | −1.130 | −1.092 | +0.643 |

All entries are percentage points over the 13 complete weeks. Proportional fill changes sign between **0.213 and 0.214**. Forecast error changes rank between **0.414 and 0.415** on these weeks, and between 0.408 and 0.409 using all 17 forecast origins. These are numerical brackets for the specified schedules and demand path. A grid alone cannot rule out additional crossings between adjacent points.

**Influence of individual weeks.** At the full proxy, dropping each week in turn gives 12-week mean differences of −1.623 to −1.447 points for the archive, −1.585 to −1.401 for the fresh solve, and +0.512 to +0.655 for proportional timing. Each proportional omission has a grid crossing, with brackets spanning 0.163 to 0.264. These are sensitivity ranges, not sampling intervals.

**Sensitivity to gaps in the weekday history.** A separate retrospective check omits the four affected weeks from both schedules. In `data/weekly_service.csv`, keep rows with `multiplier = 1` and `week` on or after May 19, 2025. Across those nine weeks, the means of `archived` and `proportional` are −1.70 and +0.52 percentage points. The reversal persists when the evaluation drops those dates and retains all 25 products. The original schedules are unchanged.

**Between grid points.** For weekly sales total $S>0$ and total uplift $U$, increasing the multiplier by $h$ raises demand by $hU$. With fixed purchases, no backorders and retention at most one, each plan's total service rises by between zero and $hU$. Higher early demand can only reduce later inventory. The lower bound also follows from conservation, since spoilage and terminal inventory cannot increase. Thus the difference in served quantities changes by at most $hU$ in absolute value. Allowing for the changing denominator bounds the change in the fill contrast by $2hU/S$. Averaging this bound over weeks at a half-step of 0.0005 gives 0.02048 percentage points. Even after adding that bound to their grid maxima (−1.1303 and −1.0922), both two-stage comparisons stay negative throughout this interval. This does not cover arbitrary optimal schedules or product-specific demand errors.

Run `python3 -B notebooks/replay_timing.py` with the [original inputs](../data/README.md) to check the archived and proportional schedules. It reads normalized purchases from `data/schedule_timing.csv` and reconstructs the forecasts, daily capacity and common weekly budget. It checks the two planning optima for both schedules and the proportional allocation’s minimum absolute deviation. It then replays the inventory recursion over the full grid.

For a fresh solve, use `python3 -B notebooks/demand_path.py`. Its optional `--actions PATH` argument expects the full `base_equal_budget_actions.csv` export from a local run. A fresh solve can pick another optimum. The original calculations used NumPy 2.3.5, pandas 2.2.3 and SciPy 1.17.0.

## The switch after twelve masked hours

Across 17 origins the [supplement](../notebooks/allocation_sensitivity.py) takes 1,564 complete product-days, masks 12 and 13 consecutive operating hours from the same four start times, and evaluates both estimators on each mask. High-volume days reach the product's pre-origin upper quartile of complete-day operating sales. The table pools absolute error and divides by total complete sales in each stratum.

| Group | Hours hidden | Hourly shares | Historical mean |
|---|---:|---:|---:|
| High volume | 12 | 54.13% | 35.92% |
| High volume | 13 | 63.08% | 35.93% |
| Remaining | 12 | 62.20% | 32.61% |
| Remaining | 13 | 72.38% | 32.61% |

For high-volume days, signed error divided by sales switches from +7.35% with the 12-hour share rule to −35.93% with the 13-hour mean rule. Even at 12 hours the mean rule gives −35.91%. The comparison holds the mask fixed as well as varying duration. Repeated masks are dependent. These deliberately long masks stress the boundary and do not reproduce the original validation mix or the mechanism causing real stockouts.

Weighting complete days by the historical stockout frequency for their product and weekday changes the high-volume 12-hour share WAPE to 55.85% and the 13-hour mean WAPE to 37.30%. The weights use only pre-origin days. This cannot reproduce demand-dependent missingness within those strata.

The rerun used NumPy 2.3.5, pandas 2.2.3 and SciPy 1.17.0. From the project root use `python3 -B notebooks/allocation_sensitivity.py --directions 200`. If a prior `base_equal_budget_actions.csv` is available, supply its path with `--actions` to verify and replay its saved purchases. The compact timing replay does not need the full export.
