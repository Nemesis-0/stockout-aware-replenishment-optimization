"""Post-hoc sensitivity of service comparisons to timing on the optimal face.

Run from the project root with python -B notebooks/allocation_sensitivity.py.
Only the two original Parquet inputs are needed. No target-week outcomes enter the solver.
Optionally compare --actions with a saved base_equal_budget_actions.csv.
"""
import argparse
import io
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import linprog
from scipy.sparse import csr_matrix, diags, eye, hstack, kron, vstack
import research_core as core


def proportional_tie_break(demand, capacity, retention, reference):
    """Choose a minimum-L1 schedule, conditional on the original LP optima."""
    d = np.asarray(demand, dtype=float)
    m, h = d.shape
    n = d.size
    budget = reference["budget"]
    if d.sum() <= 0 or not 0 <= retention <= 1:
        raise ValueError("Invalid reference")
    target = budget * d.ravel() / d.sum()
    # Columns: purchases, fulfilled demand, closing inventory, absolute deviations.
    identity = eye(n)
    zero = csr_matrix((n, n))
    lag = diags((np.arange(1, n) % h != 0).astype(float), -1, shape=(n, n))
    inventory = hstack([identity, -identity, retention * lag - identity, zero])
    totals = csr_matrix(np.vstack([np.repeat(row, n) for row in
                                  [[1, 0, 0, 0], [0, 1, 0, 0]]]))
    eq = vstack([inventory, totals])
    rhs = np.r_[np.zeros(n), budget, reference["planned_service"]]
    by_day = kron(np.ones((1, m)), eye(h))
    by_product = kron(eye(m), np.ones((1, h)))
    limits = vstack([
        hstack([by_day, csr_matrix((h, 3*n))]),
        hstack([csr_matrix((m, n)), -by_product, csr_matrix((m, 2*n))]),
        hstack([identity, zero, zero, -identity]),
        hstack([-identity, zero, zero, -identity]),
    ])
    caps = np.r_[np.full(h, capacity), -reference["planned_min_fill"]*d.sum(1),
                 target, -target]
    bounds = [(0, None)]*n + [(0, v) for v in d.ravel()] + [(0, None)]*(2*n)
    ans = linprog(np.r_[np.zeros(3*n), np.ones(n)], A_eq=eq, b_eq=rhs,
                  A_ub=limits, b_ub=caps, bounds=bounds, method="highs",
                  options={"primal_feasibility_tolerance": 1e-8,
                           "dual_feasibility_tolerance": 1e-8})
    if not ans.success:
        raise RuntimeError(ans.message)
    x = ans.x[:n].reshape(d.shape)
    if x.min() < -1e-7 or max(x.sum(0)) > capacity+1e-6 or abs(x.sum()-budget)>1e-6:
        raise ValueError("Infeasible purchases")
    x = np.maximum(x, 0)
    check = core.detailed_trajectory(x, d, retention)
    if (abs(check["fulfilled"] - reference["planned_service"]) > 2e-6 or
            abs(check["worst_product_fill"] - reference["planned_min_fill"]) > 2e-6):
        raise ValueError("Primary service or secondary fairness optimum changed")
    return x


