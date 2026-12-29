"""Demand recovery, forecasting, replenishment, and retrospective evaluation.

All models use source data available before the relevant forecast origin.
Retailer counterfactual demand, true inventory, and acquisition costs are not
observed. The evaluation is a scenario-based retrospective simulation.
"""
from __future__ import annotations
import hashlib
import json
import subprocess
import time
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.optimize import linprog
from scipy.sparse import lil_matrix, vstack, hstack, csr_matrix

BASE_CAPACITY = 56.867736

BASE_ALPHA = 0.8

# The final 13 of the 17 forecast origins have complete policy weeks.

FIRST=pd.Timestamp('2025-03-24')
FORECAST_ORIGINS=[FIRST+pd.Timedelta(days=7*i) for i in range(17)]
FULL_ORIGINS=FORECAST_ORIGINS[4:]
CAP_Q=(.50,.60,.75,.90)
ALPHAS=(.60,.80,1.00)
MODELS=('raw_weekday4','recovered_weekday4','recovered_rf','recovered_xgb')
TARGETS=('observed_sales_lower_bound','recovered_demand_proxy','proxy_uplift_150pct')

FEATURES = ['product_id','weekday','lag1','lag2','lag7','lag14','mean7','mean28']

CAT = ['product_id','weekday']

NUM = ['lag1','lag2','lag7','lag14','mean7','mean28']

def fit_recovery_reference(df):
    """Reference-fitted hourly-share rule from original 02_demand_analysis.

    Fits strictly on rows earlier than each decision origin.
    """
    ref = df.copy()
    ref['weekday'] = ref['dt'].dt.day_of_week
    unc = ref[ref.stock_hour6_22_cnt.eq(0)]
    hour_rows = []
    for r in unc.itertuples(index=False):
        vals = np.asarray(r.hours_sale, dtype=float)
        for h in range(6,22):
            hour_rows.append((int(r.product_id), int(r.weekday), h, float(vals[h])))
    hourly = pd.DataFrame(hour_rows, columns=['product_id','weekday','hour','hourly_sales'])
    if hourly.empty: raise ValueError('No pre-origin uncensored reference')
    p = hourly.groupby(['product_id','weekday','hour'],as_index=False)['hourly_sales'].sum()
    totals = p.groupby(['product_id','weekday'])['hourly_sales'].transform('sum')
    p['share'] = np.divide(p['hourly_sales'], totals, out=np.zeros(len(p)), where=totals.gt(0))
    share = {(int(pid),int(w)):g.sort_values('hour')['share'].to_numpy(float) for (pid,w),g in p.groupby(['product_id','weekday'])}
    mean = {}
    for (pid,w),g in unc.groupby(['product_id','weekday']):
        mean[(int(pid),int(w))] = float(np.mean([np.asarray(a,dtype=float)[6:22].sum() for a in g.hours_sale]))
    return share,mean


def recover(df, lookups):
    """The original hybrid 1-12-hour share, >12-hour historical-mean rule."""
    share,mean = lookups
    records=[]
    for r in df.itertuples(index=False):
        pid=int(r.product_id); day=pd.Timestamp(r.dt); w=day.day_of_week
        sale=np.asarray(r.hours_sale,dtype=float);stock=np.asarray(r.hours_stock_status,dtype=int)
        if len(sale)!=24 or len(stock)!=24: raise ValueError('Expected 24 hourly values')
        operating=sale[6:22]; masked=stock[6:22]!=0
        n=int(masked.sum()); obs=float(operating.sum()); other=float(sale[:6].sum()+sale[22:].sum())
        key=(pid,w)
        if n==0: estimated=obs
        elif n<=12:
            prof=share.get(key)
            if prof is None: raise ValueError(f'Pre-origin recovery reference missing for {key}')
            available=~masked
            fraction=float(prof[available].sum())
            if fraction>1e-12: estimated=max(obs,float(operating[available].sum())/fraction)
            else:
                if key not in mean: raise ValueError(f'Missing historical mean for {key}')
                estimated=max(obs,mean[key])
        else:
            if key not in mean: raise ValueError(f'Missing historical mean for {key}')
            estimated=max(obs,mean[key])
        rec=float(other+estimated)
        if rec+1e-9<float(r.sale_amount): raise AssertionError('Recovery below observed sale')
        records.append((pid,day,float(r.sale_amount),n,rec))
    return pd.DataFrame(records,columns=['product_id','dt','observed_sales','stockout_hours','recovered_demand'])


def weekday_forecast(history, product_ids, dates, col):
    h=history[['product_id','dt',col]].copy();h['weekday']=h.dt.dt.day_of_week
    rows=[]
    for pid in product_ids:
        for dt in dates:
            d=h[(h.product_id==pid)&(h.weekday==dt.day_of_week)&h.dt.lt(dt)].sort_values('dt')
            if len(d)<4: raise ValueError(f'Not enough past same-weekday values for {pid} on {dt}')
            vals=d[col].to_numpy(float)
            rows.append((int(pid),pd.Timestamp(dt),float(vals[-4:].mean())))
    return pd.DataFrame(rows,columns=['product_id','dt','forecast'])


def make_feature_frame(history, name='recovered_demand'):
    base=history[['product_id','dt',name]].rename(columns={name:'recovered_demand'}).copy()
    parts=[]
    for pid,g in base.groupby('product_id'):
        g=g.sort_values('dt').drop_duplicates('dt',keep='last')
        dates=pd.date_range(g.dt.min(),g.dt.max(),freq='D')
        p=pd.DataFrame({'dt':dates,'product_id':int(pid)}).merge(g,on=['product_id','dt'],how='left')
        v=p.recovered_demand
        for k in (1,2,7,14):p[f'lag{k}']=v.shift(k)
        p['mean7']=v.shift(1).rolling(7,min_periods=3).mean()
        p['mean28']=v.shift(1).rolling(28,min_periods=7).mean()
        p['weekday']=p.dt.dt.day_of_week
        parts.append(p)
    return pd.concat(parts,ignore_index=True)


def tree_forecast(history, product_ids, dates, kind):
    from sklearn.compose import ColumnTransformer
    from sklearn.impute import SimpleImputer
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder
    from sklearn.ensemble import RandomForestRegressor
    if kind=='rf':estimator=RandomForestRegressor(n_estimators=300,min_samples_leaf=5,max_features=0.8,random_state=432,n_jobs=-1)
    elif kind=='xgb':
        from xgboost import XGBRegressor
        estimator=XGBRegressor(n_estimators=300,learning_rate=.03,max_depth=4,min_child_weight=5,subsample=.8,colsample_bytree=.8,reg_lambda=1.,objective='reg:squarederror',random_state=432,n_jobs=-1)
    else:raise ValueError(kind)
    f=make_feature_frame(history)
    train=f[f.recovered_demand.notna()].copy()
    prep=ColumnTransformer([('categorical',OneHotEncoder(handle_unknown='ignore'),CAT),('numeric',Pipeline([('imputer',SimpleImputer(strategy='median'))]),NUM)])
    model=Pipeline([('preprocessor',prep),('regressor',estimator)])
    model.fit(train[FEATURES],train.recovered_demand)
    working=history[['product_id','dt','recovered_demand']].copy()
    pred=[]
    for dt in dates:
        shell=pd.DataFrame({'product_id':product_ids,'dt':pd.Timestamp(dt),'recovered_demand':np.nan})
        frame=make_feature_frame(pd.concat([working,shell],ignore_index=True))
        now=frame[frame.dt.eq(dt)&frame.product_id.isin(product_ids)].sort_values('product_id')
        if len(now)!=len(product_ids):raise AssertionError('Missing current prediction shell')
        values=np.maximum(model.predict(now[FEATURES]).astype(float),0)
        next_rows=now[['product_id','dt']].copy();next_rows['recovered_demand']=values
        working=pd.concat([working,next_rows],ignore_index=True)
        pred.append(next_rows.rename(columns={'recovered_demand':'forecast'}))
    return pd.concat(pred,ignore_index=True)


