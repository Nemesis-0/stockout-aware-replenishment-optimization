"""Replay both saved timing rules using the public FreshRetailNet-LT inputs."""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

import demand_path
import research_core as core

DATA = Path(__file__).resolve().parents[1] / "data"
WEEKS = [d.date().isoformat() for d in core.FULL_ORIGINS]
RULES = ("archived", "proportional")


def match(x, y, label, tol=2e-6):
    if np.shape(x) != np.shape(y) or not np.allclose(x, y, atol=tol, rtol=0):
        raise ValueError(label)


def load_orders(file):
    keys = ["week", "forecast", "rank"]
    idx = pd.MultiIndex.from_product(
        [WEEKS, ("sales", "reconstructed"), range(1, 26)], names=keys)
    df = pd.read_csv(file).set_index(keys, verify_integrity=True)
    cols = [f"{r}_{i}" for r in RULES for i in range(1, 8)]
    if len(df) != len(idx) or not idx.isin(df.index).all() or list(df) != cols:
        raise ValueError("Expected 13 weeks, two forecasts and 25 products per forecast")
    orders = df.loc[idx, cols].to_numpy(float)
    if not np.isfinite(orders).all() or orders.min() < 0:
        raise ValueError("Invalid order quantity")
    return orders.reshape(13, 2, 25, 2, 7).swapaxes(2, 3)


def check_plans(saved, forecasts, fresh, limits):
    cap, budget = np.asarray(limits).T
    match(forecasts[:, 0].sum((1, 2)), budget, "Sales totals")
    if np.any(forecasts[:, 1].sum((1, 2)) <= budget):
        raise ValueError("Expected a shortfall under reconstructed forecasts")
    if np.any(saved.sum(-2) > cap[:, None, None, None] + 2e-6):
        raise ValueError("Daily capacity exceeded")
    match(saved.sum((-1, -2)), np.broadcast_to(budget[:, None, None], (13, 2, 2)),
          "Weekly budget")
    for w, pair in enumerate(forecasts):
        for m, forecast in enumerate(pair):
            ref = core.detailed_trajectory(fresh[w, m, 0], forecast, .8)
            for order in saved[w, m]:
                metrics = core.detailed_trajectory(order, forecast, .8)
                for key in ("fulfilled", "worst_product_fill"):
                    match(metrics[key], ref[key], f"{WEEKS[w]}: {key}")
            target = budget[w] * forecast / forecast.sum()
            match(np.abs(saved[w, m, 1] - target).sum(),
                  np.abs(fresh[w, m, 1] - target).sum(), "Proportional L1 distance", 2e-5)
    match(saved[:, 1, 0].sum(-1), saved[:, 1, 1].sum(-1), "Reconstructed product totals")
    changed = np.abs(saved[:, :, 0] - saved[:, :, 1]).max((2, 3)) > 2e-6
    over = forecasts[:, 0].sum(1).max(1) > cap + 2e-6
    if (not changed[:, 1].all() or not np.array_equal(changed[:, 0], over)
            or not np.array_equal(over, np.arange(13) >= 9)):
        raise ValueError("Unexpected weeks with timing changes")
    print("Weeks with timing changes (sales, reconstructed):", *changed.sum(0))


def replay(raw):
    saved = load_orders(DATA / "schedule_timing.csv")
    obs, fc, fresh, extra, limits = demand_path.panels(raw, with_limits=True)
    check_plans(saved, fc, fresh, limits)
    # demand_path expects a fresh solve, a proportional schedule, then the archive.
    plans = np.concatenate([fresh[:, :, :1], saved[:, :, ::-1]], axis=2)
    grid = np.arange(1501) / 1000
    curve, scores = demand_path.path(obs, fc, plans, extra, grid)
    old = pd.read_csv(DATA / "demand_path.csv").set_index("multiplier", verify_integrity=True)
    match(old.index, grid, "Demand grid")
    match(curve[list(RULES)], old[list(RULES)], "Service curves", 1e-7)
    weekly = pd.read_csv(DATA / "weekly_service.csv").set_index(
        ["multiplier", "week"], verify_integrity=True)
    replayed = demand_path.weekly(scores).set_index(["multiplier", "week"])
    if len(weekly) != len(replayed):
        raise ValueError("Weekly panel size")
    match(replayed[list(RULES)], weekly.loc[replayed.index, list(RULES)], "Weekly fill", 1e-7)
    print("Both schedules match all 52 weekly comparisons and 1,501 grid points.")
    rates = np.empty((13, 2, 2))
    for w, m, r in np.ndindex(rates.shape):
        rates[w, m, r] = 100 * core.detailed_trajectory(
            saved[w, m, r], obs[w, 1], .8)["fill_rate"]
    out = pd.DataFrame(rates.mean(0), index=["Sales", "Reconstructed"], columns=RULES)
    out.loc["Difference (pp)"] = out.loc["Reconstructed"] - out.loc["Sales"]
    match(out.loc["Difference (pp)"].to_numpy(), curve.loc[1., list(RULES)].to_numpy(),
          "Mean proxy fill difference")
    out["change (pp)"] = out.proportional - out.archived
    print("Mean weekly fill (%) on reconstructed demand")
    print(out.round(6).to_string())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, default=DATA / "raw")
    replay(parser.parse_args().raw)
