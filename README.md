# Stockout-Aware Replenishment Optimization

**When does correcting stockout-censored sales actually improve replenishment decisions?**

Across 13 complete retrospective weeks, forecasts using reconstructed demand led
to more purchasing and higher simulated service. Under the reported LP allocations,
reconstructed-demand plans had lower aggregate proxy service in all 13 weeks
at equal weekly purchase totals. Alternative optimal allocations can change
individual weekly comparisons. These are simulated comparisons, not observed
retailer outcomes.

This study connects demand reconstruction, time-ordered prediction, a seven-day
linear program, and retrospective policy evaluation on the public
[FreshRetailNet-LT](https://huggingface.co/datasets/Dingdong-Inc/FreshRetailNet-LT)
dataset. It studies a fixed portfolio of 25 products at Store 274, comparing
predictions made from observed sales with predictions made from reconstructed
demand. The study asks when improvements in input information lead to
meaningfully better resource-allocation decisions.

## Main findings

The primary retrospective scenario uses daily capacity calibrated to a
pre-origin 60th percentile and 80% usable inventory carryover. Values below
are **mean weekly percentage-point changes in simulated service on a
reconstructed-demand proxy**, not measured retailer improvements.

| Comparison | Recovered − raw | Interpretation |
|---|---:|---|
| Forecast-dependent replenishment, 13 weeks | **+9.41 pp** | Recovered-input LP purchases approximately 52.49 more units per week on average; the gain is **not** isolated allocation value |
| Equal total weekly procurement, 13 weeks (reported LP solutions) | **−1.55 pp** | Recovered-input LP has lower aggregate proxy service at the shared purchase total; worst-product fill improves by approximately 4.66 pp |

![Forecast-dependent versus equal-procurement policy comparisons](figures/policy_information_value.png)

Under fixed, **forecast-feasible** common budgets, the following
post-hoc sensitivity analysis excludes weeks where a purchase equality would
force either model to buy more than its own forecast total:

| Common purchases as share of seven-day capacity | Eligible weeks | Standard LP allocation | Alternative equally optimal allocation |
|---|---:|---:|---:|
| 60% | 13 | −1.09 pp | −2.05 pp |
| 70% | 10 | −1.29 pp | −1.72 pp |
| 80% | 7 | −1.71 pp | −2.34 pp |
| 90% / 100% | 0 | Not estimable under this restriction | Not estimable under this restriction |

![Forecast-feasible common-budget sensitivity](figures/budget_sensitivity.png)

The rows above use different subsets of weeks; they are **descriptive, not a
causal dose-response comparison**. The full 60–100% forced-purchase experiment
is retained in regenerated CSVs, but purchases above a model's forecast total
cannot be interpreted as pure resource-allocation efficiency. The LP can
choose different purchase schedules that are equally good for
its forecast-service and fairness objectives. Those equally optimal schedules
may nonetheless lead to different simulated results.

## Research workflow

| Notebook | Question and output |
|---|---|
| [01 — Dataset Audit](notebooks/01_dataset_audit.ipynb) | Inspect the original Parquet files; reconstruct the fixed cohort in `data/processed/study_portfolio.csv` |
| [02 — Demand Analysis](notebooks/02_demand_analysis.ipynb) | Validate demand reconstruction, evaluate historical forecasts, and generate `recovered_demand.csv` and `demand_forecast.csv` |
| [03 — Optimization](notebooks/03_optimization.ipynb) | Reproduce the original seven-day service/fairness LP, myopic benchmark, shadow values and capacity sensitivity |
| [04 — Policy Evaluation](notebooks/04_policy_evaluation.ipynb) | Regenerate 17 weekly prediction origins, 13 complete policy weeks, budget contrasts, inventory diagnostics and sensitivity |

The four notebooks use the shared research implementation in
[`notebooks/research_core.py`](notebooks/research_core.py) for recovery,
model training and optimization. The explanatory exploratory diagnostics in
Notebook 02 retain their own analyses, while reusable numerical functions
are shared. **Previously generated experiment ZIPs and CSVs are not inputs.**

## Methods and original planning benchmark

**Stockout-censored demand.** The proxy estimates operating-hour demand from
pre-origin hourly sales shares on partially censored days and historical
product-weekday means when censoring is more severe. The reconstruction is
never below observed sales. The original temporal pseudo-censoring test
achieved approximately **13.8% WAPE** on artificially masked complete days;
true lost demand during historical stockouts is unobserved.

**Forecasts.** The original final-week four-week same-weekday mean achieved
approximately **26.8% WAPE** on 81 uncensored product-days. Historical
comparisons also evaluate fixed Random Forest and XGBoost specifications.
Across 17 weekly prediction origins, mean weekly WAPE on the retrospective
proxy is 33.23% for the raw-sales weekday baseline, 29.97% for the
recovered-demand weekday baseline, 27.58% for Random Forest, and 27.25%
for XGBoost. These are post-hoc model comparisons, not a new untouched holdout.

**Planning.** The seven-day LP maximizes forecast demand fulfilled, then
maximizes the minimum weekly product-level fill ratio while holding optimal
total service fixed. Its original fixed-week scenario has 408.6563 forecast
units, serves 393.6844 (96.34%), and leaves 14.9719 model-implied unmet
units. A proportional same-day (myopic) benchmark serves 387.4029 and
leaves 21.2534 unmet units. **The LP reduces unmet forecast demand by
29.6% relative to the myopic benchmark**, where the denominator is the
myopic unmet demand (21.2534). This is an *in-model comparison on the
forecast used by the optimizer*, not observed operational uplift.

**Decision evaluation.** For each forecast origin, decisions are fixed before
the target week. Subsequent observed sales and reconstructed-demand proxies
are replayed under identical hypothetical daily capacity, initial inventory
and carryover assumptions. Native forecasts may imply different purchases;
equality-constrained weekly LPs isolate allocation at common procurement.
Reports include product fairness, inventory decay, terminal inventory and
optimal-face sensitivity alongside aggregate proxy service.

## Independent reproduction

1. Download the original `train.parquet` and `eval.parquet` from
   [FreshRetailNet-LT](https://huggingface.co/datasets/Dingdong-Inc/FreshRetailNet-LT)
   into `data/raw/`, as described in [Data Setup](data/README.md).
2. Install requirements in a Python virtual environment:

   ```bash
   python3 -m venv .venv
   .venv/bin/python -m pip install -r requirements.txt
   ```

3. Run [01](notebooks/01_dataset_audit.ipynb) →
   [02](notebooks/02_demand_analysis.ipynb) →
   [03](notebooks/03_optimization.ipynb) →
   [04](notebooks/04_policy_evaluation.ipynb) in order, using the
   `notebooks/` directory as their working directory and the same environment.
4. Inspect `data/processed/policy_evaluation/SCIENTIFIC_AUDIT.json` and
   the regenerated CSVs. The public figures can be regenerated from the
   notebooks. Source Parquet and large derived files are not committed.

## Original seven-day planning diagnostics

These show the *optimization model's own forecast-demand scenario*, not
outcomes from the 13-week decision replay.

![Original modeled daily fulfillment versus myopic replenishment](figures/daily_fulfillment_comparison.png)

![Original modeled daily inventory carryover](figures/inventory_carryover.png)

![Marginal forecast-service value of daily capacity](figures/capacity_shadow_values.png)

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

See [Model Specification](docs/model_specification.md),
[Dataset Notes](docs/dataset_notes.md), and [Raw Data Setup](data/README.md)
for the mathematical formulation, exact assumptions and study provenance.