def demand_matrix(forecast, products, dates):
    m=forecast.pivot(index='product_id',columns='dt',values='forecast').reindex(index=products,columns=dates)
    if m.isna().any().any() or len(forecast)!=len(products)*len(dates):raise ValueError('Incomplete prediction matrix')
    a=m.to_numpy(float)
    if not np.isfinite(a).all() or (a<0).any():raise ValueError('Invalid forecast')
    return a


def lp_plan(demand, capacity=BASE_CAPACITY, alpha=BASE_ALPHA, fairness=True):
    """Model specification: x service inventory; then max-min weekly fill at optimal service.

    Sparse HiGHS solve; one seven-day open-loop plan, no future outcome access.
    """
    if demand.ndim!=2:raise ValueError('2d demand required')
    n,t=demand.shape;size=n*t;nv=3*size
    cap_vec=np.asarray(capacity,dtype=float)
    if cap_vec.ndim==0:cap_vec=np.full(t,float(cap_vec))
    if cap_vec.shape!=(t,) or not np.isfinite(cap_vec).all() or (cap_vec<0).any():
        raise ValueError('Capacity must be a nonnegative daily vector or scalar')
    ceq=lil_matrix((size,nv),dtype=float)
    for i in range(n):
        for day in range(t):
            j=i*t+day
            ceq[j,j]=1;ceq[j,size+j]=-1;ceq[j,2*size+j]=-1
            if day>0:ceq[j,2*size+j-1]=alpha
    cap=lil_matrix((t,nv),dtype=float)
    for day in range(t):
        for i in range(n):cap[day,i*t+day]=1
    ub=[(0,None)]*size+[(0,float(v)) for v in demand.ravel()]+[(0,None)]*size
    objective=np.zeros(nv);objective[size:2*size]=-1
    r=linprog(objective,A_ub=cap.tocsr(),b_ub=cap_vec,A_eq=ceq.tocsr(),b_eq=np.zeros(size),bounds=ub,method='highs')
    if not r.success:raise RuntimeError(f'Stage1 LP: {r.message}')
    optimal=-r.fun
    if fairness:
        fairness_rows=lil_matrix((n,nv+1),dtype=float)
        weekly=demand.sum(axis=1)
        for i in range(n):
            for day in range(t):fairness_rows[i,size+i*t+day]=-1
            fairness_rows[i,nv]=weekly[i]
        stage2_obj=np.zeros(nv+1);stage2_obj[-1]=-1
        eq2=vstack([hstack([ceq.tocsr(),csr_matrix((size,1))]),
                    csr_matrix(np.r_[np.zeros(size),np.ones(size),np.zeros(size),0].reshape(1,-1))],format='csr')
        ub2=vstack([hstack([cap.tocsr(),csr_matrix((t,1))]),fairness_rows.tocsr()],format='csr')
        r2=linprog(stage2_obj,A_ub=ub2,b_ub=np.r_[cap_vec,np.zeros(n)],A_eq=eq2,b_eq=np.r_[np.zeros(size),optimal],bounds=ub+[(0,1)],method='highs')
        if not r2.success:raise RuntimeError(f'Stage2 LP: {r2.message}')
        x=r2.x[:size].reshape(n,t);s=r2.x[size:2*size].reshape(n,t)
        z=float(r2.x[-1])
    else:
        x=r.x[:size].reshape(n,t);s=r.x[size:2*size].reshape(n,t);z=None
    if np.min(x)<-1e-7 or np.max(x.sum(axis=0)-cap_vec)>1e-6:raise AssertionError('LP replenishment violates capacity')
    if not np.isclose(s.sum(),optimal,atol=2e-5):raise AssertionError('Stage2 service mismatch')
    return {'x':np.maximum(x,0),'planned_fulfillment':s,'planned_service':float(optimal),'min_fill':z,
            'stage1_x':np.maximum(r.x[:size].reshape(n,t),0.),
            'stage1_fulfillment':r.x[size:2*size].reshape(n,t),
            'capacity_shadow_values':(-r.ineqlin.marginals).copy()}


def myopic_plan(demand,capacity=BASE_CAPACITY):
    x=np.zeros_like(demand,dtype=float)
    for day in range(demand.shape[1]):
        total=demand[:,day].sum()
        if total>0:x[:,day]=demand[:,day]*min(1,capacity/total)
    return x


def equal_plan(demand,capacity=BASE_CAPACITY):
    return np.full_like(demand,capacity/demand.shape[0],dtype=float)


def simulate(x,actual,alpha=BASE_ALPHA):
    """Freeze replenishment x; fill only with evaluation demand observed after the decision.
    No procurement cost/profit claim. Returned waste is decay under scenario alpha.
    """
    if x.shape!=actual.shape:raise ValueError('shape mismatch')
    if np.any(x< -1e-7) or np.any(actual< -1e-7):raise ValueError('negative units')
    stock=np.zeros(x.shape[0],float);served=np.zeros_like(x,float);inv=np.zeros_like(x,float);decayed=np.zeros_like(x,float)
    for day in range(x.shape[1]):
        if day>0:
            decayed[:,day]=(1-alpha)*stock
            stock=alpha*stock
        available=stock+x[:,day]
        served[:,day]=np.minimum(available,actual[:,day]);stock=np.maximum(available-served[:,day],0)
        inv[:,day]=stock
    return {'fulfilled':float(served.sum()),'demand':float(actual.sum()),'unmet':float(np.maximum(actual-served,0).sum()),'fill_rate':float(served.sum()/actual.sum()) if actual.sum()>0 else np.nan,'decayed':float(decayed.sum()),'terminal_inventory':float(stock.sum()),'daily_fulfilled':served,'inventory':inv}


def evaluation_demand(target, products, dates, kind, uplift_mult=1):
    matrix=target.pivot(index='product_id',columns='dt',values=kind).reindex(index=products,columns=dates)
    if matrix.isna().any().any():raise ValueError('Target incomplete')
    a=matrix.to_numpy(float)
    if kind=='recovered_demand' and uplift_mult!=1:
        obs=target.pivot(index='product_id',columns='dt',values='observed_sales').reindex(index=products,columns=dates).to_numpy(float)
        a=obs+(a-obs)*uplift_mult
    if (a<0).any():raise ValueError('Negative target demand')
    return a


def read_parquet(path):
    try: return pd.read_parquet(path)
    except ImportError:
        try:
            import duckdb
            return duckdb.query('SELECT * FROM read_parquet(?)',params=[str(path)]).df()
        except Exception:
            import duckdb
            con=duckdb.connect(':memory:')
            return con.execute('SELECT * FROM read_parquet(?)',[str(path)]).df()