def random_faces(d, capacity, ref, costs):
    """Random linear directions expose schedules, without sampling uniformly."""
    m,h = d.shape
    n = m*h
    ident = eye(n)
    lag = diags((np.arange(1,n)%h!=0).astype(float),-1,shape=(n,n))
    eq = vstack([hstack([ident,-ident,.8*lag-ident]),
                 csr_matrix(np.kron([[1,0,0],[0,1,0]],np.ones(n)))])
    ub = vstack([hstack([kron(np.ones((1,m)),eye(h)),csr_matrix((h,2*n))]),
                 hstack([csr_matrix((m,n)),-kron(eye(m),np.ones((1,h))),csr_matrix((m,n))])])
    rhs = np.r_[np.zeros(n),ref["budget"],ref["planned_service"]]
    limits = np.r_[np.full(h,capacity),-ref["planned_min_fill"]*d.sum(1)]
    bounds = [(0,None)]*n+[(0,v) for v in d.ravel()]+[(0,None)]*n
    for c in costs:
        sol = linprog(np.r_[c,np.zeros(2*n)],A_eq=eq,b_eq=rhs,A_ub=ub,
                      b_ub=limits,bounds=bounds,method="highs")
        if not sol.success:
            raise RuntimeError(sol.message)
        x = sol.x[:n].reshape(m,h)
        if x.min() < -1e-7 or x.sum(0).max()>capacity+1e-6:
            raise ValueError("Infeasible vertex")
        x = np.maximum(0.,x)
        check = core.detailed_trajectory(x,d,.8)
        if (abs(x.sum()-ref["budget"])>2e-6 or
                abs(check["fulfilled"]-ref["planned_service"])>2e-6 or
                abs(check["worst_product_fill"]-ref["planned_min_fill"])>2e-6):
            raise ValueError("Planning objective changed")
        yield x


def source_tables(raw):
    def load(part):
        path = raw / (part + ".parquet")
        try:
            import pyarrow.parquet as pq
        except ImportError:
            import duckdb
            with duckdb.connect(":memory:") as con:
                df = con.execute("SELECT * FROM read_parquet(?) WHERE store_id = 274",
                                 [str(path)]).df()
        else:
            df = pq.read_table(path, filters=[("store_id", "=", 274)]).to_pandas()
        df["dt"] = pd.to_datetime(df.dt)
        return df
    train, test = load("train"), load("eval")
    # Replicate the retrospective cohort definition in Notebook 01.
    pool = train.loc[train.product_id.isin(test.product_id)]
    g = pool.groupby("product_id")
    n = g.size()
    span = (g.dt.max() - g.dt.min()).dt.days + 1
    nonzero = pool.sale_amount.gt(0).groupby(pool.product_id).mean()
    censored = pool.stock_hour6_22_cnt.gt(0).groupby(pool.product_id).mean()
    ids = sorted(n.index[(n >= 365) & (n/span >= .90) & (nonzero >= .90)
                         & censored.between(.2, .8)])
    train, test = (core.normalize(frame, 274, ids) for frame in (train, test))
    if (len(ids), len(train), len(test)) != (25, 16904, 175):
        raise ValueError("Cohort differs from published source")
    return ids, pd.concat([train, test], ignore_index=True)


def masked_days(reference, target, lookups, risk):
    """Paired 12 vs 13-hour masks on the same complete product-days."""
    share, means = lookups
    rows = []
    for r in target.loc[target.stock_hour6_22_cnt.eq(0)].itertuples():
        key = (int(r.product_id), r.dt.weekday())
        if key not in share or key not in means:
            continue
        hours = np.array(r.hours_sale[6:22], dtype=float)
        actual = hours.sum()
        # Upper quartile within product, estimated before the forecast date.
        high = actual >= reference[key[0]]
        for start in range(4):
            for duration in (12, 13):
                seen = np.ones(16, bool)
                seen[start:start+duration] = False
                sales = hours[seen].sum()
                mass = share[key][seen].sum()
                by_share = sales/mass if mass>1e-12 else means[key]
                for rule, estimate in [("share",by_share), ("mean",means[key])]:
                    rows.append((high, duration, rule, actual, max(sales, estimate) - actual, risk[key]))
    return rows


def roundtrip(df):
    # Match the precision of the original intermediate CSVs without writing any.
    return pd.read_csv(io.StringIO(df.to_csv(index=False, float_format="%.12g")),
                       parse_dates=["dt"])


