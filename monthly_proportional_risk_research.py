"""Recherche : tailles et budgets de risque proportionnels (simulation seule).
Mêmes signaux mensuels, mêmes sorties, pas de transaction ni publication de cours.
"""
from pathlib import Path
from datetime import date
from unittest.mock import patch
import argparse, json
import backtest as bt
import config
import monthly_filter_research as mf
import monthly_size_research as ms
import rsi60_research as rsi

SPECS=((1000,20,100),(2500,8,250),(5000,4,500))
TOTAL_RISK_CAPS=(400,1000,2000)
KEYS=ms.KEYS

def self_test():
    ms.self_test()
    baseline=(config.MAX_LINE_EUR, config.MAX_POSITIONS, config.MAX_RISK_EUR,
              config.MAX_TOTAL_RISK_EUR, config.MAX_BONUS_POSITIONS,config.MAX_WEIGHT)
    for line,cap,risk in SPECS:
        assert line*cap==config.CAPITAL and risk==line*.1
        for total in TOTAL_RISK_CAPS:
            with bt.size_parameters(line,cap,risk,total),patch.object(config,"MAX_BONUS_POSITIONS",0):
                assert (config.MAX_LINE_EUR,config.MAX_POSITIONS,config.MAX_RISK_EUR,
                        config.MAX_TOTAL_RISK_EUR,config.MAX_BONUS_POSITIONS,config.MAX_WEIGHT)==(line,cap,risk,total,0,line/config.CAPITAL)
    assert baseline==(config.MAX_LINE_EUR,config.MAX_POSITIONS,config.MAX_RISK_EUR,
                      config.MAX_TOTAL_RISK_EUR,config.MAX_BONUS_POSITIONS,config.MAX_WEIGHT)
    print("Assertions : risque proportionnel, plafonds globaux, restauration OK",flush=True)

def run(hist,selected,windows,archives=None,synthetic=False):
    tables={t:mf.monthly_signals(hist[t]) for t in selected}
    results=[]
    with rsi.variant(archives),mf.annotate(tables),mf.restrict_entries(),patch.object(config,"MAX_BONUS_POSITIONS",0):
        for start,end in windows:
            cache={}
            runs=[]
            for total in TOTAL_RISK_CAPS:
                for line,cap,risk in SPECS:
                    with bt.size_parameters(line,cap,risk,total):
                        r=bt.replay(hist,selected,start,end,archives,synthetic=synthetic,
                                    weekly_cache=cache,after_partial_only=True)
                    row={k:r[k] for k in KEYS}
                    runs.append(row)
                    print("SCENARIO",str(start),str(end),json.dumps(row,ensure_ascii=False,allow_nan=False),flush=True)
            results.append({"start":str(start),"end":str(end),"scenarios":runs})
    return results

def main():
    p=argparse.ArgumentParser(description=__doc__)
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--yahoo",action="store_true");mode.add_argument("--demo",action="store_true");mode.add_argument("--self-test",action="store_true")
    p.add_argument("--output",type=Path,default=Path("monthly_proportional_risk_result.json"))
    p.add_argument("--scores",type=Path)
    args=p.parse_args();self_test()
    if args.self_test:return
    requested=[t for t in config.WATCHLIST if t not in config.ETF_TICKERS]
    windows=mf.WINDOWS
    if args.demo:
        requested=[t for t in config.DEMO_WATCHLIST if t in requested]
        windows=((date(2025,1,1),date(2025,12,31)),)
        hist=bt.synthetic_data(requested,windows[0][0],windows[-1][1]);selected=requested;excluded={}
    else:
        hist,selected,excluded=bt.download_history(requested,windows[0][0],windows[-1][1],allow_partial=True)
    print(f"Couverture : {len(selected)}/{len(requested)}",flush=True)
    archives=bt.load_archives(args.scores)
    result={"data":"FICTIF" if args.demo else "Yahoo Finance OHLCV journalier ajuste",
            "model":"ARCHIVES_POINT_IN_TIME" if archives is not None else "PROXY_TECHNIQUE_MOMENTUM_SANS_FONDAMENTAUX",
            "coverage":{"requested":len(requested),"included":len(selected),"excluded":excluded},
            "capital_eur":config.CAPITAL,"specs":SPECS,"risk_total_caps":TOTAL_RISK_CAPS,
            "bonus_positions":0,"monthly_filter":True,"results":run(hist,selected,windows,archives,args.demo),
            "limitations":["Plafond de ligne, pas montant imposé ; le stop et les contraintes de risque peuvent limiter la taille réelle.",
                           "Risque initial estimé par ligne 10% du plafond, plafonds globaux 2%, 5%, 10% du capital initial (fixes en EUR) : pertes réelles non garanties.",
                           "Mêmes règles techniques et stop suiveur après demi-sortie, plafonds de positions stricts, bonus désactivé.",
                           "Univers actuel et exclusions historiques : biais de survivance. Actions uniquement, Nasdaq-100. 2026 incomplet et déjà consulté.",
                           "Pas d'archives fondamentales/consensus ni macro historiques ; proxy technique/momentum et cadence prudente.",
                           "Frais simulés 0,1% par ordre, spread et fiscalité absents, change approximé ; capital réinitialisé à chaque fenêtre. Toutes variantes définies avant calcul. Tests exploratoires, pas preuve de performance future."]}
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),flush=True)

if __name__=="__main__":main()
