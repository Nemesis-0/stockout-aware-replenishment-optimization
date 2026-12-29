# Data Setup

Download the original [FreshRetailNet-LT](https://huggingface.co/datasets/Dingdong-Inc/FreshRetailNet-LT) `train.parquet` and `eval.parquet` files. These are inputs to the complete study, not generated research outputs.

The [dataset's data directory](https://huggingface.co/datasets/Dingdong-Inc/FreshRetailNet-LT/tree/main/data) lists approximately **315 MB** for `train.parquet` and **2.01 MB** for `eval.parquet` (about **317 MB** total).
The dataset is published by **Dingdong-Inc** under **CC BY 4.0**; see its [dataset card](https://huggingface.co/datasets/Dingdong-Inc/FreshRetailNet-LT) for attribution and license terms.

```text
data/
├── raw/
│   ├── train.parquet
│   └── eval.parquet
└── processed/                # generated locally, ignored by Git
```

Run notebooks in numeric order, from their `notebooks/` working directory:

1. `01_dataset_audit.ipynb` creates `data/processed/study_portfolio.csv` from the full raw dataset.
2. `02_demand_analysis.ipynb` creates `recovered_demand.csv` and `demand_forecast.csv`; it also validates the recovery rule and the original forecast.
3. `03_optimization.ipynb` uses the regenerated forecasts to solve the fixed seven-day planning LP.
4. `04_policy_evaluation.ipynb` reads the original raw Parquet again, filters using the regenerated cohort, recomputes all 17 time-ordered forecasts, and simulates 13 complete policy weeks. It writes its tables and audit under `data/processed/policy_evaluation/`.

**Observed runtime:** In one recorded Mac run, all four notebooks completed in approximately **2 minutes** after dependencies and raw data were available. Data download and environment installation are excluded; runtime varies by hardware and software versions.

The processed CSV files, notebook checkpoints, and complete raw Parquet are not tracked in Git. The supplementary timing analysis reads the same two raw files. Its optional `--actions` argument compares a previous run with a fresh solve.

**Scientific boundary:** The study portfolio itself is selected using the full sample, including evaluation-series identifiers. Weekly recovered-demand references, forecasts, and capacity calibration are restricted to data available before their respective decision origins. This is retrospective within-cohort evaluation, not prospective selection of the entire study population.