def calculate(raw, actions=None, draws=0):
    if not 0<=draws<=2000:
        raise ValueError("Use 0 to 2000 directions")
    vertices = []
    rng = np.random.default_rng(813)
    archive = None
    if actions:
        archive = pd.read_csv(actions, parse_dates=["origin","dt"])
        if len(archive) != 4550 or archive.duplicated(["origin","model","product_id","dt"]).any():
            raise ValueError("Expected two schedules for each of 13 complete weeks")
    match = []
    ids, data = source_tables(raw)
    records, fixed, errors, masks, native = [], [], [], [], []
    import scipy
    print("NumPy, SciPy, pandas",np.__version__, scipy.__version__, pd.__version__)
    for day in core.FORECAST_ORIGINS:
        dates = pd.date_range(day, periods=7)
        past = data[data.dt < day]
        test = data[data.dt.isin(dates)]
        lookups = core.fit_recovery_reference(past)
        hist = core.recover(past, lookups)
        predictions = [roundtrip(core.weekday_forecast(hist, ids, dates, field))
                       for field in ["observed_sales", "recovered_demand"]]
        theta = past.loc[past.stock_hour6_22_cnt.eq(0), ["product_id", "hours_sale"]].copy()
        theta["amount"] = theta.hours_sale.map(lambda a: sum(a[6:22]))
        risk = (past.stock_hour6_22_cnt.gt(0)
                .groupby([past.product_id,past.dt.dt.weekday]).mean().to_dict())
        masks.extend(masked_days(theta.groupby("product_id").amount.quantile(.75),
                                 test, lookups, risk))
        out = roundtrip(core.recover(test, lookups))
        for tag, pred in zip(["raw", "recovered"], predictions):
            errors.extend(core.prediction_metrics(day, tag, pred, out))
        if day not in core.FULL_ORIGINS:
            continue
        if len(out) != 175:
            raise ValueError("Incomplete policy week")
        cap = core.capacity_from_reference(roundtrip(hist), ids)[0][.60]
        mats = [p.pivot(index="product_id", columns="dt", values="forecast")
                .loc[ids, dates].to_numpy(float) for p in predictions]
        b = min(7*cap, *(d.sum() for d in mats))
        schedules, references = [], []
        for model,d in zip(["raw_weekday4","recovered_weekday4"],mats):
            opt = core.equal_budget_lp(d, cap, .8, b)
            references.append(opt)
            plans = [opt["x"], proportional_tie_break(d, cap, .8, opt)]
            if archive is not None:
                sub = archive.loc[archive.origin.eq(day) & archive.model.eq(model)]
                def saved(col):
                    return sub.pivot(index="product_id", columns="dt", values=col).loc[ids,dates].to_numpy()
                old = saved("replenishment")
                if (not np.isfinite(old).all() or old.min() < -1e-7 or
                        old.sum(0).max()>cap+1e-6 or abs(old.sum()-b)>1e-6 or
                        not np.allclose(saved("forecast"),d,rtol=0,atol=1e-7)):
                    raise ValueError("Inconsistent archive")
                old = np.maximum(old,0.)
                plans.append(old)
                match.append(np.max(np.abs(old-plans[0])))
            for plan in plans:
                r = core.detailed_trajectory(plan,d,.8)
                if (abs(r["fulfilled"]-opt["planned_service"])>2e-6 or
                        abs(r["worst_product_fill"]-opt["planned_min_fill"])>2e-6 or
                        max(abs((r["served"]+r["decay"]-plan).sum(1)+r["end_inventory"][:,-1]))>2e-6):
                    raise ValueError("Flow, service or minimum fill mismatch")
            schedules.append(plans)
        truth = core.eval_targets(out, ids, dates)
        proxy = truth["recovered_demand_proxy"]
        def replay(x, y):
            r = core.detailed_trajectory(x, y, .8)
            return np.array([r["fill_rate"], r["worst_product_fill"]])*100
        if draws:
            costs = rng.standard_normal((draws,mats[0].size))
            choices = [random_faces(d,cap,r,costs) for d,r in zip(mats,references)]
            vertices.append([(replay(x1,proxy)-replay(x0,proxy))[0]
                             for x0,x1 in zip(*choices)])
        for label, y in truth.items():
            for rule, (x0,x1) in zip(["re-solved","proportional","archived"], zip(*schedules)):
                delta, worst = replay(x1,y) - replay(x0,y)
                records.append((day.date(), label, rule, delta, worst))
        for ratio in [.6,.7,.8,.9,1.]:
            total = float(ratio*7*cap)
            sols = [core.equal_budget_lp(d,cap,.8,total) for d in mats]
            x0,x1 = [s["x"] for s in sols]
            p0,p1 = [proportional_tie_break(d,cap,.8,s) for d,s in zip(mats,sols)]
            eligible = all(total <= d.sum()+1e-8 for d in mats)
            fixed.append((ratio,eligible,(replay(x1,proxy)-replay(x0,proxy))[0],(replay(p1,proxy)-replay(p0,proxy))[0]))
        for name,d in zip(["raw","recovered"], mats):
            x = core.lp_plan(d,cap,.8)["x"]
            native.append((name,(replay(x,proxy)-replay(core.myopic_plan(d,cap),proxy))[0]))
    if len(fixed)!=65 or len(errors)!=102 or len(masks)!=1564*16:
        raise ValueError("Unexpected validation coverage")
    panel = pd.DataFrame(records,columns=["week","outcome","rule","fill_pp","worst_pp"])
    grid = pd.DataFrame(fixed,columns=["budget","eligible","fill_pp","proportional"])
    wrap = pd.DataFrame(masks,columns=["high","duration","rule","sales","error","risk"])
    wrap["abs_error"] = wrap.error.abs()
    summary = wrap.groupby(["high","duration","rule"])[["sales","abs_error","error"]].sum()
    print("WAPE by target and method")
    print(pd.DataFrame(errors).groupby(["target","method"]).wape.mean())
    print("Fixed budgets: all weeks and weeks within both forecast totals")
    print(pd.concat([grid.groupby("budget").fill_pp.mean().rename("all"),
                     grid[grid.eligible].groupby("budget").fill_pp.agg(["size","mean"])],axis=1))
    print("Proportional tie-break, all and eligible")
    print(pd.concat([grid.groupby("budget").proportional.mean().rename("all"),
                     grid[grid.eligible].groupby("budget").proportional.agg(["size","mean"])],axis=1))
    if match:
        print("Different two-stage schedules at 1e-6 tolerance:",sum(v>1e-6 for v in match))
    print("LP minus myopic fill, percentage points")
    print(pd.DataFrame(native,columns=["model","pp"]).groupby("model").pp.agg(["mean","median"]))
    print("Paired masking sensitivity: WAPE and signed error divided by sales")
    print(summary[["abs_error","error"]].div(summary.sales, axis=0))
    print("Complete days:",len(wrap)//16)
    weighted = wrap[["sales","abs_error","error"]].mul(wrap.risk,axis=0)
    weighted = weighted.groupby([wrap.high,wrap.duration,wrap.rule]).sum()
    print("Weighted by pre-origin product-weekday stockout frequency")
    print(weighted[["abs_error","error"]].div(weighted.sales,axis=0))
    if draws:
        means = np.mean(vertices,axis=0)
        print("Random-direction means: min, median, max, positive count, total")
        print(means.min(),np.median(means),means.max(),sum(means>0),draws)
    print(panel.groupby(["outcome","rule"])[["fill_pp","worst_pp"]].mean())
    table = panel[panel.outcome.eq("recovered_demand_proxy")].pivot(
        index="week",columns="rule",values="fill_pp")
    print(table)
    print("Positive weeks:",(table>0).sum().to_dict())
    return table


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw",type=Path,default=Path(__file__).resolve().parents[1]/"data/raw")
    parser.add_argument("--actions",type=Path)
    parser.add_argument("--directions", type=int, default=0)
    args = parser.parse_args()
    calculate(args.raw,args.actions,args.directions)
