"""Vary only the evaluation target, holding forecasts, budgets and schedules fixed."""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from allocation_sensitivity import proportional_tie_break, roundtrip, source_tables
import research_core as core


def panels(raw, actions=None, *, with_limits=False, cohort=None):
    limits = []
    ids, data = source_tables(raw) if cohort is None else cohort
    archive = None
    if actions:
        archive = pd.read_csv(actions, parse_dates=["origin", "dt"])
        if (len(archive) != 4550 or archive.duplicated(
                ["origin", "model", "product_id", "dt"]).any()):
            raise ValueError("Expected two complete schedules for 13 weeks")
    plans, observations, forecasts, forecast_only = [], [], [], []
    for day in core.FORECAST_ORIGINS:
        dates = pd.date_range(day, periods=7)
        past = data[data.dt < day]
        lookup = core.fit_recovery_reference(past)
        hist = core.recover(past, lookup)
        fields = ("observed_sales", "recovered_demand")
        preds = [roundtrip(core.weekday_forecast(hist, ids, dates, v)) for v in fields]
        out = roundtrip(core.recover(data[data.dt.isin(dates)], lookup))
        joined = out
        for p, col in zip(preds, ("sales_fc", "proxy_fc")):
            joined = joined.merge(p.rename(columns={"forecast": col})[
                ["dt", "product_id", col]], on=["dt", "product_id"], validate="1:1")
        if len(joined) != len(out) or len(joined) == 0:
            raise ValueError("Forecast alignment failed")
        forecast_only.append(joined[[*fields, "sales_fc", "proxy_fc"]].to_numpy(float).T)
        if day not in core.FULL_ORIGINS:
            continue
        def matrix(df, column):
            return df.pivot(index="product_id", columns="dt", values=column).loc[
                ids, dates].to_numpy(dtype=float)
        raw_fc, rec_fc = (matrix(p, "forecast") for p in preds)
        cap = core.capacity_from_reference(roundtrip(hist), ids)[0][.60]
        budget = min(7*cap, raw_fc.sum(), rec_fc.sum())
        limits.append((cap, budget))
        week = []
        for model, d in zip(("raw_weekday4", "recovered_weekday4"), (raw_fc, rec_fc)):
            sol = core.equal_budget_lp(d, cap, .8, budget)
            xs = [sol["x"], proportional_tie_break(d, cap, .8, sol)]
            if archive is not None:
                sub = archive.loc[archive.origin.eq(day) & archive.model.eq(model)]
                if (len(sub) != len(ids)*7 or not np.allclose(matrix(sub, "forecast"), d, atol=1e-7,
                                                        rtol=0)):
                    raise ValueError("Unmatched saved forecasts")
                xs.append(matrix(sub, "replenishment"))
            for x in xs:
                if (not np.isfinite(x).all() or x.min() < -1e-7 or
                        x.sum(0).max() > cap+1e-6 or abs(x.sum()-budget) > 2e-6):
                    raise ValueError("Infeasible purchases")
                x[x < 0] = 0.
                sim = core.detailed_trajectory(x, d, .8)
                if (abs(sim["fulfilled"]-sol["planned_service"]) > 2e-6 or
                        abs(sim["worst_product_fill"]-sol["planned_min_fill"]) > 2e-6):
                    raise ValueError("Schedule outside planning optima")
            week.append(xs)
        plans.append(week)
        forecasts.append([raw_fc, rec_fc])
        observations.append([matrix(out, k) for k in fields])
    if (len(forecast_only), len(plans)) != (17, 13):
        raise ValueError("Unexpected origin count")
    result = tuple(map(np.asarray, (observations, forecasts, plans))) + (forecast_only,)
    return result + (limits,) if with_limits else result