def normalize(raw,store,ids):
    need={'store_id','product_id','dt','sale_amount','hours_sale','hours_stock_status','stock_hour6_22_cnt'}
    if not need.issubset(raw.columns):raise ValueError(f'Missing source columns: {sorted(need-set(raw.columns))}')
    df=raw.loc[raw.store_id.eq(store)&raw.product_id.isin(ids)].copy()
    df['dt']=pd.to_datetime(df.dt).dt.normalize()
    if df.duplicated(['product_id','dt']).any():raise ValueError('Duplicate product/day records')
    if df[sorted(['sale_amount','stock_hour6_22_cnt'])].isna().any().any():raise ValueError('Null target fields')
    if (df.sale_amount.astype(float)<0).any():raise ValueError('Negative observed sales')
    return df.sort_values(['product_id','dt']).reset_index(drop=True)


def write_csv(df, path):
    df.to_csv(path,index=False,float_format='%.12g')


def cache_origin(root,origin,ids,train,final,cache):
    if origin!=pd.Timestamp('2025-07-14'):
        reference=train[train.dt.lt(origin)].copy();target=train[train.dt.ge(origin)&train.dt.lt(origin+pd.Timedelta(days=7))].copy()
    else:
        reference=train.copy();target=final.copy()
    if reference.dt.max()>=origin or target.dt.min()!=origin or target.dt.max()!=origin+pd.Timedelta(days=6):raise AssertionError('Time split fail')
    lookups=fit_recovery_reference(reference)
    history=recover(reference,lookups)
    outcome=recover(target,lookups)
    if set(outcome[['product_id','dt']].itertuples(index=False,name=None)) != set(target[['product_id','dt']].itertuples(index=False,name=None)):
        raise AssertionError('Target record alignment failed')
    dates=list(pd.date_range(origin,periods=7))
    fc_rec=weekday_forecast(history,ids,dates,'recovered_demand')
    fc_raw=weekday_forecast(history,ids,dates,'observed_sales')
    if origin==pd.Timestamp('2025-07-14'):
        frozen=pd.read_csv(root/'data/processed/demand_forecast.csv',parse_dates=['dt']).rename(columns={'forecast_demand':'forecast'}).sort_values(['product_id','dt'])
        a=fc_rec.sort_values(['product_id','dt']).forecast.to_numpy()
        b=frozen.forecast.to_numpy()
        if not np.allclose(a,b,rtol=0,atol=1e-6):raise AssertionError(f'Final baseline forecast does not match frozen study; maxdiff={np.max(np.abs(a-b))}')
    tag=origin.strftime('%Y%m%d');here=cache/tag;here.mkdir(parents=True,exist_ok=True)
    write_csv(history,here/'historical_reference.csv')
    write_csv(outcome,here/'evaluation_observations_and_proxy.csv')
    write_csv(fc_rec,here/'forecast_recovered_weekday4.csv')
    write_csv(fc_raw,here/'forecast_raw_weekday4.csv')
    note={'origin':str(origin.date()),'reference_last_date':str(reference.dt.max().date()),'target_first_date':str(target.dt.min().date()),'reference_rows':len(reference),'target_rows':len(target),'complete_25_product_week':len(outcome)==175 and outcome.product_id.nunique()==25,'n_products_evaluated':outcome.product_id.nunique(),'selected_for_primary_policy_comparison':origin in FULL_ORIGINS,'posthoc_policy_evaluation':True}
    (here/'time_split.json').write_text(json.dumps(note,indent=2))
    return note


def load_origin(cache,origin):
    here=cache/origin.strftime('%Y%m%d')
    def c(name):return pd.read_csv(here/name,parse_dates=['dt'])
    history=c('historical_reference.csv');target=c('evaluation_observations_and_proxy.csv')
    rec=c('forecast_recovered_weekday4.csv');raw=c('forecast_raw_weekday4.csv')
    note=json.loads((here/'time_split.json').read_text())
    return history,target,rec,raw,note


def prediction_metrics(origin,method,fore,target):
    merged=target.merge(fore,on=['product_id','dt'],how='inner',validate='one_to_one')
    if len(merged)!=len(target):raise AssertionError('Missing predictions for observed target rows')
    records=[]
    for key,truth in [('observed_sales','observed_sales'),('proxy','recovered_demand')]:
        y=merged[truth].to_numpy(float);p=merged.forecast.to_numpy(float)
        records.append({'origin':str(origin.date()),'method':method,'target':key,'n_product_days':len(merged),'n_products':merged.product_id.nunique(),'wape':float(np.abs(y-p).sum()/y.sum()) if y.sum()>0 else np.nan,'mae':float(np.abs(y-p).mean()),'bias':float(np.mean(p-y))})
    unc=merged[merged.stockout_hours.eq(0)]
    if len(unc):
        y=unc.observed_sales.to_numpy(float);p=unc.forecast.to_numpy(float)
        records.append({'origin':str(origin.date()),'method':method,'target':'uncensored_only_observed_sales','n_product_days':len(unc),'n_products':unc.product_id.nunique(),'wape':float(np.abs(y-p).sum()/y.sum()) if y.sum()>0 else np.nan,'mae':float(np.abs(y-p).mean()),'bias':float(np.mean(p-y))})
    return records


def find_coverage(train,final,ids):
    total=pd.concat([train,final],ignore_index=True)
    observed=total.groupby('dt').product_id.nunique()
    out=[]
    for origin in FORECAST_ORIGINS:
        days=pd.date_range(origin,periods=7)
        counts=observed.reindex(days,fill_value=0).astype(int)
        full=bool((counts==len(ids)).all())
        expected=(origin in FULL_ORIGINS)
        if full!=expected:raise RuntimeError(f'Frozen complete-week coverage mismatch: {origin.date()} expected={expected}, got={counts.tolist()}')
        out.append({'origin':str(origin.date()),'is_complete':full,'min_products_daily':int(counts.min()),'total_expected_product_days':len(ids)*7,'actual_product_days':int(counts.sum()),'previous_final_week':bool(origin==FULL_ORIGINS[-1])})
    return out


def capacity_from_reference(history,ids):
    counts=history.groupby('dt').product_id.nunique()
    balanced=counts[counts.eq(len(ids))].index
    panel=history[history.dt.isin(balanced)]
    sums=panel.groupby('dt').recovered_demand.sum().sort_index()
    if len(sums)<30:raise ValueError('Insufficient full-portfolio pre-origin capacity reference')
    if not np.isfinite(sums.to_numpy()).all() or (sums<0).any():raise AssertionError('Invalid capacity reference')
    return {float(q):float(sums.quantile(q)) for q in CAP_Q},len(sums),str(sums.index.max().date())


