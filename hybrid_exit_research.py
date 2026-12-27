"""Comparaison fictive du suivi, même réserve World et mêmes règles d'entrée."""
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
import argparse, hashlib, json
import pandas as pd
import backtest as bt
import config, data, portfolio as pf
import rsi60_research as rsi
import monthly_filter_research as mf
import daily_follow_research as df
import technical_stop_research as ts
from adaptive_sizing_research import adaptive_orders
from exposure_rally_research import KEYS
from continuous_world_research import START,END,CAPITAL,metrics,world
from etf_cash_reserve_research import prepare_etf, reserve_engine, self_test

# Comparaison pré-spécifiée : mêmes dates, mêmes cours, mêmes frais, même réserve.
SPECS=(
 ("hybride_reference_10",.10,"legacy"),
 ("hybride_controle_20",.20,"legacy"),
 ("hybride_stop_graphique_10_demivente_20",.20,"combined"),
)

def main():
    a=argparse.ArgumentParser();a.add_argument("--self-test",action="store_true");args=a.parse_args()
    self_test();df.self_test()
    if args.self_test:return
    requested=[t for t in config.WATCHLIST if t not in config.ETF_TICKERS]
    hist,selected,excluded=bt.download_history(requested,START,END,allow_partial=True)
    cov={"requested":len(requested),"included":len(selected),"excluded":excluded,"universe_sha256":hashlib.sha256("\n".join(sorted(selected)).encode()).hexdigest()}
    print("HYBRID_EXIT_COVERAGE",json.dumps(cov,ensure_ascii=False),flush=True)
    idx=pd.bdate_range(START,END)
    raw=data.fetch_histories(["CW8.PA"],start="2017-01-01",end="2026-12-01").get("CW8.PA")
    frame=prepare_etf(raw)
    eqw,wmeta=world(raw,CAPITAL,idx);series={"world":eqw}
    out={"world":{**metrics(eqw,CAPITAL),**wmeta}}
    monthly={t:mf.monthly_signals(hist[t]) for t in selected}
    tables={t:df.daily_levels(hist[t]) for t in selected}
    cache={}
    with rsi.variant(None),mf.annotate(monthly),mf.restrict_entries(),patch.object(config,"MAX_BONUS_POSITIONS",0),patch.object(config,"MIN_CASH",0.),patch.object(config,"MIN_TECH_UPSIDE",.10):
        for name,take,follow in SPECS:
            trace=[];etf_trades=[]
            with ExitStack() as st:
                st.enter_context(bt.size_parameters(7500,4,750,2000))
                st.enter_context(patch.object(config,"TAKE_PROFIT",take))
                st.enter_context(adaptive_orders(5000,True,True))
                st.enter_context(reserve_engine(frame,"always","portfolio",trace,etf_trades))
                if take==.20:st.enter_context(patch.object(pf,"planned_take_profit",ts.profit_threshold))
                if follow!="legacy":st.enter_context(df.follow_daily(tables,hist,follow))
                res=bt.replay(hist,selected,START,END,weekly_cache=cache,after_partial_only=True)
            tr=pd.DataFrame(trace,columns=["date","value","cash","etf","stocks","stock_only_equity","stock_dd_gate","global_dd_gate"])
            tr.index=pd.to_datetime(tr.date);v=tr.value
            assert v.index.equals(idx) and abs(float(v.iloc[-1])-res["final_eur"])<.02
            m={**{k:res[k] for k in KEYS},**metrics(v,CAPITAL),"take_profit":take,"follow":follow,
               "avg_exposure":float((1-tr.cash/v).mean()),"avg_stock_exposure":float((tr.stocks/v).mean()),
               "avg_etf_exposure":float((tr.etf/v).mean()),"etf_fees_eur":round(sum(x["fee"] for x in etf_trades),2),
               "etf_trades":len(etf_trades),"global_guard_days":int(tr.global_dd_gate.sum())}
            assert abs(m["max_drawdown"]-res["max_drawdown"])<1e-8
            series[name]=v;out[name]=m
            print("HYBRID_EXIT_RESULT",json.dumps({"name":name,**m},ensure_ascii=False,allow_nan=False),flush=True)
    pd.DataFrame(series).to_csv("hybrid_exit_equity.csv",index_label="date")
    Path("hybrid_exit_results.json").write_text(json.dumps({"start":str(START),"end":str(END),"coverage":cov,"results":out,
        "limitations":["Fictif; CW8 proxy World, univers actuel et exclusions (biais de survivance), données ajustées, fondamentaux/macro absents.",
        "Entrées hebdomadaires identiques et réserve ETF toujours investie; quatre lignes, budget 25% plafonné à 7 500 EUR, moitié en marché mixte, garde globale -10%.",
        "Référence: moitié au premier des seuils objectif chartiste ou +10% net, puis ATR hebdomadaire. Contrôle: moitié à +20% net seulement puis ATR. Variante: à +10% net atteint, actualiser chaque clôture le stop sur support récent confirmé ou Bollinger (20 jours, 2 sigma), niveau inférieur au cours avec marge 0,1 ATR; jamais rétroactif ni décroissant. Demi-sortie à +20% net, suivi maintenu.",
        "0,1% frais par ordre; pas de fiscalité, spread ni délai de règlement. Historique déjà exploré, pas de preuve de rendement futur."]},indent=2,ensure_ascii=False,allow_nan=False))
    print("HYBRID_EXIT_COMPLETE",flush=True)
if __name__=="__main__":main()
