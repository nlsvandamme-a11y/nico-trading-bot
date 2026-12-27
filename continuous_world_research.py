"""Backtest continu, portefeuille fictif, variantes fixees avant resultat."""
from contextlib import ExitStack, contextmanager
from datetime import date
from pathlib import Path
from unittest.mock import patch
import hashlib, json, math, argparse
import numpy as np
import pandas as pd
import backtest as bt
import config, data, portfolio as pf
import rsi60_research as rsi
import monthly_filter_research as mf
import technical_stop_research as ts
import daily_follow_research as df
from adaptive_sizing_research import adaptive_orders
from exposure_rally_research import KEYS

START=date(2018,1,1);END=date(2026,11,30);CAPITAL=20000.
# name, active capital, initial line, adaptive regime, compounding, take, follow
SPECS=(
 ("adaptive_reference",20000.,5000.,True,True,.10,"legacy"),
 ("compound_no_regime",20000.,5000.,False,True,.10,"legacy"),
 ("fixed_5000",20000.,5000.,False,False,.10,"legacy"),
 ("control20",20000.,5000.,True,True,.20,"legacy"),
 ("daily_support20",20000.,5000.,True,True,.20,"support"),
 ("half_active_reference",10000.,2500.,True,True,.10,"legacy"),
 ("adaptive_reduced_risk",20000.,5000.,True,True,.10,"legacy"),
)

def metrics(values,capital):
    values=values.astype(float)
    if values.empty or not np.isfinite(values).all() or (values<=0).any():raise ValueError("Serie de capital incoherente")
    eq=np.r_[capital,values.to_numpy()]
    annual={};base=capital
    for year,series in values.groupby(values.index.year):
        annual[str(year)]=float(series.iloc[-1]/base-1);base=float(series.iloc[-1])
    years=(END-START).days/365.25
    return {"final_eur":round(float(eq[-1]),2),"net_return":float(eq[-1]/capital-1),
            "annualized_return":float((eq[-1]/capital)**(1/years)-1),
            "max_drawdown":float(np.min(eq/np.maximum.accumulate(eq)-1)),
            "annual_returns":annual,"positive_full_years":sum(v>0 for k,v in annual.items() if k!="2026"),
            "worst_full_year":min(v for k,v in annual.items() if k!="2026"),
            "years_above_20_pct":sum(v>=.20 for k,v in annual.items() if k!="2026")}

def world(raw,capital,index):
    if raw is None or raw.empty:raise ValueError("Cours ETF absents")
    f=raw[["Open","Close"]].copy()
    f.index=pd.DatetimeIndex(f.index).tz_localize(None).normalize()
    f=f.sort_index().loc[str(START):str(END)]
    if f.empty or f.index.has_duplicates or not np.isfinite(f).all().all() or (f<=0).any().any():raise ValueError("Serie ETF invalide")
    if (f.index[0].date()-START).days>5 or (END-f.index[-1].date()).days>5:raise ValueError("ETF couverture invalide")
    qty=math.floor(capital/(float(f.Open.iloc[0])*(1+pf.FEE)))
    cash=capital-qty*float(f.Open.iloc[0])*(1+pf.FEE)
    values=(cash+qty*f.Close).reindex(index).ffill().fillna(capital)
    return values,{"shares":qty,"cash_residue_eur":cash,"first_session":str(f.index[0].date()),"last_session":str(f.index[-1].date()),"sessions":len(f)}

def dd(state,prices):
    return 1-pf.equity(state,prices)/state["peak"]

