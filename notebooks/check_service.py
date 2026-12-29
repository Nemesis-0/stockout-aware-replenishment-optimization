"""Recompute equally weighted weekly contrasts from the four public targets."""
import argparse
import csv
from datetime import date, timedelta
from math import isfinite
from pathlib import Path
from statistics import mean

TABLE = Path(__file__).resolve().parents[1] / "data" / "weekly_service.csv"
FIELDS = ("wape_gain", "two_stage", "proportional", "archived")


def run(path=TABLE):
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    weeks = [(date(2025, 4, 21) + timedelta(weeks=k)).isoformat() for k in range(13)]
    grid = [0., .3, 1., 1.5]
    if [(float(r["multiplier"]), r["week"]) for r in rows] != [(m, w) for m in grid for w in weeks]:
        raise ValueError("Expected 13 aligned weeks for each multiplier")
    print("multiplier | WAPE gain | two-stage | proportional | archived (percentage points)")
    results = {}
    for m in grid:
        block = [r for r in rows if float(r["multiplier"]) == m]
        columns = [[float(r[k]) for r in block] for k in FIELDS]
        if not all(isfinite(x) and abs(x) <= 100 for col in columns for x in col):
            raise ValueError("Invalid contrast")
        results[m] = list(map(mean, columns))
        print(m, *(f"{v:+.6f}" for v in results[m]))
        if m == 1:
            for label, col in zip(FIELDS[1:], columns[1:]):
                loo = [(sum(col) - x) / 12 for x in col]
                print(label, "positive weeks", sum(x > 0 for x in col),
                      "leave-one-week-out range", round(min(loo), 6), round(max(loo), 6))
    targets = {0: [-4.086, -3.016, -.357, -3.127], .3: [-1.043, -2.411, .137, -2.516],
               1: [3.738, -1.507, .588, -1.550], 1.5: [5.049, -1.092, .643, -1.130]}
    if any([round(v, 3) for v in results[m]] != targets[m] for m in targets):
        raise ValueError("Results differ from the archived comparison")
    return results


def summarize_run(folder):
    """Summarize a fresh execution of the four notebooks, keeping targets separate."""
    def read(name):
        with (folder / (name + ".csv")).open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    def series(rows, key, count, **criteria):
        use = [r for r in rows if all(r[k] == v for k, v in criteria.items())]
        keys = [r["origin"] for r in use]
        values = [float(r[key]) for r in use]
        if len(values) != count or len(set(keys)) != count or not all(map(isfinite, values)):
            raise ValueError("Missing, duplicate or invalid weekly observations")
        if set(keys) != {(date(2025, 7, 14) - timedelta(weeks=i)).isoformat() for i in range(count)}:
            raise ValueError("Forecast dates differ from study")
        return mean(values)

    forecasts = read("forecast_scores")
    contrasts = read("paired_contrasts")
    equal = read("equal_budget_contrasts")
    base = dict(scenario="q60_a80", outcome_type="recovered_demand_proxy")
    print("Method | proxy, uncensored, sales WAPE (%) | LP minus myopic (pp)")
    for model in ["raw_weekday4", "recovered_weekday4", "recovered_rf", "recovered_xgb"]:
        scores = [100 * series(forecasts, "wape", 17, method=model, target=t)
                  for t in ["proxy", "uncensored_only_observed_sales", "observed_sales"]]
        gap = series(contrasts, "delta_fill_pp", 13, **base, contrast="lp_fair_minus_myopic", model=model)
        print(model, *(f"{v:.4f}" for v in scores), f"{gap:+.4f}")
    print("Forecast-dependent procurement, service difference (pp)",
          series(contrasts, "delta_fill_pp", 13, **base, contrast="recovered_minus_raw_native_lp"))
    print("Change in purchases",
          series(contrasts, "delta_procurement", 13, **base, contrast="recovered_minus_raw_native_lp"))
    print("Equal purchases, service difference (pp)", series(equal, "delta_fill_pp", 13, **base))
    print("Budget share | weeks | solver | mean service change (pp)")
    for row in read("budget_summary_within_forecast"):
        if row["outcome_type"] == base["outcome_type"]:
            print(row["budget_fraction"], row["n_weeks"], row["selector"],
                  round(float(row["mean_delta_fill_pp"]), 4))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, help="Optional regenerated policy_evaluation directory")
    args = parser.parse_args()
    run()
    if args.results:
        summarize_run(args.results)