def equal_budget_lp(demand,capacity,alpha,budget,fairness=True):
    """LP with equality-constrained weekly procurement, not a loose cap.

    The budget is fixed from pre-origin model forecasts; no target outcomes
    affect the allocation. Equality is checked after HiGHS optimization.
    """
    arr=np.asarray(demand,float)
    if arr.ndim!=2 or not np.isfinite(arr).all() or (arr<0).any():raise ValueError('Invalid demand matrix')
    n,t=arr.shape;size=n*t;nv=3*size
    if not (0<=alpha<=1) or not np.isfinite(capacity) or capacity<0:raise ValueError('Invalid planning scenario')
    if not np.isfinite(budget) or budget< -1e-9 or budget>t*capacity+1e-8:raise ValueError('Budget incompatible with daily capacities')
    budget=max(0.,float(budget))
    ceq=lil_matrix((size+1,nv),dtype=float)
    for i in range(n):
        for day in range(t):
            j=i*t+day
            ceq[j,j]=1.;ceq[j,size+j]=-1.;ceq[j,2*size+j]=-1.
            if day:ceq[j,2*size+j-1]=float(alpha)
    ceq[size,:size]=1.
    rhs=np.r_[np.zeros(size),budget]
    cap=lil_matrix((t,nv),dtype=float)
    for day in range(t):
        for i in range(n):cap[day,i*t+day]=1.
    bounds=[(0.,None)]*size+[(0.,float(v)) for v in arr.ravel()]+[(0.,None)]*size
    obj=np.zeros(nv);obj[size:2*size]=-1.
    base=linprog(obj,A_eq=ceq.tocsr(),b_eq=rhs,A_ub=cap.tocsr(),b_ub=np.full(t,capacity),bounds=bounds,method='highs')
    if not base.success:raise RuntimeError('Budget LP service: '+base.message)
    service=-float(base.fun)
    if fairness:
        weekly=arr.sum(axis=1)
        fairness_rows=lil_matrix((n,nv+1),dtype=float)
        for i in range(n):
            for d in range(t):fairness_rows[i,size+i*t+d]=-1.
            fairness_rows[i,nv]=weekly[i]
        eq2=vstack([hstack([ceq.tocsr(),csr_matrix((size+1,1))]),
                    csr_matrix(np.r_[np.zeros(size),np.ones(size),np.zeros(size),0.].reshape(1,-1))],format='csr')
        ub2=vstack([hstack([cap.tocsr(),csr_matrix((t,1))]),fairness_rows.tocsr()],format='csr')
        obj2=np.zeros(nv+1);obj2[-1]=-1.
        fit=linprog(obj2,A_eq=eq2,b_eq=np.r_[rhs,service],A_ub=ub2,b_ub=np.r_[np.full(t,capacity),np.zeros(n)],bounds=bounds+[(0.,1.)],method='highs')
        if not fit.success:raise RuntimeError('Budget LP fairness: '+fit.message)
        x=fit.x[:size].reshape(n,t);fair_min=float(fit.x[-1])
    else:
        x=base.x[:size].reshape(n,t);fair_min=None
    if abs(x.sum()-budget)>max(1e-6,1e-7*budget):raise AssertionError('Unequal procurement budget')
    if np.max(x.sum(axis=0)-capacity)>1e-6 or np.min(x)<-1e-7:raise AssertionError('Capacity or nonnegativity failure')
    return {'x':np.maximum(x,0.),'planned_service':service,'planned_min_fill':fair_min,'budget':budget}


def detailed_trajectory(plan,truth,alpha):
    plan=np.asarray(plan,float);truth=np.asarray(truth,float)
    if plan.shape!=truth.shape or np.min(plan)<-1e-8 or np.min(truth)<-1e-8:raise ValueError('Invalid simulated array')
    n,t=plan.shape
    remaining=np.zeros(n)
    served=np.zeros_like(plan);end=np.zeros_like(plan);decay=np.zeros_like(plan)
    for day in range(t):
        if day:
            decay[:,day]=(1-alpha)*remaining
            remaining=alpha*remaining
        served[:,day]=np.minimum(remaining+plan[:,day],truth[:,day])
        remaining=np.maximum(0.,remaining+plan[:,day]-served[:,day]);end[:,day]=remaining
    unmet=np.maximum(truth-served,0.)
    if not np.allclose(served.sum()+unmet.sum(),truth.sum(),atol=2e-6):raise AssertionError('Demand conservation')
    if not np.allclose(served.sum()+decay.sum()+end[:,-1].sum(),plan.sum(),atol=2e-6):raise AssertionError('Inventory conservation')
    weekly=truth.sum(axis=1);weekly_served=served.sum(axis=1)
    mask=weekly>1e-12
    rates=weekly_served[mask]/weekly[mask]
    return {'served':served,'end_inventory':end,'decay':decay,'unmet':unmet,
            'fulfilled':float(served.sum()),'demand':float(truth.sum()),'fill_rate':float(served.sum()/truth.sum()) if truth.sum()>0 else np.nan,
            'unmet_total':float(unmet.sum()),'total_replenishment':float(plan.sum()),'decayed_total':float(decay.sum()),
            'terminal_inventory':float(end[:,-1].sum()),'products_with_positive_eval_demand':int(mask.sum()),
            'worst_product_fill':float(rates.min()) if len(rates) else np.nan,
            'mean_product_fill':float(rates.mean()) if len(rates) else np.nan,
            'product_fill_std':float(rates.std()) if len(rates) else np.nan,
            'weekly_service_zero_demand_products_excluded':int((~mask).sum())}


def eval_targets(target,ids,dates):
    return {'observed_sales_lower_bound':evaluation_demand(target,ids,dates,'observed_sales'),
            'recovered_demand_proxy':evaluation_demand(target,ids,dates,'recovered_demand'),
            'proxy_uplift_150pct':evaluation_demand(target,ids,dates,'recovered_demand',1.5)}


def load_forecasts(cache,origin,ids):
    history,target,rec,raw,note=load_origin(cache,origin)
    pred={'raw_weekday4':raw,'recovered_weekday4':rec}
    for k in ('rf','xgb'):
        path=cache/origin.strftime('%Y%m%d')/f'forecast_recovered_{k}.csv'
        if not path.exists():raise FileNotFoundError(str(path))
        pred['recovered_'+k]=pd.read_csv(path,parse_dates=['dt'])
    dates=list(pd.date_range(origin,periods=7))
    mats={k:demand_matrix(v,ids,dates) for k,v in pred.items()}
    return history,target,pred,mats,note,dates


def stage_forecast(root,ids,train,final,cache,results):
    splits=[]
    scores=[]
    for origin in FORECAST_ORIGINS:
        note=cache_origin(root,origin,ids,train,final,cache)
        history,target,rec,raw,_=load_origin(cache,origin)
        for method,forecast in [('raw_weekday4',raw),('recovered_weekday4',rec)]:
            scores.extend(prediction_metrics(origin,method,forecast,target))
        splits.append(note)
        print(f'[STAGE 1] {origin.date()} complete={note["complete_25_product_week"]}',flush=True)
    write_table(splits,results/'time_splits.csv')
    write_table(scores,results/'forecast_scores_baselines.csv')


def stage_trees(ids,cache,results):
    scores=[]
    for origin in FORECAST_ORIGINS:
        history,target,rec,raw,note=load_origin(cache,origin)
        days=list(pd.date_range(origin,periods=7))
        directory=cache/origin.strftime('%Y%m%d')
        for kind in ('rf','xgb'):
            pred=tree_forecast(history,ids,days,kind)
            write_csv(pred,directory/f'forecast_recovered_{kind}.csv')
            scores.extend(prediction_metrics(origin,'recovered_'+kind,pred,target))
        print(f'[STAGE 2] {origin.date()} RF and XGB complete',flush=True)
    write_table(scores,results/'forecast_scores_trees.csv')
    combo=pd.concat([pd.read_csv(results/'forecast_scores_baselines.csv'),pd.DataFrame(scores)],ignore_index=True)
    write_csv(combo.sort_values(['origin','method','target']),results/'forecast_scores.csv')


