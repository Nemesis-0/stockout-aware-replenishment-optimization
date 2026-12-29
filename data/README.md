# Data Setup

Download `train.parquet` and `eval.parquet` from Dingdong-Inc’s [FreshRetailNet-LT](https://huggingface.co/datasets/Dingdong-Inc/FreshRetailNet-LT). The dataset is available under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The four public CSV files below summarize calculations from these inputs.

The [dataset's data directory](https://huggingface.co/datasets/Dingdong-Inc/FreshRetailNet-LT/tree/main/data) lists approximately **315 MB** for `train.parquet` and **2.01 MB** for `eval.parquet` (about **317 MB** total).

```text
data/
├── forecast_scores.csv
├── demand_path.csv
├── weekly_service.csv
├── schedule_timing.csv
├── raw/
│   ├── train.parquet
│   └── eval.parquet
└── processed/                # generated locally, ignored by Git
```

Run notebooks in numeric order, from their `notebooks/` working directory:

1. `01_dataset_audit.ipynb` creates `data/processed/study_portfolio.csv` from the full raw dataset.
2. `02_demand_analysis.ipynb` creates `recovered_demand.csv` and `demand_forecast.csv`; it also validates the recovery rule and the original forecast.
3. `03_optimization.ipynb` uses the regenerated forecasts to solve the fixed seven-day planning LP.
4. `04_policy_evaluation.ipynb` reads the original raw Parquet again, filters using the regenerated cohort, recomputes all 17 time-ordered forecasts, and simulates 13 complete policy weeks. It writes its tables and audit under `data/processed/policy_evaluation/`. The directory must be absent or empty before a run.

**Observed runtime:** In one recorded Mac run, all four notebooks completed in approximately **2 minutes** after dependencies and raw data were available. Data download and environment installation are excluded; runtime varies by hardware and software versions.

The processed CSV files, notebook checkpoints, and complete raw Parquet are not tracked in Git. The supplementary timing analysis reads the same two raw files. Its optional `--actions` argument compares a previous run with a fresh solve.

**Scientific boundary:** The study portfolio itself is selected using the full sample, including evaluation-series identifiers. Weekly recovered-demand references, forecasts, and capacity calibration are restricted to data available before their respective decision origins. This is retrospective within-cohort evaluation, not prospective selection of the entire study population.

## Archived forecast errors

[forecast_scores.csv](forecast_scores.csv) retains the forecast origin, method, evaluation target and weekly WAPE from the original 17-origin evaluation. Each row summarizes a week across products. WAPE is stored as a fraction. The script `notebooks/check_service.py` reports the arithmetic mean across weeks as a percentage. A new run writes a separate score table under `processed/policy_evaluation/`.

The archived table includes neither individual sales nor forecasts by product.

## Replaying the original timing comparison

`schedule_timing.csv` stores normalized order quantities derived from FreshRetailNet-LT, one row per week, forecast and product (13 × 2 × 25). Rank is the one-based position in the cohort sorted by product ID. Columns 1 through 7 for each rule start on the date in `week`. The archived columns retain the order quantities from the original equal-purchase solution. The proportional columns retain the subsequent timing comparison. The file contains no transactions or observed sales.

Run `python3 -B notebooks/replay_timing.py` from the repository root with the two Parquet files in `data/raw/`. The script derives forecasts, capacities and evaluation targets from the inputs and compares both stored schedules with the planning optima. It checks all 52 weekly contrasts and both service curves across 1,501 demand scenarios. The fresh two-stage solution can differ from the original. The optional full action export below is only for comparing other runs in `demand_path.py` and `allocation_sensitivity.py`.

## Derived service contrasts

[weekly_service.csv](weekly_service.csv) reports weekly changes in forecast error and simulated service. Each weekly contrast uses 25 products at Store 274. The calculation in `notebooks/demand_path.py` holds purchases fixed and scores the schedules under four demand scenarios. A fresh LP solve can return a different optimal schedule. The archived column uses the original actions.

[demand_path.csv](demand_path.csv) contains the same contrasts averaged at 1,501 multipliers from 0 through 1.5. Only the WAPE comparison has both a 17-origin and a 13-origin column. The three service differences always use the same 13 complete weeks. Both files derive from the two input extracts and the archived schedules.

The input SHA-256 digests for this run were

- `train.parquet` · `e744c537ed16a8254c50f8456de7c5614866d4d8b6787e3cc3b67be02ea2f1e3`
- `eval.parquet` · `370ca7f995d2a059744e1659eb681e60db694bec2f80a84252426afdd2b6d626`
- Optional `base_equal_budget_actions.csv` · `d59625df82cee194b928c2e9884b81f5f0a73c0a21c059c9218eec0043c15d14`