def path(obs, forecasts, plans, all_origins, grid):
    # A row for each multiplier. Forecast loss and service both favor recovery when positive.
    sales = obs[:, 0]
    uplift = obs[:, 1] - sales
    if (not np.isfinite(obs).all() or sales.min() < 0 or uplift.min() < -1e-8 or
            sales.sum((1, 2)).min() <= 0):
        raise ValueError("Invalid target path")
    columns = ["re_solved", "proportional", "archived"][:plans.shape[2]]
    def batch(a):
        target = sales + a[:, None, None, None]*uplift
        total = target.sum((2, 3))
        loss = np.abs(target[:, :, None] - forecasts).sum((3, 4))
        gain = (loss[:, :, 0] - loss[:, :, 1])/total
        # Dimensions after broadcasting: multiplier, week, forecast, rule, product.
        inventory = filled = 0.
        for t in range(7):
            offered = .8*inventory + plans[..., t]
            served = np.minimum(offered, target[:, :, None, None, :, t])
            inventory = offered - served
            filled = filled + served.sum(-1)
        service = (filled[:, :, 1] - filled[:, :, 0])/total[..., None]
        return np.concatenate([gain[:, :, None], service], axis=2)*100
    scores = np.concatenate([batch(g) for g in np.array_split(grid, 1+len(grid)//64)])
    wider = []
    for lo, hi, p, q in all_origins:
        y = lo + grid[:, None]*(hi-lo)
        wider.append(100*(np.abs(y-p)-np.abs(y-q)).sum(1)/y.sum(1))
    table = pd.DataFrame(scores.mean(1), columns=["WAPE_13"]+columns)
    table.insert(0, "WAPE_17", np.mean(wider, axis=0))
    table.index = grid
    if not np.isfinite(table.to_numpy()).all():
        raise ValueError("Nonfinite summaries")
    return table, scores


def brackets(grid, v):
    return [(round(float(grid[i]), 6), round(float(grid[i+1]), 6))
            for i in np.flatnonzero(v[1:]*v[:-1] < 0)] + [
                (float(grid[i]), float(grid[i])) for i in np.flatnonzero(v == 0)]


def product_orders(obs, forecasts, plans, limits, draws, seed=452):
    """Change the solver row order, holding both inputs and the target fixed."""
    if len(limits) != 13 or forecasts.shape != (13, 2, 25, 7):
        raise ValueError("Unexpected policy panel")
    rng = np.random.default_rng(seed)
    out = np.empty((draws, 2))
    for i in range(draws):
        perm = rng.permutation(25)
        undo = np.argsort(perm)
        weekly = []
        for w, (capacity, budget) in enumerate(limits):
            scores = np.empty((2, 2))
            for m, d in enumerate(forecasts[w]):
                ref = core.equal_budget_lp(d[perm], capacity, .8, budget)
                prop = proportional_tie_break(d[perm], capacity, .8, ref)
                target = budget * d / d.sum()
                old_distance = np.abs(plans[w, m, 1] - target).sum()
                if abs(np.abs(prop[undo] - target).sum() - old_distance) > 2e-5:
                    raise ValueError("Proportional distance changed")
                expected = core.detailed_trajectory(plans[w, m, 0], d, .8)
                for j, x in enumerate((ref["x"][undo], prop[undo])):
                    if (not np.isfinite(x).all() or x.min() < -1e-7 or
                            abs(x.sum()-budget) > 2e-6 or x.sum(0).max() > capacity+2e-6):
                        raise ValueError("Infeasible purchases")
                    check = core.detailed_trajectory(x, d, .8)
                    for key in ("fulfilled", "worst_product_fill"):
                        if not np.isclose(check[key], expected[key], atol=3e-6, rtol=0):
                            raise ValueError("Planning optimum changed")
                    scores[m, j] = core.detailed_trajectory(x, obs[w, 1], .8)["fill_rate"]
            weekly.append(100*(scores[1]-scores[0]))
        out[i] = np.mean(weekly, axis=0)
    if not np.isfinite(out).all():
        raise ValueError("Non-finite trial mean")
    print("Seed", seed, "permutations", draws, "equal weekly purchases")
    for name, column in zip(("Two-stage", "Proportional"), out.T):
        print(name, "pp, min and max", column.min(), column.max(),
              "positive means", int((column>0).sum()))
    return out


def run(raw, actions=None, orders=0):
    if not 0 <= orders <= 1000:
        raise ValueError('Use 0 to 1000 permutations')
    *inputs, limits = panels(raw, actions, with_limits=True)
    obs, forecasts, plans, _ = inputs
    grid = np.arange(1501)/1000.
    table, scores = path(*inputs, grid)
    # Independent cell-by-cell replay at four points on the demand path.
    for i in [0, 300, 1000, 1500]:
        for w, (lo, hi) in enumerate(obs):
            y = lo + grid[i]*(hi-lo)
            loss = np.abs(forecasts[w]-y).sum((1, 2))/y.sum()
            check = [100*(loss[0]-loss[1])]
            for pair in plans[w].transpose(1, 0, 2, 3):
                a, b = [core.detailed_trajectory(x, y, .8)["fill_rate"] for x in pair]
                check.append(100*(b-a))
            if not np.allclose(check, scores[i, w], atol=1e-8, rtol=0):
                raise ValueError("Replay disagrees with inventory accounting")
    print("WAPE = raw minus recovered. Service = recovered minus raw. All in points.")
    print(table.iloc[[0, 250, 300, 500, 750, 1000, 1250, 1500]].round(6).to_string())
    volume = obs.sum((2, 3))
    # Fulfillment of a fixed plan increases by 0 to the additional demand.
    # For a fill-rate difference the quotient rule gives at most 2*U/S per week.
    max_gap = 100*np.mean(2*(volume[:, 1]-volume[:, 0])/volume[:, 0])*.0005
    print("Maximum movement from nearest grid point for service (pp)", max_gap)
    for j, col in enumerate(table):
        v = table[col].to_numpy()
        print(col, "min/max and sign changes on grid", v.min(), v.max(), brackets(grid, v))
        if j >= 2:
            ambiguous = grid[np.abs(v) <= max_gap+1e-8]
            if len(ambiguous):
                print("Grid centers where the bound leaves sign open", ambiguous.min(), ambiguous.max())
            loo = (v[:, None]*13-scores[:, :, j-1])/12
            roots = [brackets(grid, r) for r in loo.T]
            print("Leave-one-week-out at 1", loo[1000].min(), loo[1000].max(),
                  "crossings", roots)
    if orders:
        product_orders(obs, forecasts, plans, limits, orders)
    return table, scores


def weekly(scores):
    """Mean loss and service contrasts are equally weighted over 13 weeks."""
    names = ["wape_gain", "two_stage", "proportional", "archived"][:scores.shape[2]]
    chunks = []
    for i in (0, 300, 1000, 1500):
        frame = pd.DataFrame(scores[i], columns=names)
        frame.insert(0, "week", [d.date().isoformat() for d in core.FULL_ORIGINS])
        frame.insert(0, "multiplier", i / 1000)
        chunks.append(frame)
    return pd.concat(chunks, ignore_index=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, default=Path(__file__).resolve().parents[1]/"data/raw")
    parser.add_argument("--actions", type=Path, help="Optional prior base_equal_budget_actions.csv")
    parser.add_argument("--orders", type=int, default=0, help="Product-order permutations, seed 452")
    parser.add_argument("--weekly", action="store_true", help="Print weekly contrasts as CSV")
    parser.add_argument("--grid", action="store_true", help="Print the full path as CSV")
    opts = parser.parse_args()
    table, scores = run(opts.raw, opts.actions, opts.orders)
    if opts.weekly:
        print(weekly(scores).to_csv(index=False, float_format="%.9f"))
    if opts.grid:
        print(table.rename_axis("multiplier").to_csv(float_format="%.9f"))