def plan_policies(mat,cap,alpha):
    fair=lp_plan(mat,capacity=cap,alpha=alpha,fairness=True)
    service=lp_plan(mat,capacity=cap,alpha=alpha,fairness=False)
    plans={'lp_fair':fair['x'],'lp_service':service['x'], 'myopic':myopic_plan(mat,cap),'equal_capacity':equal_plan(mat,cap)}
    for plan in plans.values():
        if np.min(plan)<-1e-7 or np.max(plan.sum(axis=0)-cap)>1e-6:raise AssertionError('Planning capacity invalid')
    return plans,fair,service


def stage_decisions(ids,cache,results):
    capacities=[];outcomes=[];actions=[];trajectories=[];budgets=[];budget_actions=[];diffs=[]
    for origin in FULL_ORIGINS:
        history,target,pred,mats,note,dates=load_forecasts(cache,origin,ids)
        if not note['complete_25_product_week']:raise AssertionError('Full-policy week incomplete')
        caps,ndates,lastdate=capacity_from_reference(history,ids)
        if pd.Timestamp(lastdate)>=origin:raise AssertionError('Future capacity calibration')
        truths=eval_targets(target,ids,dates)
        for q,cap in caps.items():capacities.append({'origin':str(origin.date()),'q':q,'capacity':cap,'n_full_prior_dates':ndates,'last_calibration_date':lastdate})
        for q,cap in caps.items():
            for alpha in ALPHAS:
                base=q==.60 and alpha==.80
                scenario=f'q{int(q*100)}_a{int(alpha*100)}'
                for model,mat in mats.items():
                    policies,fair,service=plan_policies(mat,cap,alpha)
                    for pol,x in policies.items():
                        if base:
                            for i,pid in enumerate(ids):
                                for d,dt in enumerate(dates):
                                    actions.append({'origin':str(origin.date()),'model':model,'policy':pol,'product_id':int(pid),'dt':str(dt.date()),'replenishment':float(x[i,d]),'forecast':float(mat[i,d]),'capacity_per_day':cap,'alpha':alpha})
                        for target_kind,truth in truths.items():
                            res=detailed_trajectory(x,truth,alpha)
                            # Independent cross-check against the inventory simulator.
                            old=simulate(x,truth,alpha)
                            for k,k2 in [('fulfilled','fulfilled'),('decayed_total','decayed'),('terminal_inventory','terminal_inventory')]:
                                if abs(res[k]-old[k2])>3e-6:raise AssertionError('Inventory simulators disagree')
                            outcomes.append({'origin':str(origin.date()),'model':model,'policy':pol,'scenario':scenario,'capacity_quantile':q,'alpha':alpha,'outcome_type':target_kind,**{k:v for k,v in res.items() if not isinstance(v,np.ndarray)},'forecast_total':float(mat.sum()),'planned_service':fair['planned_service'] if pol=='lp_fair' else service['planned_service'] if pol=='lp_service' else np.nan,'planned_min_fill':fair['min_fill'] if pol=='lp_fair' else np.nan})
                            if base:
                                for i,pid in enumerate(ids):
                                    for d,dt in enumerate(dates):
                                        trajectories.append({'origin':str(origin.date()),'model':model,'policy':pol,'outcome_type':target_kind,'product_id':int(pid),'dt':str(dt.date()),'forecast':float(mat[i,d]),'replenishment':float(x[i,d]),'evaluation_demand':float(truth[i,d]),'served':float(res['served'][i,d]),'unmet':float(res['unmet'][i,d]),'end_inventory':float(res['end_inventory'][i,d]),'decayed':float(res['decay'][i,d])})
                raw=mats['raw_weekday4'];rec=mats['recovered_weekday4']
                # Equality-constrained comparison: same weekly procurement amount.
                B=min(float(raw.sum()),float(rec.sum()),7*cap)
                for model,mat in [('raw_weekday4',raw),('recovered_weekday4',rec)]:
                    constrained=equal_budget_lp(mat,cap,alpha,B,fairness=True)
                    x=constrained['x']
                    if abs(x.sum()-B)>1e-6:raise AssertionError('Budget mismatch')
                    if base:
                        for i,pid in enumerate(ids):
                            for d,dt in enumerate(dates):
                                budget_actions.append({'origin':str(origin.date()),'model':model,'product_id':int(pid),'dt':str(dt.date()),'forecast':float(mat[i,d]),'replenishment':float(x[i,d]),'common_budget':B})
                    for target_kind,truth in truths.items():
                        res=detailed_trajectory(x,truth,alpha)
                        budgets.append({'origin':str(origin.date()),'model':model,'scenario':scenario,'capacity_quantile':q,'alpha':alpha,'outcome_type':target_kind,'common_budget':B,**{k:v for k,v in res.items() if not isinstance(v,np.ndarray)}})
                if base:
                    pairx=lp_plan(raw,cap,alpha)['x'];pairy=lp_plan(rec,cap,alpha)['x']
                    diffs.append({'origin':str(origin.date()),'contrast':'recovered_weekday4 minus raw_weekday4 native LP','native_replenishment_difference':float(pairy.sum()-pairx.sum()),'action_l1':float(np.abs(pairy-pairx).sum()),'forecast_l1':float(np.abs(rec-raw).sum())})
        print(f'[STAGE 3] {origin.date()} matched policy, fairness, budget and scenario calculations complete',flush=True)
    write_table(capacities,results/'capacity_calibration.csv')
    write_table(outcomes,results/'policy_outcomes.csv')
    write_table(actions,results/'base_policy_actions.csv')
    write_table(trajectories,results/'base_product_day_trajectories.csv')
    write_table(budgets,results/'equal_budget_outcomes.csv')
    write_table(budget_actions,results/'base_equal_budget_actions.csv')
    write_table(diffs,results/'action_differences.csv')


