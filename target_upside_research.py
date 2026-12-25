"""Comparaison des potentiels graphiques requis (10,15,20%) et demi-sorties.
Portefeuille fictif, sélection stricte identique hors seuil du potentiel.
Une cible graphique réelle, calculée sur le passé, reste obligatoire.
"""
from pathlib import Path
from unittest.mock import patch
from contextlib import ExitStack
import argparse,json,math
import numpy as np
import config,portfolio as pf,weekend_run as wr
import backtest as bt
import rsi60_research as rsi
import monthly_filter_research as mf
from exposure_rally_research import WINDOWS,KEYS

SIZES=((5000,4),(10000,2))
# seuil minimum d'achat, plafond de prise partielle
TARGETS=((.20,.20),(.15,.15),(.10,.10),(.10,.20))
STOP_CAP=.10
TOTAL_RISK=2000.

def self_test():
    initial=(config.MIN_TECH_UPSIDE,config.TAKE_PROFIT)
    for potential,take in TARGETS:
        with patch.object(config,"MIN_TECH_UPSIDE",potential),patch.object(config,"TAKE_PROFIT",take):
            assert not pf.target_pass(100.,100.*(1+potential))
            assert pf.target_pass(100.,100.*(1+potential)+.01)
            pos={"entry":100.,"target_eur":150.}
            assert math.isclose(pf.planned_take_profit(pos),100.*(1+take)*(1+pf.FEE)/(1-pf.FEE))
            pos["target_eur"]=100.*(1+potential)+.01
            assert math.isclose(pf.planned_take_profit(pos),min(pos["target_eur"],100.*(1+take)*(1+pf.FEE)/(1-pf.FEE)))
    assert initial==(config.MIN_TECH_UPSIDE,config.TAKE_PROFIT)
    print("Assertions : seuil d'achat strict, prise partielle et restauration OK",flush=True)

def run(hist,selected):
    tables={t:mf.monthly_signals(hist[t]) for t in selected}
    raw_mark=pf.mark
    result=[]
    with rsi.variant(None),mf.annotate(tables),mf.restrict_entries(),patch.object(config,"MAX_BONUS_POSITIONS",0),patch.object(config,"MIN_CASH",0.):
        base_build=wr.build_portfolio
        for start,end in WINDOWS:
            cache={}
            for line,cap in SIZES:
                for potential,take in TARGETS:
                    exposures=[];candidates=[]
                    def mark(state,prices,day=None):
                        val=raw_mark(state,prices,day)
                        exposures.append(1-state["cash"]/val if val>0 else 0)
                        return val
                    def count(rows):
                        picks=base_build(rows);candidates.append(len(picks));return picks
                    with ExitStack() as stack:
                        stack.enter_context(bt.size_parameters(line,cap,line*STOP_CAP,TOTAL_RISK))
                        stack.enter_context(patch.object(config,"MIN_TECH_UPSIDE",potential))
                        stack.enter_context(patch.object(config,"TAKE_PROFIT",take))
                        stack.enter_context(patch.object(pf,"mark",mark))
                        stack.enter_context(patch.object(wr,"build_portfolio",count))
                        res=bt.replay(hist,selected,start,end,weekly_cache=cache,after_partial_only=True)
                    item={"start":str(start),"end":str(end),"line_eur":line,"positions_max":cap,
                          "min_chart_upside":potential,"partial_take_cap":take,"initial_stop_cap":STOP_CAP,
                          "total_risk_eur":TOTAL_RISK,"days_above_90_pct":float(np.mean(np.asarray(exposures)>=.90)),
                          "average_weekly_candidates":float(np.mean(candidates)),"total_candidate_observations":sum(candidates),
                          **{k:res[k] for k in KEYS}}
                    print("TARGET_RESULT",json.dumps(item,ensure_ascii=False,allow_nan=False),flush=True)
                    result.append(item)
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--self-test",action="store_true");p.add_argument("--output",type=Path,default=Path("target_upside_result.json"))
    a=p.parse_args();self_test()
    if a.self_test:return
    requested=[t for t in config.WATCHLIST if t not in config.ETF_TICKERS]
    hist,selected,excluded=bt.download_history(requested,WINDOWS[0][0],WINDOWS[-1][1],allow_partial=True)
    print("COVERAGE",len(selected),len(requested),flush=True)
    out={"source":"Yahoo Finance OHLCV journalier ajuste","coverage":{"requested":len(requested),"included":len(selected),"excluded":excluded},
         "results":run(hist,selected),
         "limitations":["Toutes variantes avec le même univers, sélection mensuelle, RSI>60, tendance, MACD, score technique/momentum et cible chartiste calculée avant entrée.",
          "Capital fictif 20k EUR réinitialisé par fenêtre. Aucun ordre réel, aucun changement de production. Une entrée maximum par semaine; moitié vendue au plus bas entre objectif chartiste et plafond de profit net, puis stop suiveur. Stop initial min(2 ATR, 10%), risque global estimé 2k EUR; pas de réserve obligatoire ni levier.",
          "Assez de cash, de risque et de candidats requis; aucun taux d'investissement garanti. Le seuil de gain par ligne n'est pas le rendement annuel du portefeuille.",
          "Composition actuelle et données manquantes: biais de survivance; périodes déjà consultées, test exploratoire. Fondamentaux et macro indisponibles historiquement. Frais 0,1%, change approximé, pas de spread/fiscalité. Gaps peuvent dépasser les stops."]}
    a.output.write_text(json.dumps(out,ensure_ascii=False,indent=2,allow_nan=False));print("RESULT_READY",flush=True)

if __name__=="__main__":main()
