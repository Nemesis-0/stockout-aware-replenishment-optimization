# Stockout-Aware Replenishment Optimization

**When does correcting for stockouts improve replenishment decisions?**

A seven-day linear program (LP) generated one replenishment plan from sales forecasts and another from forecasts of reconstructed demand. The comparison covers 25 products at Store 274 in [FreshRetailNet-LT](https://huggingface.co/datasets/Dingdong-Inc/FreshRetailNet-LT). Over 13 complete weeks, the second plan bought 52.49 more normalized units per week on average. Its simulated fill rate on the reconstructed demand proxy was 9.41 percentage points higher.

When the two plans bought the same amount each week, the reconstructed plan’s simulated fill rate was **1.55 percentage points lower** under the original schedules. An alternative rule for choosing among equally optimal schedules put it **0.59 points higher**. Both comparisons use the same reconstructed demand proxy. Actual unmet demand was unobserved.

[Weekly comparisons](#weekly-comparisons) · [How the schedules were compared](docs/model_specification.md#timing-among-equally-good-plans)

![Weekly proxy fill-rate contrasts for the archived and proportional schedules](figures/allocation_timing.svg)

## Why did the ranking reverse?

The weekly budget matched the sales forecast total in all 13 weeks. The reconstructed forecasts were higher, so some demand had to go unfilled in the plan. Maximizing total service and then the minimum fill rate across products still left a choice of delivery days.

The alternative rule, tested after the original analysis, chose a schedule as close as possible to ordering in proportion to forecast demand. For the reconstructed plan it preserved each product’s weekly quantity but shifted deliveries across days in every week. A late delivery cannot fill an earlier missed sale, and only 80% of surplus stock carries over to the next day.

| Forecast used for planning | Archived timing | Proportional timing | Change in mean simulated fill |
|---|---:|---:|---:|
| Recorded sales | 74.880% | 74.864% | −0.016 pp |
| Reconstructed demand | 73.330% | 75.452% | +2.122 pp |
| Reconstructed minus sales | −1.550 pp | +0.588 pp | +2.138 pp |

Each week has equal weight. The sales schedules coincided in the first nine weeks. In the last four, peak daily sales forecasts exceeded capacity and the two schedules differed. Shifting deliveries in the reconstructed plan accounted for almost the entire change in the gap.

## Main findings

Daily capacity was set to the 60th percentile of earlier demand totals. The service comparisons below use simulated fill on the reconstructed proxy. Store-level changes in service or profit were unobserved.

| Comparison | Recovered − raw | Interpretation |
|---|---:|---|
| Forecast-dependent purchases, 13 weeks | **+9.41 pp** | The plan based on reconstructed demand bought 52.49 more units per week. This comparison combines purchasing volume with allocation. |
| Equal weekly purchases, 13 weeks (archived) | **−1.55 pp** | Overall fill fell while the fill rate for the worst-served product rose by 4.66 pp. |

The chart below preserves the original two-stage comparison. In the additional check, minimizing absolute distance from forecast-proportional purchases raised the worst-product difference to +5.09 pp. The aggregate result was positive in 10 of 13 weeks on the proxy and negative on average against recorded sales. This exploratory rule was chosen after the original analysis.

![Forecast-dependent versus equal-procurement policy comparisons](figures/policy_information_value.png)

The budget comparison includes a week only if each plan can buy the specified amount without exceeding its own forecast total. Both archived allocation rules favored the sales forecast at each feasible budget. No week met the condition at 90% or 100% of capacity.

| Common purchases as share of seven-day capacity | Eligible weeks | Standard LP allocation | Alternative equally optimal allocation |
|---|---:|---:|---:|
| 60% | 13 | −1.09 pp | −2.05 pp |
| 70% | 10 | −1.29 pp | −1.72 pp |
| 80% | 7 | −1.71 pp | −2.34 pp |
| 90% / 100% | 0 | Not estimable under this restriction | Not estimable under this restriction |

For context, forcing **all 13 weeks** to spend each budget gave archived two-stage differences of −1.09, −0.41, +1.39, +4.34 and +7.76 pp. The positive values include weeks with purchases above a model's forecast.

![Forecast-feasible common-budget sensitivity](figures/budget_sensitivity.png)

The rows above use different subsets of weeks; they are **descriptive, not a
causal dose-response comparison**. The full 60–100% forced-purchase experiment
is retained in regenerated CSVs, but purchases above a model's forecast total
cannot be interpreted as pure resource-allocation efficiency. The LP can
choose different purchase schedules that are equally good for
its forecast-service and fairness objectives. Those equally optimal schedules
may nonetheless lead to different simulated results.

## When does the ranking change?

At 30% of the reconstructed uplift, the recovered forecast had **1.04 points higher weighted absolute percentage error (WAPE)** across the same 13 weeks. Yet its proportional schedule filled **0.14 points more** of that demand, while the archived schedule filled **2.52 points less**. Both comparisons fix the weekly purchase total. Forecast error alone does not determine which schedule fills more demand.

![Changes in forecast error and fill rate as the evaluation target varies](figures/demand_path.svg)

The horizontal axis varies only the assumed demand used to score the plans. Zero uses observed sales and one uses the full reconstruction. The data do not reveal which multiplier best describes unmet demand. [Methods, sign changes and week omissions](docs/model_specification.md#varying-the-demand-used-for-evaluation)

## Weekly comparisons

Each row averages the same 13 weeks. When recorded sales serve as the evaluation target, both scheduling rules favor the sales forecast. At full reconstruction, the proportional rule favors the reconstructed forecast.

| Fraction of the reconstructed increment | WAPE gain | Archived schedule | New two-stage solve | Proportional timing |
|---|---:|---:|---:|---:|
| 0% | −4.086 | −3.127 | −3.016 | −0.357 |
| 30% | −1.043 | −2.516 | −2.411 | +0.137 |
| 100% | +3.738 | −1.550 | −1.507 | +0.588 |
| 150% | +5.049 | −1.130 | −1.092 | +0.643 |

All entries are percentage points. Positive values favor reconstruction. WAPE gain is the reduction in forecast error relative to the sales forecast. The service columns show the corresponding change in fill rate. The last three columns use the same weekly purchase totals.

Across 200 random linear tie-breaks, the full-proxy contrast ranged from −1.994 to −1.166 points. These draws explore schedules without sampling them uniformly.

### Reproducing the tables and figures

To reproduce the reversal, place the two public Parquet files in `data/raw/` and run `python3 -B notebooks/replay_timing.py`. It rebuilds the forecasts and targets, checks each saved schedule against both planning objectives and scores all 13 weeks. The compact schedules preserve the choices made in the original solves even if a new solve breaks ties differently.

Run `python3 -B notebooks/check_service.py` from the repository root. The script uses the Python standard library to check weekly means, count wins and omit each week in turn. The [52 weekly comparisons](data/weekly_service.csv) cover four demand scenarios and contain no individual transactions.

The same command checks the [204 archived forecast scores](data/forecast_scores.csv) for all 17 origins and ranks the four methods separately for each evaluation target. Run `python3 -B notebooks/test_check_service.py` to test the checks on synthetic scores.

To redraw both SVG figures, run `python3 -B notebooks/service_figures.py`. It checks the four weekly means against the [1,501-point demand path](data/demand_path.csv) and replaces only `figures/allocation_timing.svg` and `figures/demand_path.svg`.

### Does the product order change the decision?

Each of 25 permutations places the same 25 products in a different order in both planning problems, with the order held fixed across the 13 weeks. After solving, each row goes back to its original product before scoring. The comparison holds total weekly procurement fixed and checks feasibility, planned service and worst-product fill. The proportional choice must also retain the same minimum distance from its target.

| Schedule | Range of 13-week mean fill differences | Positive means |
|---|---:|---:|
| Two-stage LP, solved again | −1.627 to −0.931 pp | 0/25 |
| Proportional timing | +0.561 to +0.592 pp | 25/25 |

Each difference is the reconstructed-input plan minus the sales-input plan, evaluated on the full reconstructed proxy. Reordering changed the size of the contrast. Its direction stayed the same within each rule in this exploratory run. The permutations reuse the same weeks and cannot quantify sampling uncertainty. Solver versions can select different schedules. The retrospective portfolio also requires product availability in the evaluation file.

With both source files in `data/raw/`, run these commands from the project root.

    python3 -B notebooks/demand_path.py --orders 25
    python3 -B notebooks/allocation_sensitivity.py --directions 200

The first command prints the demand path, including the 0.30 scenario, and repeats the allocation comparison with seed 452. The second uses random linear objectives. Both solve the LP again. Their optional `--actions PATH` argument accepts a full `base_equal_budget_actions.csv` from a local run. The compact replay above needs no such file.

### Where could the unobserved demand fall?

The stress tests redistribute extra demand across products and days while keeping the weekly total fixed. Each test halves or doubles the relative weight of one of four groups. Two groups reflect stockout duration (over eight hours or over twelve hours). The other two cover weekends and Monday through Wednesday. Weekly rescaling caps each increment at 1.5 times its original size before the scenario fraction is applied.

At full uplift the proportional contrast ranged from +0.525 to +0.641 points across the eight scenarios. With only 30% of the uplift, the range was +0.037 to +0.218. The lower end is close to zero. These scenarios bound neither the actual missing demand nor the service difference under other reconstruction errors.

**Cohort selection.** The [selection criteria](docs/dataset_notes.md) use the full sample. Holding the store fixed and applying those criteria before March 24, 2025 gave 27 products. Over the 13 policy weeks, 468 product-days were missing and no week was complete. Rebuilding forecasts, capacity and budgets for the 21 products shared with the original cohort gave −1.426 points for the two-stage rule and +0.670 for proportional timing. The overlap still depends on later availability. Missing days were never set to zero.

Run `python3 -B notebooks/stress_checks.py`. Use `python3 -B notebooks/demand_path.py --weekly --grid` for weekly summaries and the full grid from a new solve. For the archived and proportional columns, `python3 -B notebooks/replay_timing.py` checks the entire grid against the saved schedules.

<details>
<summary>Notebook workflow, forecast comparisons and planning benchmark</summary>

## Research workflow

Run the notebooks in order. The final evaluation uses the cohort from Notebook 01 and checks its reference forecast against the output of Notebook 02.

| Notebook | Question and output |
|---|---|
| [01 — Dataset Audit](notebooks/01_dataset_audit.ipynb) | Inspect the original Parquet files; reconstruct the fixed cohort in `data/processed/study_portfolio.csv` |
| [02 — Demand Analysis](notebooks/02_demand_analysis.ipynb) | Validate demand reconstruction, evaluate historical forecasts, and generate `recovered_demand.csv` and `demand_forecast.csv` |
| [03 — Optimization](notebooks/03_optimization.ipynb) | Reproduce the original seven-day service/fairness LP, myopic benchmark, shadow values and capacity sensitivity |
| [04 — Policy Evaluation](notebooks/04_policy_evaluation.ipynb) | Regenerate 17 weekly prediction origins, 13 complete policy weeks, budget contrasts, inventory diagnostics and sensitivity |

Notebooks 02–04 use [`notebooks/research_core.py`](notebooks/research_core.py) for demand recovery, model fitting or optimization. Notebook 01 selects the products from the two source files.

## Methods and original planning benchmark

**Stockout-censored demand.** The proxy estimates operating-hour demand from
pre-origin hourly sales shares on partially censored days and historical
product-weekday means when censoring is more severe. The reconstruction is
never below observed sales. The original rule comparison yielded **13.8% validation WAPE** on artificially masked complete days used for selection. True lost demand during stockouts is unobserved.

**Forecasts.** For each product and day of the week, the two weekday baselines average the four most recent available observations before the forecast origin. One uses recorded sales and the other uses reconstructed demand. Missing dates can extend the lookback beyond four weeks. In the original final week, the reconstructed weekday mean achieved **26.8% WAPE** on 81 uncensored product-days.

For each of 17 forecast origins, WAPE divides the sum of absolute errors by the sum of target values for that week. The table averages the 17 ratios with equal weight. Only 13 weeks have the full portfolio needed for the decision comparison.

XGBoost had the lowest mean error on reconstructed demand and on uncensored days. The sales-based weekday mean had the lowest error across all recorded sales.

| Evaluation target | Raw weekday | Recovered weekday | Random Forest | XGBoost |
|---|---:|---:|---:|---:|
| Reconstructed proxy | 33.23% | 29.97% | 27.58% | 27.25% |
| Recorded sales on uncensored days | 27.72% | 28.97% | 27.38% | 26.74% |
| All recorded sales | 30.10% | 33.62% | 32.43% | 31.76% |

Notebook 04 produced the 17 weekly comparisons above. Notebook 02 pools 1,372 predictions across eight validation folds before dividing total absolute error by total reconstructed demand. Its saved Random Forest WAPE is 29.42%. A separate refit gave 29.44%.

Recovery helps the weekday baseline against a proxy built with the same rule. The comparison reverses on uncensored days, a selected subset. Neither comparison identifies demand during stockouts. The tree-model comparisons are retrospective.

**Planning.** The seven-day LP maximizes forecast demand fulfilled, then
maximizes the minimum weekly product-level fill ratio while holding optimal
total service fixed. Its original fixed-week scenario has 408.6563 forecast
units, serves 393.6844 (96.34%), and leaves 14.9719 model-implied unmet
units. A proportional same-day (myopic) benchmark serves 387.4029 and
leaves 21.2534 unmet units. The LP reduces unmet forecast demand by
29.6% relative to the myopic benchmark, where the denominator is the
myopic unmet demand (21.2534). This is an *in-model comparison on the
forecast used by the optimizer*, not observed operational uplift.

For a different comparison, hold the forecast fixed and switch from myopic to LP planning. Across the 13 archived weeks the mean proxy fill changes were +0.13 pp (raw weekday), +0.36 pp (recovered weekday), −0.47 pp (Random Forest) and −0.20 pp (XGBoost). All four medians were zero.

**Decision evaluation.** For each forecast origin, decisions are fixed before
the target week. Subsequent observed sales and reconstructed-demand proxies
are replayed under identical hypothetical daily capacity, initial inventory
and carryover assumptions. Native forecasts may imply different purchases;
equality-constrained weekly LPs isolate allocation at common procurement.
Reports include product fairness, inventory decay, terminal inventory and
optimal-face sensitivity alongside aggregate proxy service.

</details>

<details>
<summary>Replication results, environment and seven-day diagnostics</summary>

## Which results repeated?

A full Linux run of the four notebooks reproduced 17 origins, 13 complete weeks and the inventory accounting checks for 109,200 product-day rows. It used Python 3.12.16, NumPy 2.3.5, pandas 2.2.3, SciPy 1.17.0, scikit-learn 1.8.0, XGBoost 3.5.0 (CPU) and DuckDB 2.0.1.

| Quantity | Archive | Rerun |
|---|---:|---:|
| Additional purchases per week, native LP | +52.49 | +52.49 |
| Proxy fill change, native LP | +9.41 pp | +9.41 pp |
| Proxy fill change, equal weekly purchases | −1.550 pp | −1.507 pp |
| Feasible budgets at 60%, 70%, 80% of capacity, weeks | 13, 10, 7 | 13, 10, 7 |
| Standard LP fill changes for those budgets, pp | −1.09, −1.29, −1.71 | −1.15, −1.42, −1.57 |
| LP minus myopic, Random Forest | −0.47 pp | −0.35 pp |
| LP minus myopic, XGBoost | −0.20 pp | −0.25 pp |
| XGBoost WAPE on proxy, uncensored days, all sales | 27.25%, 26.74%, 31.76% | 27.20%, 26.61%, 31.72% |

Both runs identified the same best forecast for each target. XGBoost had the lowest mean weekly WAPE on the demand proxy and on uncensored days. The sales-based weekday mean led on all recorded sales (30.10% in both runs).

The tree forecasts differed slightly. Even with identical weekday forecasts, different schedules can satisfy both LP objectives. The fixed-purchase difference stayed negative in the two runs of the original solver rule. Switching the rule to proportional timing changed the sign on the proxy. The comparison cannot isolate any one dependency as the cause of the numerical differences.

After running the notebooks, compare the new results with the tables using `python3 -B notebooks/check_service.py --results data/processed/policy_evaluation`. The check reports the new ranking separately so that a fresh fit can produce a different order.

## Independent reproduction

1. Follow the [data setup instructions](data/README.md) to place `train.parquet` and `eval.parquet` in `data/raw/`.
2. Install the dependencies in a virtual environment.

   ```bash
   python3 -m venv .venv
   .venv/bin/python -m pip install -r requirements.txt
   ```

3. Run Notebooks 01–04 in order from `notebooks/` using the same environment. Notebook 04 creates `data/processed/policy_evaluation/` if needed and stops if it contains files. Use a fresh working directory for a new run to preserve existing results.
4. Inspect `data/processed/policy_evaluation/SCIENTIFIC_AUDIT.json` and
   the regenerated CSVs. The original plots come from the notebooks.
5. For the additional schedule and masking checks, run `python3 -B notebooks/allocation_sensitivity.py --directions 200` from the project root. The weekly chart compares the archived schedules with the additional selector. Exact two-stage schedules can differ across solver runs.

## Original seven-day planning diagnostics

These show the *optimization model's own forecast-demand scenario*, not
outcomes from the 13-week decision replay.

![Original modeled daily fulfillment versus myopic replenishment](figures/daily_fulfillment_comparison.png)

![Original modeled daily inventory carryover](figures/inventory_carryover.png)

![Marginal forecast-service value of daily capacity](figures/capacity_shadow_values.png)

</details>

## Interpretation and limitations

- The cohort was selected retrospectively using the entire training period
  and evaluation-period series identifiers. **Cohort selection is not
  point-in-time.** Forecast fitting, recovery references and weekly capacity
  calibration use only pre-origin information *within that fixed cohort*.
- The dataset contains sales, stockout indicators and related retail fields,
  **not observed retailer ordering, inventories, procurement costs or latent
  lost demand**. The assumed ordering capacity, zero initial inventory and carryover
  represent modeled scenarios rather than recovered retailer operations.
- The recovered-demand proxy and 1.5× uplift case are assumptions, not
  observed counterfactual demand or statistical uncertainty bounds.
- Weekly observations are dependent and analyses are exploratory/post-hoc.
  Neither statistical significance nor a deployment benefit is claimed.
- Fixed-procurement equality comparisons must be distinguished from
  resource-limited purchasing ceilings. High forced budgets can overpurchase
  relative to a model's own predicted demand; those results are not
  an identified allocation-value estimate.