def paired_contrasts(results):
    native=pd.read_csv(results/'policy_outcomes.csv')
    budget=pd.read_csv(results/'equal_budget_outcomes.csv')
    keys=['origin','scenario','outcome_type']
    # Primary native information-value difference; identical simulator settings.
    lp=native[native.policy.eq('lp_fair')]
    raw=lp[lp.model.eq('raw_weekday4')].set_index(keys)
    rec=lp[lp.model.eq('recovered_weekday4')].set_index(keys)
    rf=lp[lp.model.eq('recovered_rf')].set_index(keys)
    xgb=lp[lp.model.eq('recovered_xgb')].set_index(keys)
    contrasts=[]
    for label,a,b in [('recovered_minus_raw_native_lp',rec,raw),('rf_minus_recovered_weekday_native_lp',rf,rec),('xgb_minus_recovered_weekday_native_lp',xgb,rec)]:
        if not a.index.equals(b.index):raise AssertionError('Unpaired contrast rows')
        for idx in a.index:
            av=a.loc[idx];bv=b.loc[idx]
            contrasts.append({'origin':idx[0],'scenario':idx[1],'outcome_type':idx[2],'contrast':label,'delta_fill_pp':100*(av.fill_rate-bv.fill_rate),'delta_fulfilled':av.fulfilled-bv.fulfilled,'delta_procurement':av.total_replenishment-bv.total_replenishment,'delta_worst_product_fill_pp':100*(av.worst_product_fill-bv.worst_product_fill),'delta_decay':av.decayed_total-bv.decayed_total,'delta_terminal_inventory':av.terminal_inventory-bv.terminal_inventory})
    for pol in ('myopic','lp_service','equal_capacity'):
        a=native[native.policy.eq('lp_fair')].set_index(['origin','model','scenario','outcome_type'])
        b=native[native.policy.eq(pol)].set_index(['origin','model','scenario','outcome_type'])
        if not a.index.equals(b.index):raise AssertionError('Unpaired policy rows '+pol)
        for ix in a.index:
            av=a.loc[ix];bv=b.loc[ix]
            contrasts.append({'origin':ix[0],'scenario':ix[2],'outcome_type':ix[3],'model':ix[1],'contrast':'lp_fair_minus_'+pol,'delta_fill_pp':100*(av.fill_rate-bv.fill_rate),'delta_fulfilled':av.fulfilled-bv.fulfilled,'delta_procurement':av.total_replenishment-bv.total_replenishment,'delta_worst_product_fill_pp':100*(av.worst_product_fill-bv.worst_product_fill),'delta_decay':av.decayed_total-bv.decayed_total,'delta_terminal_inventory':av.terminal_inventory-bv.terminal_inventory})
    write_table(contrasts,results/'paired_contrasts.csv')
    aa=budget[budget.model.eq('recovered_weekday4')].set_index(keys)
    bb=budget[budget.model.eq('raw_weekday4')].set_index(keys)
    if not aa.index.equals(bb.index):raise AssertionError('Budget pairs not identical')
    rows=[]
    for ix in aa.index:
        a=aa.loc[ix];b=bb.loc[ix]
        if abs(a.total_replenishment-b.total_replenishment)>1e-6:raise AssertionError('Matched weekly procurement unequal')
        rows.append({'origin':ix[0],'scenario':ix[1],'outcome_type':ix[2],'common_budget':a.common_budget,'delta_fill_pp':100*(a.fill_rate-b.fill_rate),'delta_fulfilled':a.fulfilled-b.fulfilled,'delta_worst_product_fill_pp':100*(a.worst_product_fill-b.worst_product_fill),'delta_decay':a.decayed_total-b.decayed_total,'delta_terminal_inventory':a.terminal_inventory-b.terminal_inventory})
    write_table(rows,results/'equal_budget_contrasts.csv')
    # Paired cumulative/weekly summaries only; windows overlap in historical training.
    base=pd.DataFrame(contrasts)
    base=base[(base.scenario=='q60_a80')&base.outcome_type.eq('recovered_demand_proxy')]
    summaries=[]
    for (label,model),g in base.assign(model=base.model.fillna('all_models')).groupby(['contrast','model']):
        vals=g.delta_fill_pp.to_numpy(float)
        summaries.append({'contrast':label,'model':model,'outcome_type':'recovered_demand_proxy','scenario':'q60_a80','n':len(vals),'mean_delta_fill_pp':float(np.mean(vals)),'median_delta_fill_pp':float(np.median(vals)),'minimum_delta_fill_pp':float(np.min(vals)),'maximum_delta_fill_pp':float(np.max(vals)),'positive_weeks':int(np.sum(vals>1e-8)),'negative_weeks':int(np.sum(vals< -1e-8)),'zero_weeks':int(np.sum(np.abs(vals)<=1e-8)),'scope':'posthoc_descriptive_not_significance_test'})
    v=pd.DataFrame(rows)
    v=v[(v.scenario=='q60_a80')&v.outcome_type.eq('recovered_demand_proxy')]
    vals=v.delta_fill_pp.to_numpy(float)
    summaries.append({'contrast':'recovered_minus_raw_equal_budget_lp','model':'raw_vs_recovered','outcome_type':'recovered_demand_proxy','scenario':'q60_a80','n':len(vals),'mean_delta_fill_pp':float(np.mean(vals)),'median_delta_fill_pp':float(np.median(vals)),'minimum_delta_fill_pp':float(np.min(vals)),'maximum_delta_fill_pp':float(np.max(vals)),'positive_weeks':int(np.sum(vals>1e-8)),'negative_weeks':int(np.sum(vals< -1e-8)),'zero_weeks':int(np.sum(np.abs(vals)<=1e-8)),'scope':'posthoc_descriptive_not_significance_test'})
    write_table(summaries,results/'descriptive_summary.csv')
    return summaries


def _source_commit():
    """Read HEAD from this checkout, even when the notebook runs elsewhere."""
    git_dir = Path(__file__).resolve().parents[1] / '.git'
    if not git_dir.exists():
        return None
    try:
        return subprocess.check_output(
            ['git', f'--git-dir={git_dir}', 'rev-parse', '--verify', 'HEAD^{commit}'],
            stderr=subprocess.DEVNULL, text=True, timeout=5,
        ).strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def audit_results(results, *, run_commit=None):
    coverage=pd.read_csv(results/'week_coverage.csv')
    splits=pd.read_csv(results/'time_splits.csv')
    f=pd.read_csv(results/'forecast_scores.csv')
    cap=pd.read_csv(results/'capacity_calibration.csv')
    o=pd.read_csv(results/'policy_outcomes.csv')
    a=pd.read_csv(results/'base_policy_actions.csv')
    trajectory=pd.read_csv(results/'base_product_day_trajectories.csv')
    b=pd.read_csv(results/'equal_budget_outcomes.csv')
    summary=pd.read_csv(results/'descriptive_summary.csv')
    if len(coverage)!=17 or int(coverage.is_complete.sum())!=13:raise AssertionError('Incorrect coverage')
    if len(splits)!=17 or not all(pd.to_datetime(splits.reference_last_date)<pd.to_datetime(splits.origin)):raise AssertionError('Leakage in origin records')
    if len(f)!=17*4*3:raise AssertionError('Forecast score rows unexpected')
    if len(cap)!=13*4 or not all(pd.to_datetime(cap.last_calibration_date)<pd.to_datetime(cap.origin)):raise AssertionError('Future capacity data')
    if len(o)!=13*4*4*3*12:raise AssertionError('Policy outcome row count wrong')
    if len(a)!=13*4*4*25*7:raise AssertionError('Action row count wrong')
    if len(trajectory)!=13*4*4*3*25*7:raise AssertionError('Trajectory row count wrong')
    if len(b)!=13*4*3*2*3:raise AssertionError('Budget outcome count wrong')
    if not all(np.isfinite(o[c]).all() for c in ['fulfilled','fill_rate','total_replenishment','terminal_inventory','decayed_total']):raise AssertionError('Nonfinite outputs')
    if (o.fulfilled>o.demand+1e-6).any() or (o.unmet_total< -1e-7).any():raise AssertionError('Impossible outcome')
    if not np.allclose(o.fulfilled+o.unmet_total,o.demand,atol=2e-6):raise AssertionError('Outcome demand conservation')
    if not np.allclose(o.fulfilled+o.decayed_total+o.terminal_inventory,o.total_replenishment,atol=2e-6):raise AssertionError('Outcome inventory conservation')
    if not np.allclose(b.fulfilled+b.decayed_total+b.terminal_inventory,b.total_replenishment,atol=2e-6):raise AssertionError('Budget inventory conservation')
    if not np.allclose(b.total_replenishment,b.common_budget,atol=3e-6):raise AssertionError('Budget equality broken')
    if (a.replenishment< -1e-7).any():raise AssertionError('Negative replenishment')
    # Enforce full ability to reproduce aggregated base metrics from product-day evidence.
    totals=trajectory.groupby(['origin','model','policy','outcome_type'],sort=False).agg({'served':'sum','unmet':'sum','replenishment':'sum','decayed':'sum'}).reset_index()
    sample=o[o.scenario.eq('q60_a80')].merge(totals,on=['origin','model','policy','outcome_type'],validate='one_to_one')
    if len(sample)!=13*4*4*3:raise AssertionError('Missing detailed evidence')
    for left,right in [('fulfilled','served'),('unmet_total','unmet'),('total_replenishment','replenishment'),('decayed_total','decayed')]:
        if not np.allclose(sample[left],sample[right],atol=2e-5):raise AssertionError('Product-day reconciliation: '+left)
    report={'status':'PASS','research_claim':'posthoc_simulation_only',
            'historical_base_commit':'f7a87e6','run_commit':run_commit,
            'forecast_origins':17,'complete_policy_weeks':13,
            'forecast_models':4,'capacity_quantiles':list(CAP_Q),'retention_scenarios':list(ALPHAS),'evaluation_demand_views':list(TARGETS),'reconciled_base_product_day_rows':len(trajectory),'paired_summaries':summary.to_dict('records')}
    (results/'SCIENTIFIC_AUDIT.json').write_text(json.dumps(report,indent=2,default=lambda x:float(x) if isinstance(x,np.floating) else int(x)),encoding='utf-8')
    return report