@contextmanager
def reduced_risk():
    """Sensibilite: a -10% du sommet, demi-taille et demi-plafond de risque
    pour les nouveaux achats; blocage dur a -15%. Pas de levier ni vente forcee."""
    raw_plan=pf.plan_orders;raw_execute=pf.execute
    def plan(state,picks,prices,ranked=None,entry_limit=None,day=None):
        if dd(state,prices)<.10:return raw_plan(state,picks,prices,ranked,entry_limit,day)
        reduced=[{**p,"qty":p["qty"]//2} for p in picks]
        with patch.object(config,"MAX_TOTAL_RISK_EUR",config.MAX_TOTAL_RISK_EUR/2),patch.object(config,"MAX_RISK_EUR",config.MAX_RISK_EUR/2):
            orders=raw_plan(state,reduced,prices,ranked,entry_limit,day)
        return [{**o,"research_risk_reduced":True} if o["side"]=="BUY" else o for o in orders]
    def execute(state,orders,prices,day=None,fx_rates=None):
        if dd(state,prices)<.10:return raw_execute(state,orders,prices,day,fx_rates)
        reduced=[{**o,"qty":o["qty"]//2} if o["side"]=="BUY" and not o.get("research_risk_reduced") else o for o in orders]
        with patch.object(config,"MAX_TOTAL_RISK_EUR",config.MAX_TOTAL_RISK_EUR/2),patch.object(config,"MAX_RISK_EUR",config.MAX_RISK_EUR/2):
            return raw_execute(state,reduced,prices,day,fx_rates)
    with patch.object(config,"DD_STOP",.15),patch.object(pf,"plan_orders",plan),patch.object(pf,"execute",execute):
        yield

def self_test():
    df.self_test();mf.self_test()
    f=pd.Series([100.,90.,110.],index=pd.to_datetime(["2018-01-02","2018-01-03","2019-01-02"]))
    m=metrics(f,100.)
    assert abs(m["max_drawdown"]+.1)<1e-8 and abs(m["net_return"]-.1)<1e-8
    raw=pd.DataFrame({"Open":[100.,110.],"Close":[100.,110.]},index=pd.to_datetime(["2018-01-02","2026-11-30"]))
    eq,meta=world(raw,1000.,pd.bdate_range(START,END))
    assert meta["shares"]==9 and abs(eq.iloc[0]-1000.)<1e-8 and abs(eq.iloc[-1]-1089.1)<1e-8
    print("Assertions continuite, capital annuel, ETF parts entieres et causalite OK",flush=True)

def log(name,m):
    print("CONTINUOUS_RESULT",json.dumps({"name":name,**m},ensure_ascii=False,allow_nan=False),flush=True)

def main():
    a=argparse.ArgumentParser();a.add_argument("--self-test",action="store_true");args=a.parse_args()
    self_test()
    if args.self_test:return
    requested=[t for t in config.WATCHLIST if t not in config.ETF_TICKERS]
    hist,selected,excluded=bt.download_history(requested,START,END,allow_partial=True)
    cov={"requested":len(requested),"included":len(selected),"excluded":excluded,"universe_sha256":hashlib.sha256("\n".join(sorted(selected)).encode()).hexdigest()}
    print("CONTINUOUS_COVERAGE",json.dumps(cov,ensure_ascii=False),flush=True)
    idx=pd.bdate_range(START,END)
    raw=data.fetch_histories(["CW8.PA"],start="2017-12-28",end="2026-12-01").get("CW8.PA")
    eqw,wmeta=world(raw,CAPITAL,idx);eqwh,hmeta=world(raw,CAPITAL/2,idx)
    series={"world":eqw};out={"world":{**metrics(eqw,CAPITAL),**wmeta,"avg_exposure":float(((eqw-wmeta["cash_residue_eur"])/eqw).mean())}}
    log("world",out["world"])
    monthly={t:mf.monthly_signals(hist[t]) for t in selected}
    tables={t:df.daily_levels(hist[t]) for t in selected}
    cache={};raw_mark=pf.mark
    with rsi.variant(None),mf.annotate(monthly),mf.restrict_entries(),patch.object(config,"MAX_BONUS_POSITIONS",0),patch.object(config,"MIN_CASH",0.),patch.object(config,"MIN_TECH_UPSIDE",.10):
        for name,capital,base,adaptive,compound,take,mode in SPECS:
            trace=[]
            def mark(state,prices,day=None):
                val=raw_mark(state,prices,day)
                trace.append((day,round(val,2),state["cash"],int(val<=state["peak"]*.90)))
                return val
            max_line=base*1.5 if compound else base
            with ExitStack() as st:
                st.enter_context(patch.object(config,"CAPITAL",capital))
                st.enter_context(bt.size_parameters(max_line,4,max_line*.10,capital*.10))
                st.enter_context(patch.object(config,"TAKE_PROFIT",take))
                st.enter_context(patch.object(pf,"mark",mark))
                if adaptive or compound:st.enter_context(adaptive_orders(base,adaptive,compound))
                if take==.20:st.enter_context(patch.object(pf,"planned_take_profit",ts.profit_threshold))
                if mode!="legacy":st.enter_context(df.follow_daily(tables,hist,mode))
                if name=="adaptive_reduced_risk":st.enter_context(reduced_risk())
                res=bt.replay(hist,selected,START,END,weekly_cache=cache,after_partial_only=True)
            tr=pd.DataFrame(trace,columns=["date","value","cash","below_10dd"])
            tr.index=pd.to_datetime(tr.date);values=tr.value
            assert values.index.equals(idx) and len(values)==len(idx)
            m={**{k:res[k] for k in KEYS},**metrics(values,capital),"capital_eur":capital,
               "days_below_10pct_drawdown":int(tr.below_10dd.sum()),"end_cash_eur":res["end_cash_eur"]}
            assert abs(m["final_eur"]-res["final_eur"])<.02 and abs(m["max_drawdown"]-res["max_drawdown"])<1e-8
            series[name]=values;out[name]=m;log(name,m)
            if name=="half_active_reference":
                mix=eqwh+values
                exposure=(eqwh-hmeta["cash_residue_eur"]+values-tr.cash)/mix
                m={**metrics(mix,CAPITAL),"capital_eur":CAPITAL,"avg_exposure":float(exposure.mean()),
                   "executed_buys":res["executed_buys"],"etf_initial_eur":10000.,"active_initial_eur":10000.,"etf_shares":hmeta["shares"],"fees_active_eur":res["fees_eur"]}
                series["hybrid_50_50"]=mix;out["hybrid_50_50"]=m;log("hybrid_50_50",m)
    pd.DataFrame(series).to_csv("continuous_equity.csv",index_label="date")
    Path("continuous_results.json").write_text(json.dumps({"start":str(START),"end":str(END),"source":"Yahoo Finance adjusted OHLCV","coverage":cov,"results":out,
        "limitations":["Capital jamais reinitialise entre 2018 et novembre 2026; titres actuels avec historique complet, exclusion des IPO recentes et des titres delistes; biais de survivance.",
        "Pas d'archives fondamentaux ou macro; filtres techniques precedemment explores. Risque du robot mesure a la cloture, jours sans cotation marques au dernier cours.",
        "ETF CW8 capitalisant en parts entieres, 0.1% frais a l'achat, poche 50/50 sans reequilibrage; compte actif 10k plafonds proportionnels. Aucun ordre reel, fiscalite et spread non inclus.",
        "Variantes predeclarees; historique deja en partie explore. Pas de preuve de rendement futur. Variante de reprise: seuil dur 15% au lieu de 10%, demi-taille et demi-risque nouveaux achats a partir de 10% de drawdown. Les gaps peuvent depasser les seuils."]},indent=2,ensure_ascii=False,allow_nan=False))
    print("CONTINUOUS_COMPLETE",flush=True)

if __name__=="__main__":main()
