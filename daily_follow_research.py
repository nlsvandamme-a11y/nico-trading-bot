"""Test de suivi journalier seulement, entrees hebdomadaires et stop initial inchanges."""
from contextlib import contextmanager, ExitStack
from datetime import date
from pathlib import Path
from unittest.mock import patch
import argparse,json
import numpy as np
import pandas as pd
import backtest as bt
import config, indicators, portfolio as pf
import rsi60_research as rsi
import monthly_filter_research as mf
from exposure_rally_research import KEYS
from adaptive_sizing_research import WINDOWS,adaptive_orders,TOTAL_RISK
import technical_stop_research as ts

SPECS=(("reference_10","legacy",.10),("control_20","legacy",.20),
       ("support_daily_20","support",.20),("bollinger_daily_20","bollinger",.20),
       ("combined_daily_20","combined",.20))

def daily_levels(frame):
    """Support : creux dont deux seances a droite confirment deux seances a gauche.
    Ne devient visible qu'a la cloture de la deuxieme seance de confirmation.
    Bollinger 20 seances / 2 ecarts-types. Historique purement causal."""
    l=frame.Low;c=frame.Close
    pivot=l.where((l<l.shift(1))&(l<=l.shift(2))&(l<l.shift(-1))&(l<=l.shift(-2)))
    confirmed=pivot.shift(2).to_numpy(dtype=float)
    padded=np.pad(confirmed,(25,0),constant_values=np.nan)
    window=np.lib.stride_tricks.sliding_window_view(padded,26)
    good=np.isfinite(window)&(window<c.to_numpy(dtype=float)[:,None])
    recent=np.where(good,window,-np.inf).max(axis=1)
    recent=np.where(np.isfinite(recent),recent,np.nan)
    mid=c.rolling(20).mean();lower=mid-2*c.rolling(20).std(ddof=0)
    return pd.DataFrame({"support":recent,"bb_mid":mid,"bb_low":lower,
                         "price":c,"atr":indicators.atr(frame)},index=frame.index)

def follow_daily_position(pos,t,day,quote,tables,hist,mode):
    high=quote.get("high")
    # Seuil observe dans la seance terminee, pas de stop retroactif.
    if pf.valid_price(high) and high>=ts.armed_threshold(pos):
        pos["research_armed"]=True
    if not (pos.get("research_armed") or pos.get("half_taken")):return
    table=tables.get(t);stamp=pd.Timestamp(day)
    if table is None or stamp not in table.index:return
    q=quote.get("close");fx=bt.fx_at(hist,t,date.fromisoformat(day))
    if not pf.valid_price(q) or not pf.valid_price(fx):return
    r=table.loc[stamp]
    row={"f":{"price":float(r["price"]),"atr":float(r["atr"])},
         "research_levels":{k:float(r[k]) for k in ("support","bb_mid","bb_low")}}
    level=ts.choose_level(row,mode)
    if level is None:return
    stop=level[0]*fx
    if pos["stop"]<stop<q:
        pos["stop"]=stop;pos["research_stop_method"]=level[1]
        pos["research_stop_date"]=day

@contextmanager
def follow_daily(tables,hist,mode):
    raw_execute=pf.execute;raw_exits=pf.session_exits
    def execute(state,orders,prices,day=None,fx_rates=None):
        previous={t:p["stop"] for t,p in state["positions"].items()}
        trades=raw_execute(state,orders,prices,day,fx_rates)
        # Apres demi-sortie, seule la structure graphique peut changer le stop.
        for tr in trades:
            t=tr["ticker"]
            if tr["side"]=="SELL" and tr.get("partial") and t in state["positions"] and t in previous:
                state["positions"][t]["stop"]=previous[t]
        return trades
    def exits(state,quotes,day):
        trades=raw_exits(state,quotes,day)
        # Le nouveau stop est connu a la cloture et n'agit que le prochain jour.
        for t,pos in state["positions"].items():
            if t in quotes:follow_daily_position(pos,t,day,quotes[t],tables,hist,mode)
        return trades
    with ExitStack() as st:
        st.enter_context(patch.object(pf,"execute",execute))
        st.enter_context(patch.object(pf,"session_exits",exits))
        # Desactiver uniquement le stop suiveur hebdomadaire ATR dans cette variante.
        st.enter_context(patch.object(pf,"trail_stops",lambda *a,**kw:None))
        yield

