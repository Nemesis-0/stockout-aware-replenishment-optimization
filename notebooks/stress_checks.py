"""Fixed-volume demand shifts and a pre-origin portfolio screen for Store 274."""
import argparse
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

import research_core as core
from allocation_sensitivity import source_tables
from demand_path import panels


def changes(truth, plans):
    if not np.isfinite(truth).all() or (truth < 0).any():
        raise ValueError("Invalid target")
    out = []
    for target, pair in zip(truth, plans):
        values = [[core.detailed_trajectory(x, target, .8)["fill_rate"] for x in model]
                  for model in pair]
        out.append(100 * (np.array(values[1]) - values[0]))
    return np.mean(out, axis=0)


def shifted(data, ids, obs, plans):
    counts = data.pivot(index="product_id", columns="dt", values="stock_hour6_22_cnt")
    hours = np.stack([counts.loc[ids, pd.date_range(d, periods=7)].to_numpy(float)
                      for d in core.FULL_ORIGINS])
    if not np.isfinite(hours).all():
        raise ValueError("Missing stockout duration")
    sales = obs[:, 0]
    uplift = np.maximum(0, obs[:, 1] - sales)
    day = np.arange(7)
    results = []
    for label, mask in [("over12", hours > 12), ("over8", hours > 8),
                        ("weekend", day >= 5), ("Mon-Wed", day < 3)]:
        for weight in (.5, 2.):
            # Normalize each week, imposing the cap before accepting a multiplier.
            # The rescaling maps continuously from zero to 1.5 times total uplift.
            relative = np.where(mask, weight, 1.)
            low, high = np.zeros((len(obs), 1, 1)), np.full((len(obs), 1, 1), 4.)
            for _ in range(55):
                mid = (low + high) / 2
                v = uplift * np.minimum(1.5, mid * relative)
                small = v.sum((1, 2), keepdims=True) < uplift.sum((1, 2), keepdims=True)
                low, high = np.where(small, mid, low), np.where(small, high, mid)
            if not np.allclose(v.sum((1, 2)), uplift.sum((1, 2)), rtol=0, atol=1e-8):
                raise ValueError("Weekly uplift changed")
            for a in (.3, 1.):
                gap = changes(sales + a * v, plans)
                results.append([label, weight, a, *gap])
    return pd.DataFrame(results, columns=["group", "weight", "share", "two_stage", "proportional"])


def early_screen(raw, ids):
    with duckdb.connect(":memory:") as db:
        pre = db.execute("SELECT product_id, dt, sale_amount, stock_hour6_22_cnt "
                         "FROM read_parquet(?) WHERE store_id=274 AND CAST(dt AS DATE) < ?",
                         [str(raw / "train.parquet"), core.FIRST.date()]).df()
        available = db.execute("SELECT product_id, dt FROM read_parquet(?) WHERE store_id=274",
                               [[str(raw / "train.parquet"), str(raw / "eval.parquet")]]).df()
    pre["dt"] = pd.to_datetime(pre.dt)
    g = pre.groupby("product_id")
    n = g.size()
    coverage = n / ((g.dt.max() - g.dt.min()).dt.days + 1)
    nonzero = pre.sale_amount.gt(0).groupby(pre.product_id).mean()
    censored = pre.stock_hour6_22_cnt.gt(0).groupby(pre.product_id).mean()
    selected = sorted(n.index[(n >= 365) & (coverage >= .90) & (nonzero >= .90)
                              & censored.between(.2, .8)])
    shared = sorted(set(selected) & set(ids))
    available["dt"] = pd.to_datetime(available.dt)
    present = available.groupby(["product_id", "dt"]).size()
    if present.max() != 1:
        raise ValueError("Duplicate product day")
    missing = []
    for start in core.FULL_ORIGINS:
        index = pd.MultiIndex.from_product([selected, pd.date_range(start, periods=7)])
        missing.append(int(present.reindex(index).isna().sum()))
    print("Early panel, overlap, missing product-days, complete weeks",
          len(selected), len(shared), sum(missing), missing.count(0))
    return shared


def run(raw):
    ids, data = source_tables(raw)
    obs, _, plans, _ = panels(raw)
    result = shifted(data, ids, obs, plans)
    print(result.round(6).to_string(index=False))
    print(result.groupby("share")[["two_stage", "proportional"]].agg(["min", "max"]))
    shared = early_screen(raw, ids)
    if not shared:
        raise ValueError("No overlap")
    subset = data.loc[data.product_id.isin(shared)]
    obs, _, plans, _ = panels(raw, cohort=(shared, subset))
    print("Overlap only, two-stage and proportional, pp", changes(obs[:, 1], plans))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, default=Path(__file__).resolve().parents[1]/"data/raw")
    run(parser.parse_args().raw)
