"""Diagnostic cible apres le test continu : exposition et reprise. Fictif uniquement."""
from contextlib import contextmanager, ExitStack
from pathlib import Path
from unittest.mock import patch
import argparse, hashlib, json
import numpy as np
import pandas as pd
import backtest as bt
import config, portfolio as pf, weekend_run as wr
import rsi60_research as rsi
import monthly_filter_research as mf
import technical_stop_research as ts
import daily_follow_research as df
from adaptive_sizing_research import adaptive_orders
from exposure_rally_research import KEYS
from continuous_world_research import START,END,CAPITAL,metrics,reduced_risk

# Une seule variante de filtre mensuel fixee a priori. Le RSI, le signal
# hebdomadaire, le potentiel, l'entree et le stop initial restent inchanges.
SPECS=(
 ("reference_10",False,.10,"legacy",False),
 ("control20_recovery",False,.20,"legacy",True),
 ("support20_recovery",False,.20,"support",True),
 ("reference10_relaxed",True,.10,"legacy",False),
 ("support20_relaxed_recovery",True,.20,"support",True),
)

def relaxed_monthly(frame):
    c=frame.Close.copy()
    c.index=pd.DatetimeIndex(c.index).tz_localize(None).to_period("M")
    m=c.sort_index().groupby(level=0).last()
    if m.empty:return pd.Series(dtype=bool)
    m=m.reindex(pd.period_range(m.index.min(),m.index.max(),freq="M"))
    # Tendance haussiere simple: MM5 au-dessus MM10 et cours au-dessus MM10.
    # Supprime seulement la cassure du plus-haut 6 mois et 3 hausses consecutives.
    return (m>m.rolling(10).mean()) & (m.rolling(5).mean()>m.rolling(10).mean()) & m.rolling(10).count().eq(10)

@contextmanager
def annotate_relaxed(tables):
    raw=bt.rank_at
    def rank(hist,universe,cutoff,*args,**kwargs):
        month=mf.latest_complete_month(cutoff)
        return [{**r,"research_relaxed_monthly":bool(tables[r["ticker"]].get(month,False))}
                for r in raw(hist,universe,cutoff,*args,**kwargs)]
    with patch.object(bt,"rank_at",rank):yield

@contextmanager
def filter_monthly(relaxed):
    raw=wr.build_portfolio
    key="research_relaxed_monthly" if relaxed else "monthly_ok"
    with patch.object(wr,"build_portfolio",lambda rows:raw([r for r in rows if r.get(key) is True])):yield

def self_test():
    df.self_test();mf.self_test()
    f=pd.DataFrame({"Close":[100,101,102,103,104,105,106,108,109,108,111,113]},index=pd.date_range("2020-01-31",periods=12,freq="ME"))
    out=relaxed_monthly(f);assert not out.iloc[8] and out.iloc[-1]
    assert out.iloc[-1]==relaxed_monthly(f.iloc[:-1].copy().reindex(f.index).assign(Close=f.Close)).iloc[-1]
    assert mf.latest_complete_month(pd.Timestamp("2020-12-11")).month==11
    with patch.object(wr,"build_portfolio",lambda x:x),filter_monthly(True):
        assert len(wr.build_portfolio([{"research_relaxed_monthly":True},{"monthly_ok":True}]))==1
    print("Assertions : filtre causal, dernier mois clos, selection isolee OK",flush=True)

def main():
    a=argparse.ArgumentParser();a.add_argument("--self-test",action="store_true");args=a.parse_args()
    self_test()
    if args.self_test:return
    requested=[t for t in config.WATCHLIST if t not in config.ETF_TICKERS]
    hist,selected,excluded=bt.download_history(requested,START,END,allow_partial=True)
    cov={"requested":len(requested),"included":len(selected),"excluded":excluded,"universe_sha256":hashlib.sha256("\n".join(sorted(selected)).encode()).hexdigest()}
    print("IMPROVEMENT_COVERAGE",json.dumps(cov,ensure_ascii=False),flush=True)
    monthly={t:mf.monthly_signals(hist[t]) for t in selected}
    relaxed={t:relaxed_monthly(hist[t]) for t in selected}
    tables={t:df.daily_levels(hist[t]) for t in selected}
    cache={};raw_mark=pf.mark;out={};series={}
    with rsi.variant(None),mf.annotate(monthly),annotate_relaxed(relaxed),patch.object(config,"MAX_BONUS_POSITIONS",0),patch.object(config,"MIN_CASH",0.),patch.object(config,"MIN_TECH_UPSIDE",.10):
        for name,soft,take,mode,recover in SPECS:
            trace=[]
            def mark(state,prices,day=None):
                val=raw_mark(state,prices,day)
                trace.append((day,round(val,2),state["cash"],int(val<=state["peak"]*.90)))
                return val
            with ExitStack() as st:
                st.enter_context(bt.size_parameters(7500,4,750,2000))
                st.enter_context(patch.object(config,"TAKE_PROFIT",take))
                st.enter_context(patch.object(pf,"mark",mark))
                st.enter_context(adaptive_orders(5000,True,True))
                st.enter_context(filter_monthly(soft))
                if take==.20:st.enter_context(patch.object(pf,"planned_take_profit",ts.profit_threshold))
                if mode!="legacy":st.enter_context(df.follow_daily(tables,hist,mode))
                if recover:st.enter_context(reduced_risk())
                res=bt.replay(hist,selected,START,END,weekly_cache=cache,after_partial_only=True)
            tr=pd.DataFrame(trace,columns=["date","value","cash","below_10dd"]);tr.index=pd.to_datetime(tr.date);values=tr.value
            assert values.index.equals(pd.bdate_range(START,END))
            m={**{k:res[k] for k in KEYS},**metrics(values,CAPITAL),
               "days_below_10pct_drawdown":int(tr.below_10dd.sum()),"end_cash_eur":res["end_cash_eur"],
               "relaxed_monthly":soft,"recovery":recover,"take_profit":take}
            assert abs(m["final_eur"]-res["final_eur"])<.02 and abs(m["max_drawdown"]-res["max_drawdown"])<1e-8
            series[name]=values;out[name]=m
            print("IMPROVEMENT_RESULT",json.dumps({"name":name,**m},ensure_ascii=False,allow_nan=False),flush=True)
    pd.DataFrame(series).to_csv("improvement_equity.csv",index_label="date")
    Path("improvement_results.json").write_text(json.dumps({"start":str(START),"end":str(END),"coverage":cov,"results":out,
        "limitations":["Fictif, univers actuel historique incomplet; test post hoc des defauts identifies, pas de validation independante.",
            "Reprise: demi-taille et demi-plafond de risque des nouveaux achats a partir de -10% du sommet, blocage dur a -15%. Le seuil ne garantit pas la perte maximale et peut immobiliser le portefeuille.",
            "Filtre mensuel assoupli: cours au-dessus MM10 et MM5 au-dessus MM10 des mois clos, au lieu de trois hausses consecutives et cassure du plus-haut 6 mois. Tous les autres filtres conserves.",
            "Pas de fondamentaux ni macro historiques, frais 0.1%, change approximatif, pas de spread/fiscalite."]},indent=2,ensure_ascii=False,allow_nan=False))
    print("IMPROVEMENT_COMPLETE",flush=True)

if __name__=="__main__":main()
