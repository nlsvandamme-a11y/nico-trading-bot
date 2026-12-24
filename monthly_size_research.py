"""Comparaison des plafonds de ligne avec le filtre mensuel, risque inchangé.
Recherche fictive, aucune mutation du portefeuille ou de la production.
"""
from pathlib import Path
from datetime import date
from unittest.mock import patch
import argparse, json
import backtest as bt
import config
import monthly_filter_research as mf
import rsi60_research as rsi

SPECS=((1000,20),(2500,8),(5000,4))
RISK_LINE=100
RISK_TOTAL=400
KEYS=("final_eur","net_return","annualized_return","max_drawdown","executed_buys",
      "closed_trades","win_rate","partial_exits","avg_exposure","peak_exposure",
      "days_exposure_above_50_pct","mean_positions","avg_entry_eur",
      "annual_returns","weeks_with_candidates","weeks_with_buy_plan","fees_eur",
      "benchmarks_total_return_eur","calendar_years_target_met","full_calendar_years",
      "position_cap","line_budget_eur","risk_per_line_eur","risk_total_eur",
      "median_holding_days_closed","open_positions")

def self_test():
    mf.self_test()
    baseline=(config.MAX_LINE_EUR, config.MAX_POSITIONS, config.MAX_RISK_EUR,
              config.MAX_TOTAL_RISK_EUR, config.MAX_BONUS_POSITIONS,config.MAX_WEIGHT)
    for line,cap in SPECS:
        assert line*cap==config.CAPITAL
        with bt.size_parameters(line,cap,RISK_LINE,RISK_TOTAL),patch.object(config,"MAX_BONUS_POSITIONS",0):
            assert (config.MAX_LINE_EUR,config.MAX_POSITIONS,config.MAX_RISK_EUR,
                    config.MAX_TOTAL_RISK_EUR,config.MAX_BONUS_POSITIONS,config.MAX_WEIGHT)==(line,cap,RISK_LINE,RISK_TOTAL,0,line/config.CAPITAL)
    assert baseline==(config.MAX_LINE_EUR,config.MAX_POSITIONS,config.MAX_RISK_EUR,
                      config.MAX_TOTAL_RISK_EUR,config.MAX_BONUS_POSITIONS,config.MAX_WEIGHT)
    print("Assertions plafonds, risque constant et restauration : OK",flush=True)

def run(hist,selected,windows,archives=None,synthetic=False):
    tables={t:mf.monthly_signals(hist[t]) for t in selected}
    results=[]
    with rsi.variant(archives),mf.annotate(tables),mf.restrict_entries(),patch.object(config,"MAX_BONUS_POSITIONS",0):
        for start,end in windows:
            cache={}
            runs=[]
            for line,cap in SPECS:
                with bt.size_parameters(line,cap,RISK_LINE,RISK_TOTAL):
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
    p.add_argument("--output",type=Path,default=Path("monthly_size_result.json"))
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
            "capital_eur":config.CAPITAL,"risk_line_eur":RISK_LINE,"risk_total_eur":RISK_TOTAL,
            "bonus_positions":0,"monthly_filter":True,"results":run(hist,selected,windows,archives,args.demo),
            "limitations":["Plafond de ligne, pas montant imposé : le stop et les contraintes de risque peuvent limiter la taille réelle.",
                           "Risque initial estimé 100 EUR par ligne et 400 EUR au total pour les trois variantes ; limites non garanties en cas de gap.",
                           "Mêmes règles techniques et stop suiveur après demi-sortie, plafonds de positions stricts, bonus désactivé pour isoler les tailles.",
                           "Univers actuel et exclusions historiques : biais de survivance. Actions uniquement, Nasdaq-100. 2026 incomplet et déjà consulté.",
                           "Pas d'archives fondamentales/consensus ni macro historiques ; proxy technique/momentum et cadence prudente.",
                           "Frais simulés 0,1% par ordre, spread et fiscalité absents, change approximé ; capital réinitialisé à chaque fenêtre. Aucune preuve de performance future."]}
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),flush=True)

if __name__=="__main__":main()