def self_test():
    ix=pd.bdate_range("2020-01-01",periods=35)
    w=pd.DataFrame({"Open":120.,"High":125.,"Low":115.,"Close":120.,"Volume":100.},index=ix)
    w.loc[ix[25],"Low"]=105.
    a=daily_levels(w);b=daily_levels(w.loc[:ix[27]])
    assert pd.isna(a.loc[ix[26],"support"]) and a.loc[ix[27],"support"]==105.
    assert a.loc[ix[27],"support"]==b.loc[ix[27],"support"]
    assert a.loc[ix[27],"bb_mid"]==120.
    # Le bas du jour est sous le FUTUR stop mais au-dessus du stop courant.
    # La protection ne se declenche pas retroactivement.
    t="X.PA";day="2025-01-07";next_day="2025-01-08"
    table=pd.DataFrame({"price":[109.],"atr":[10.],"support":[105.],"bb_mid":[100.],"bb_low":[90.]},index=[pd.Timestamp(day)])
    state=pf.new_state();state["positions"][t]={"qty":10,"entry":100.,"stop":90.,"cost":1001.,"last_price":100.,"half_taken":False,"target_eur":130.}
    with patch.object(pf,"planned_take_profit",ts.profit_threshold),follow_daily({t:table},{},"support"):
        trades=pf.session_exits(state,{t:{"open":100.,"low":92.,"high":112.,"close":109.,"fx":1.}},day)
        assert not trades and state["positions"][t]["stop"]==104. and state["positions"][t]["research_armed"]
        trades=pf.session_openings(state,[],{t:{"open":103.}},next_day)
        assert len(trades)==1 and trades[0]["price"]==103. and t not in state["positions"]
    # Ne pas remonter le stop avant +10%; l'absence de support ne cree aucun stop.
    p={"entry":100.,"stop":90.}
    follow_daily_position(p,t,day,{"high":109.,"close":108.},{t:table},{},"support")
    assert p["stop"]==90. and not p.get("research_armed")
    print("Assertions : causalite des niveaux, armement +10%, stop actif seance suivante OK",flush=True)

def run(hist,selected,start,end):
    tables={t:daily_levels(hist[t]) for t in selected}
    monthly={t:mf.monthly_signals(hist[t]) for t in selected}
    cache={};rows=[]
    with rsi.variant(None),mf.annotate(monthly),mf.restrict_entries(),patch.object(config,"MAX_BONUS_POSITIONS",0),patch.object(config,"MIN_CASH",0.),patch.object(config,"MIN_TECH_UPSIDE",.10):
        for name,mode,take in SPECS:
            with ExitStack() as stack:
                stack.enter_context(bt.size_parameters(7500,4,750,TOTAL_RISK))
                stack.enter_context(patch.object(config,"TAKE_PROFIT",take))
                stack.enter_context(adaptive_orders(5000,True,True))
                if take==.20:stack.enter_context(patch.object(pf,"planned_take_profit",ts.profit_threshold))
                if mode!="legacy":stack.enter_context(follow_daily(tables,hist,mode))
                res=bt.replay(hist,selected,start,end,weekly_cache=cache,after_partial_only=True)
            row={"name":name,"start":str(start),"end":str(end),"stop_follow":mode,"take_profit":take,**{k:res[k] for k in KEYS}}
            print("DAILY_RESULT",json.dumps(row,ensure_ascii=False,allow_nan=False),flush=True)
            rows.append(row)
    return rows

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--self-test",action="store_true")
    p.add_argument("--window",choices=list(WINDOWS),default="recent");a=p.parse_args()
    self_test()
    if a.self_test:return
    start,end=WINDOWS[a.window]
    requested=[t for t in config.WATCHLIST if t not in config.ETF_TICKERS]
    hist,selected,excluded=bt.download_history(requested,start,end,allow_partial=True)
    print("COVERAGE",a.window,len(selected),len(requested),flush=True)
    out={"window":a.window,"source":"Yahoo Finance OHLCV ajuste",
         "coverage":{"requested":len(requested),"included":len(selected),"excluded":excluded},
         "results":run(hist,selected,start,end),
         "limitations":["Simulation seulement. Critere achat, taille et stop initial STRICTEMENT identiques a la reference: stop min(2 ATR hebdomadaire,10%), potentiel graphique >10%, RSI/tendance/mensuel/indice; 4 lignes adaptatives 25% plafonnees a 7500 EUR, moitie taille en regime mixte; risque global estime 2000 EUR.",
           "Reference: demi-sortie au premier des seuils objectif chartiste ou +10% net frais. Controle 20: demi-sortie uniquement +20% net, suivi ATR apres demi-sortie.",
           "Variantes quotidiennes: armement a +10% net touche en seance, suivi a chaque cloture, nouveau stop applicable a la seance suivante. Support = pivot bas confirme deux seances a gauche et a droite dans 26 confirmations recentes; Bollinger 20 seances et 2 sigma, milieu ou bas sous cours; niveau le plus proche sous cours puis marge 0.1 ATR JOURNALIER. Stop jamais baisse, pas de remontage automatique au prix de revient apres demi-sortie. Moitie vendue a +20% net; sorties score/MM40 conservees avant celle-ci.",
           "Seuil +10% ne garantit pas la securisation effective d'un gain; cible chartiste >10% ne garantit pas +20%.",
           "Univers actuel, exclusions, periodes deja explorees. Pas de fondamentaux ni macro historiques. Frais 0.1%, change approximatif, pas de spread/fiscalite. Pertes au gap potentiellement superieures au stop."]}
    Path("daily_follow_"+a.window+".json").write_text(json.dumps(out,ensure_ascii=False,indent=2,allow_nan=False))
    print("RESULT_READY",flush=True)
if __name__=="__main__":main()