def select_alternate_optimum(forecast, capacity, alpha, budget, reference_solution,
                             evaluator, fairness_tolerance=3e-8):
    f = np.asarray(forecast, dtype=float)
    n, t = f.shape
    N = n*t
    original_x = np.asarray(reference_solution['x'], dtype=float)
    primary = evaluator(original_x, f, alpha)
    planned_service = float(primary['fulfilled'])
    planned_min_fill = float(reference_solution['planned_min_fill'])

    equalities = lil_matrix((N + 2, 3*N), dtype=float)
    for product in range(n):
        for day in range(t):
            j = product*t + day
            equalities[j, j] = 1.
            equalities[j, N+j] = -1.
            equalities[j, 2*N+j] = -1.
            if day:
                equalities[j, 2*N+j-1] = float(alpha)
    equalities[N, :N] = 1.
    equalities[N+1, N:2*N] = 1.
    b_eq = np.r_[np.zeros(N), float(budget), planned_service]

    upper = lil_matrix((t+n, 3*N), dtype=float)
    for day in range(t):
        for product in range(n):
            upper[day, product*t+day] = 1.
    for product in range(n):
        for day in range(t):
            upper[t+product, N+product*t+day] = -1.
    b_ub = np.r_[np.full(t, float(capacity)),
                 -max(planned_min_fill - fairness_tolerance, 0.)*f.sum(axis=1)]

    objective = np.zeros(3*N, dtype=float)
    for product in range(n):
        for day in range(t):
            objective[product*t+day] = ((t-1-day) +
                   (product+1)/(1000.*n) +
                   (day+1)*(product+1)/(100000.*n*t))
    bounds = ([(0., None)]*N +
              [(0., float(v)) for v in f.ravel()] +
              [(0., None)]*N)
    solved = linprog(objective, A_eq=equalities.tocsr(), b_eq=b_eq,
                     A_ub=upper.tocsr(), b_ub=b_ub, bounds=bounds,
                     method='highs')
    if not solved.success:
        raise RuntimeError('Tertiary optimal-face LP failed: '+solved.message)
    x = np.maximum(solved.x[:N].reshape(n,t), 0.)
    res = evaluator(x, f, alpha)
    weekly = f.sum(axis=1)
    mask = weekly > 1e-12
    actual_min = float(np.min(res['served'].sum(axis=1)[mask]/weekly[mask]))
    eps = 3e-6
    if abs(x.sum()-budget) > eps:
        raise AssertionError('Tertiary LP budget violated')
    if np.max(x.sum(axis=0)) > capacity + eps:
        raise AssertionError('Tertiary LP daily capacity violated')
    if abs(res['fulfilled'] - planned_service) > eps:
        raise AssertionError('Tertiary LP service optimum changed')
    if actual_min + fairness_tolerance + 2e-7 < planned_min_fill:
        raise AssertionError('Tertiary LP fairness optimum changed')
    return x, {
        'reference_planned_service': planned_service,
        'alternate_planned_service': res['fulfilled'],
        'reference_planned_min_fill': planned_min_fill,
        'alternate_planned_min_fill': actual_min,
        'action_l1_from_reference': float(np.abs(x - original_x).sum()),
        'budget': float(x.sum()),
    }



# The complete study cohort is re-created by the dataset-audit notebook.
# No old forecasting outputs or research-archive data are used as inputs.

def load_study_data(root):
    """Read only the fixed study cohort from locally supplied original Parquet."""
    import duckdb
    root=Path(root)
    cohort=pd.read_csv(root/'data'/'processed'/'study_portfolio.csv')
    if cohort.product_id.nunique()!=25 or len(cohort)!=25 or not cohort.store_id.eq(274).all():
        raise AssertionError('Data audit did not reproduce the 25-product Store 274 cohort')
    ids=sorted(int(v) for v in cohort.product_id)
    con=duckdb.connect(':memory:')
    placeholders=','.join('?'*len(ids))
    def load(name):
        path=root/'data'/'raw'/name
        if not path.is_file():raise FileNotFoundError(path)
        q=f"SELECT * FROM read_parquet(?) WHERE store_id=? AND product_id IN ({placeholders}) ORDER BY product_id, dt"
        return normalize(con.execute(q,[str(path),274,*ids]).df(),274,ids)
    train=load('train.parquet');final=load('eval.parquet')
    if len(train)!=16904 or len(final)!=175:
        raise AssertionError(f'Unexpected study count: train={len(train)} eval={len(final)}; inspect sample selection and source files')
    if pd.Timestamp(train.dt.max())>=pd.Timestamp('2025-07-14') or pd.Timestamp(final.dt.min())!=pd.Timestamp('2025-07-14') or pd.Timestamp(final.dt.max())!=pd.Timestamp('2025-07-20'):
        raise AssertionError('Original study time boundary mismatch')
    return ids,train,final


def verify_original_lp(root,ids,out):
    old=pd.read_csv(Path(root)/'data'/'processed'/'demand_forecast.csv',parse_dates=['dt'])
    old=old.rename(columns={'forecast_demand':'forecast'})
    dates=list(pd.date_range('2025-07-14',periods=7))
    arr=demand_matrix(old,ids,dates)
    lp=lp_plan(arr)
    myo=simulate(myopic_plan(arr),arr)
    # Previous research values are verification targets, never runtime inputs.
    expected={'forecast_demand':408.6562894513,'planned_service':393.6843630816,'planned_min_product_fill':.9633630345,'myopic_service':387.4029179987}
    actual={'forecast_demand':float(arr.sum()),'planned_service':lp['planned_service'],'planned_min_product_fill':lp['min_fill'],'myopic_service':myo['fulfilled']}
    tolerances={'forecast_demand':1e-4,'planned_service':1e-4,'planned_min_product_fill':1e-5,'myopic_service':1e-4}
    for key in expected:
        if abs(actual[key]-expected[key])>tolerances[key]:
            raise AssertionError(f'Original LP parity failed for {key}: calculated={actual[key]} expected={expected[key]}')
    Path(out).mkdir(parents=True,exist_ok=True)
    (Path(out)/'original_planning_parity.json').write_text(json.dumps({'values':actual,'expected':expected,'tolerances':tolerances},indent=2)+'\n')
    return actual


def write_table(rows,path):
    if not rows:raise AssertionError('Empty table: '+str(path))
    pd.DataFrame(rows).to_csv(path,index=False,float_format='%.12g')


