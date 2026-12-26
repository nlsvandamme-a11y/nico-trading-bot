"""Comparaison du suivi SEULEMENT. Les entrees et stops initiaux ne changent pas."""
from contextlib import contextmanager, ExitStack
from pathlib import Path
from unittest.mock import patch
import argparse,json
import backtest as bt
import config, portfolio as pf, weekend_run as wr
import rsi60_research as rsi
import monthly_filter_research as mf
from exposure_rally_research import KEYS
from adaptive_sizing_research import WINDOWS,adaptive_orders,TOTAL_RISK
import technical_stop_research as ts

SPECS=(("reference_10","legacy",.10),
       ("control_20","legacy",.20),
       ("support_follow_20","support",.20),
       ("bollinger_follow_20","bollinger",.20),
       ("combined_follow_20","combined",.20))

@contextmanager
def follow_only(mode):
    raw_plan=pf.plan_orders;raw_execute=pf.execute;raw_exits=pf.session_exits
    week=[]
    def plan(state,picks,prices,ranked=None,entry_limit=None,day=None):
        week[:]=ranked or picks
        # Aucun changement d'entree, de quantite, de risque ou de stop initial.
        return raw_plan(state,picks,prices,ranked,entry_limit,day)
    def execute(state,orders,prices,day=None,fx_rates=None):
        previous={t:p["stop"] for t,p in state["positions"].items()}
        trades=raw_execute(state,orders,prices,day,fx_rates)
        # Apres demi-sortie, garder exclusivement le dernier niveau technique.
        # L'ancienne remise au prix de revient ne s'applique pas a ce mode.
        for tr in trades:
            t=tr["ticker"]
            if tr["side"]=="SELL" and tr.get("partial") and t in state["positions"] and t in previous:
                state["positions"][t]["stop"]=previous[t]
        return trades
    def exits(state,quotes,day):
        trades=raw_exits(state,quotes,day)
        for t,pos in state["positions"].items():
            high=quotes.get(t,{}).get("high")
            if pf.valid_price(high) and high>=ts.armed_threshold(pos):
                pos["research_armed"]=True
        return trades
    def trail(state,atrs,prices,after_partial_only=False):
        ts.tighten(state,week,prices,mode)
    with ExitStack() as st:
        for obj,key,value in [(pf,"plan_orders",plan),(pf,"execute",execute),
                              (pf,"session_exits",exits),(pf,"trail_stops",trail)]:
            st.enter_context(patch.object(obj,key,value))
        yield

def self_test():
    ts.self_test()
    r={"ticker":"X","score":99,"regime":"favorable","fx":1.,
       "f":{"price":100.,"price_eur":100.,"atr_eur":4.,"target":{"target_local":130.}},"qty":49,
       "research_levels":{"support":70.,"bb_mid":80.}}
    with bt.size_parameters(5000,4,500,TOTAL_RISK),patch.object(config,"MIN_TECH_UPSIDE",.10),patch.object(config,"MIN_CASH",0.):
        st=pf.new_state();base=pf.plan_orders(st,[r],{"X":100.},entry_limit=1,day=__import__("datetime").date(2025,1,3))
        with follow_only("combined"):
            same=pf.plan_orders(st,[r],{"X":100.},entry_limit=1,day=__import__("datetime").date(2025,1,3))
            assert same==base and len(same)==1 and same[0]["stop"]==92.
            trades=pf.execute(st,same,{"X":101.},"2025-01-06",{"X":1.})
            assert trades and st["positions"]["X"]["stop"]==93.
    print("Assertions : entree inchangee meme si support eloigne, suivi causal et stop non decroissant OK",flush=True)

def run(hist,selected,start,end):
    tables={t:ts.level_table(hist[t],end) for t in selected}
    monthly={t:mf.monthly_signals(hist[t]) for t in selected}
    cache={};rows=[]
    with rsi.variant(None),mf.annotate(monthly),mf.restrict_entries(),ts.annotate(tables),patch.object(config,"MAX_BONUS_POSITIONS",0),patch.object(config,"MIN_CASH",0.),patch.object(config,"MIN_TECH_UPSIDE",.10):
        for name,mode,take in SPECS:
            with ExitStack() as stack:
                stack.enter_context(bt.size_parameters(7500,4,750,TOTAL_RISK))
                stack.enter_context(patch.object(config,"TAKE_PROFIT",take))
                stack.enter_context(adaptive_orders(5000,True,True))
                if take==.20:stack.enter_context(patch.object(pf,"planned_take_profit",ts.profit_threshold))
                if mode!="legacy":stack.enter_context(follow_only(mode))
                res=bt.replay(hist,selected,start,end,weekly_cache=cache,after_partial_only=True)
            row={"name":name,"start":str(start),"end":str(end),"stop_follow":mode,"take_profit":take,**{k:res[k] for k in KEYS}}
            print("FOLLOW_RESULT",json.dumps(row,ensure_ascii=False,allow_nan=False),flush=True)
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
         "limitations":["Simulation seulement. ENTREE STRICTEMENT IDENTIQUE a la reference: stop min(2 ATR,10%), potentiel graphique >10%, filtres RSI/tendance/mensuel/indice; 4 lignes adaptatives 25% plafonnees 7500 EUR, moitie taille en regime mixte, risque estime global 2000 EUR.",
           "Reference: demi-sortie au premier des seuils objectif chartiste ou +10% net frais. Controle 20: demi-sortie a +20% net seulement, suivi ATR apres demi-sortie.",
           "Autres variantes: meme entree et meme demi-sortie +20% net que controle. A +10% net atteint, armer le suivi; nouvelle valeur au prochain vendredi connu. Pivots bas confirmes 2 semaines a gauche/droite parmi 26 confirmations recentes; Bollinger 20 semaines / 2 sigma, milieu ou bas sous cours; niveau le plus proche sous cours puis marge 0.1 ATR. Stop ne baisse jamais. Pas de remontage automatique au prix de revient apres demi-sortie; sorties score/MM40 conservees avant celle-ci.",
           "Un seuil +10% atteint ne garantit pas des gains verrouilles. Objectif chartiste >10% n'implique pas que +20% soit atteignable.",
           "Absence de fondamentaux/consensus et macro historiques, univers actuel et exclusions. Periodes deja explorees. Frais 0.1%, change approximatif, pas de spread/fiscalite. Gaps peuvent exceder risque estime."]}
    Path("technical_follow_"+a.window+".json").write_text(json.dumps(out,ensure_ascii=False,indent=2,allow_nan=False))
    print("RESULT_READY",flush=True)
if __name__=="__main__":main()