def stage_coverage(root,ids,train,final,results):
    coverage=find_coverage(train,final,ids)
    write_table(coverage,results/'week_coverage.csv')
    verify_original_lp(root,ids,results)
    return coverage


def run_budget_grid(ids,cache,results):
    """Supplementary exact common-procurement sensitivities.

    Five fractions of weekly capacity, two prespecified optimal-face selectors,
    three demand representations. The high fractions can force purchases beyond
    a model's forecast demand: eligibility is explicitly recorded.
    """
    rows=[];paired=[];coverage=[];face=[]
    fractions=(.6,.7,.8,.9,1.0)
    for origin in FULL_ORIGINS:
        history,target,pred,mats,note,dates=load_forecasts(cache,origin,ids)
        cap=capacity_from_reference(history,ids)[0][.60]
        truth=eval_targets(target,ids,dates)
        raw=mats['raw_weekday4'];rec=mats['recovered_weekday4']
        for f in fractions:
            B=float(f*7*cap)
            eligible=B<=min(float(raw.sum()),float(rec.sum()))+1e-7
            coverage.append({'origin':str(origin.date()),'budget_fraction':f,'common_budget':B,'capacity_per_day':cap,
                             'budget_within_both_forecast_totals':eligible,'raw_forecast_total':float(raw.sum()),'recovered_forecast_total':float(rec.sum())})
            plans={}
            for model,mat in [('raw_weekday4',raw),('recovered_weekday4',rec)]:
                standard=equal_budget_lp(mat,cap,.8,B,fairness=True)
                alternative,face_info=select_alternate_optimum(mat,cap,.8,B,standard,detailed_trajectory)
                plans[(model,'stage2_solver')]=standard['x']
                plans[(model,'tertiary_just_in_time')]=alternative
                face.append({'origin':str(origin.date()),'budget_fraction':f,'model':model,**face_info})
                for selector,x in [('stage2_solver',standard['x']),('tertiary_just_in_time',alternative)]:
                    if abs(x.sum()-B)>1e-5:raise AssertionError('Common-budget equality violated')
                    for kind,actual in truth.items():
                        m=detailed_trajectory(x,actual,.8)
                        rows.append({'origin':str(origin.date()),'budget_fraction':f,'model':model,'selector':selector,
                                     'outcome_type':kind,'common_budget':B,'budget_within_both_forecast_totals':eligible,
                                     **{k:float(v) for k,v in m.items() if isinstance(v,(int,float,np.integer,np.floating))}})
            for selector in ('stage2_solver','tertiary_just_in_time'):
                for kind,actual in truth.items():
                    m0=detailed_trajectory(plans[('raw_weekday4',selector)],actual,.8)
                    m1=detailed_trajectory(plans[('recovered_weekday4',selector)],actual,.8)
                    paired.append({'origin':str(origin.date()),'budget_fraction':f,'selector':selector,'outcome_type':kind,
                                   'common_budget':B,'budget_within_both_forecast_totals':eligible,
                                   'delta_fill_pp':100*(m1['fill_rate']-m0['fill_rate']),
                                   'delta_worst_product_fill_pp':100*(m1['worst_product_fill']-m0['worst_product_fill']),
                                   'delta_decay':m1['decayed_total']-m0['decayed_total'],
                                   'delta_terminal_inventory':m1['terminal_inventory']-m0['terminal_inventory']})
    if len(rows)!=780 or len(paired)!=390 or len(face)!=130 or len(coverage)!=65:
        raise AssertionError('Common-budget output counts mismatch')
    for table,path in [(rows,'budget_policy_outcomes.csv'),(paired,'budget_paired_contrasts.csv'),
                       (coverage,'budget_feasibility_by_week.csv'),(face,'optimal_face_sensitivity.csv')]:
        write_table(table,results/path)
    data=pd.DataFrame(paired)
    for flag,frame in [('all',data),('within_forecast',data[data.budget_within_both_forecast_totals])]:
        summaries=[]
        for (frac,selector,kind),g in frame.groupby(['budget_fraction','selector','outcome_type']):
            summaries.append({'budget_fraction':frac,'selector':selector,'outcome_type':kind,'n_weeks':g.origin.nunique(),
                              'mean_delta_fill_pp':float(g.delta_fill_pp.mean()),
                              'min_delta_fill_pp':float(g.delta_fill_pp.min()),
                              'max_delta_fill_pp':float(g.delta_fill_pp.max()),
                              'positive_weeks':int((g.delta_fill_pp>1e-8).sum()),
                              'negative_weeks':int((g.delta_fill_pp< -1e-8).sum()),
                              'scope':'descriptive_retrospective_scenario'})
        write_table(summaries,results/f'budget_summary_{flag}.csv')
    return {'budget_policy_rows':len(rows),'budget_pair_rows':len(paired),'eligible_counts':{str(f):int(pd.DataFrame(coverage).query('budget_fraction == @f').budget_within_both_forecast_totals.sum()) for f in fractions}}


def run_full_evaluation(root,results_path=None):
    """End-to-end research evaluation from raw Parquet and current notebook outputs."""
    root=Path(root).resolve()
    required = {
        "raw/train.parquet": "download the training extract",
        "raw/eval.parquet": "download the evaluation extract",
        "processed/study_portfolio.csv": "run Notebook 01",
        "processed/demand_forecast.csv": "run Notebook 02",
    }
    missing = [f"data/{path} ({step})" for path, step in required.items()
               if not (root / "data" / path).is_file()]
    if missing:
        raise FileNotFoundError("Missing study inputs: " + ", ".join(missing))
    results=Path(results_path) if results_path else root/'data'/'processed'/'policy_evaluation'
    if results.exists() and any(results.iterdir()):
        raise FileExistsError('Refusing to overwrite an existing research result directory: '+str(results))
    results.mkdir(parents=True,exist_ok=True)
    cache=results/'_checkpoints';cache.mkdir()
    run_commit = _source_commit()
    ids,train,final=load_study_data(root)
    stage_coverage(root,ids,train,final,results)
    stage_forecast(root,ids,train,final,cache,results)
    stage_trees(ids,cache,results)
    stage_decisions(ids,cache,results)
    paired_contrasts(results)
    budget=run_budget_grid(ids,cache,results)
    audit=audit_results(results, run_commit=run_commit)
    audit['matched_budget_grid']=budget
    audit['source_data']=['data/raw/train.parquet','data/raw/eval.parquet']
    audit['source_data_outside_git']=True
    audit['selection_uses_complete_train_and_eval_identity']=True
    (results/'SCIENTIFIC_AUDIT.json').write_text(json.dumps(audit,indent=2,default=float)+'\n')
    # Numeric aggregate overview is regenerated from the current source, not loaded from old runs.
    f=pd.read_csv(results/'forecast_scores.csv')
    p=pd.read_csv(results/'descriptive_summary.csv')
    summary=[]
    for method,g in f[f.target.eq('proxy')].groupby('method'):
        summary.append({'metric':'mean_weekly_proxy_wape','method':method,'value':float(g.wape.mean()),'n_weeks':g.origin.nunique()})
    for row in p.itertuples(index=False):
        if row.model in ('all_models','raw_vs_recovered') and row.contrast in ('recovered_minus_raw_native_lp','recovered_minus_raw_equal_budget_lp'):
            summary.append({'metric':row.contrast,'method':row.model,'value':row.mean_delta_fill_pp,'n_weeks':row.n})
    write_table(summary,results/'research_summary.csv')
    return audit
