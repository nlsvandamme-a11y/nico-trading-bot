"""Comparaison d'exposition dans le moteur portefeuille FICTIF.
Taille des lignes et sélection sont comparées à budget de risque global égal.
Aucune obligation de détenir des titres et aucun ordre réel.
"""
from datetime import date
from contextlib import contextmanager, ExitStack
from pathlib import Path
from unittest.mock import patch
import argparse,json,math
import numpy as np
import pandas as pd
import backtest as bt
import config,portfolio as pf,weekend_run as wr,scoring
import monthly_filter_research as mf
import rsi60_research as rsi

WINDOWS=((date(2023,1,1),date(2024,12,31)),(date(2025,1,1),date(2026,11,30)))
# id, mode, budget ligne, nb lignes, stop initial plafond, budget risque global, réserve cash
SPECS=(
 ("reference","strict",5000,4,.10,1000,.05),
 ("strict_5k","strict",5000,4,.10,2000,0.),
 ("strict_10k","strict",10000,2,.10,2000,0.),
 ("rally_5k","rally",5000,4,.10,2000,0.),
 ("rally_6666","rally",20000/3,3,.10,2000,0.),
 ("rally_10k","rally",10000,2,.10,2000,0.),
 ("rally_5k_stop15","rally",5000,4,.15,2000,0.),
 ("rally_10k_stop15","rally",10000,2,.15,2000,0.),
)
# Objectif de sortie calculé au réel de l'ouverture. Ce n'est PAS une cible chartiste.
METHOD="Hypothese de recherche : prise de benefice +20% net, sans objectif chartiste valide"
KEYS=("final_eur","net_return","annualized_return","max_drawdown","executed_buys","closed_trades","win_rate","partial_exits",
      "avg_exposure","peak_exposure","days_exposure_above_50_pct","mean_positions","avg_entry_eur","median_holding_days_closed",
      "annual_returns","weeks_with_candidates","weeks_with_buy_plan","fees_eur","benchmarks_total_return_eur","open_positions",
      "calendar_years_target_met","full_calendar_years")

def take_ratio():
    return (1+config.TAKE_PROFIT)*(1+pf.FEE)/(1-pf.FEE)

def extended_rank(original):
    def rank(hist,universe,cutoff,archives,prepared=None,*other):
        rows=original(hist,universe,cutoff,archives,prepared,*other)
        stamp=pd.Timestamp(cutoff)
        out=[]
        for r in rows:
            t=r["ticker"]
            if prepared is not None and prepared.get(t) is not None and stamp in prepared[t][0].index:
                o=float(prepared[t][0].loc[stamp,"Open"])
            else:
                d=hist[t].loc[stamp-pd.Timedelta(days=6):stamp]
                o=float(d.Open.iloc[0]) if not d.empty else None
            gain=r["f"]["price"]/o-1 if pf.valid_price(o) else None
            out.append({**r,"weekly_gain":gain})
        return out
    return rank

def relaxed_candidates(ranked,stop):
    eligible=[]
    for r in ranked:
        f=r["f"];p=f["price_eur"];local=f["price"];atr=f["atr"]
        if not (r.get("regime") in ("favorable","mixte") and pf.valid_price(p) and pf.valid_price(local)
                and f["rsi"]>60 and atr/local>.05):continue
        # Classement a priori: volume et impulsion en premier, ancien score
        # technique/momentum ensuite, critère mensuel non obligatoire.
        confirmations=int(f["volume_ratio"]>=1.5)+int((r.get("weekly_gain") or 0)>=.03)
        score=r.get("score")
        if not scoring.valid(score):continue
        dist=p*stop
        q=min(int(config.MAX_LINE_EUR//(p*(1+pf.FEE))),int(config.MAX_RISK_EUR//dist))
        if q<config.MIN_ORDER_QTY:continue
        # Un seuil de prise de bénéfice explicite, non une estimation du potentiel.
        # Renseigné à la clôture pour la planification, recalé à l'exécution.
        target={"target_local":local*take_ratio(),"upside":take_ratio()-1,"method":METHOD}
        row={**r,"f":{**f,"atr_eur":dist/config.STOP_ATR_MULT,"target":target},
             "qty":q,"alloc":q*p*(1+pf.FEE),"stop":p-dist,"confirmations":confirmations}
        eligible.append(row)
    return sorted(eligible,key=lambda a:(-a["confirmations"],-a["score"],-int(a.get("monthly_ok",False)),a["ticker"]))

def retarget(orders,prices,fx_rates,stop):
    result=[]
    for o in orders:
        if o["side"]=="BUY" and o.get("target_method")==METHOD:
            p=prices.get(o["ticker"]);fx=(fx_rates or {}).get(o["ticker"],o.get("reference_fx"))
            if not pf.valid_price(p) or not pf.valid_price(fx):continue
            # Recalcul de la distance et du seuil de sortie au prix réellement
            # simulé à l'ouverture, jamais sur une bougie future.
            dist=p*stop
            o={**o,"risk_distance":dist,"stop":p-dist,"target_local":p/fx*take_ratio(),"target_eur":p*take_ratio(),
               "why":"Signal RSI/ATR; objectif de sortie +20% net (hypothese, non projection chartiste)"}
        result.append(o)
    return result

@contextmanager
def relaxed_mode(stop,raw_execute):
    def execute(state,orders,prices,day=None,fx_rates=None):
        return raw_execute(state,retarget(orders,prices,fx_rates,stop),prices,day,fx_rates)
    with patch.object(wr,"build_portfolio",lambda rows:relaxed_candidates(rows,stop)),patch.object(pf,"execute",execute):
        yield

def self_test():
    r={"ticker":"X","score":70,"regime":"favorable","weekly_gain":.04,"monthly_ok":False,"fx":1.,
       "f":{"price":100.,"price_eur":100.,"atr":6.,"atr_eur":6.,"rsi":65.,"volume_ratio":1.6,"target":None}}
    with bt.size_parameters(5000,4,500,2000):
        items=relaxed_candidates([r],.10)
        assert len(items)==1 and items[0]["stop"]==90 and items[0]["f"]["target"]["method"]==METHOD
        assert r["f"]["target"] is None
        assert not relaxed_candidates([{**r,"f":{**r["f"],"rsi":60}}],.1)
        assert not relaxed_candidates([{**r,"f":{**r["f"],"atr":5}}],.1)
    o={"side":"BUY","ticker":"X","target_method":METHOD,"reference_fx":.8}
    a=retarget([o],{"X":120.},{"X":.8},.15)[0]
    assert math.isclose(a["stop"],102) and math.isclose(a["target_local"]*.8,120*take_ratio())
    assert pf.target_pass(120,a["target_eur"])
    # Entrée et prise partielle dans le moteur existant, sans levier.
    with bt.size_parameters(5000,4,500,2000),patch.object(config,"MIN_CASH",0.):
        st=pf.new_state();p=relaxed_candidates([r],.1)
        orders=pf.plan_orders(st,p,{"X":100.},[r],entry_limit=1,day=date(2025,1,3))
        assert len(orders)==1
        exe=pf.execute(st,retarget(orders,{"X":101.},{"X":1.},.1),{"X":101.},"2025-01-06",{"X":1.})
        assert exe and st["positions"]["X"]["stop"]==90.9 and st["cash"]>=0
        pos=st["positions"]["X"];threshold=pf.planned_take_profit(pos,1.)
        assert math.isclose(threshold,101*take_ratio())
        qty=pos["qty"]
        pf.session_exits(st,{"X":{"open":101.,"low":100.,"high":threshold+.01,"fx":1.}},"2025-01-07")
        assert st["positions"]["X"]["half_taken"] and st["positions"]["X"]["qty"]==qty-qty//2
    print("Assertions : entree fictive, stop, objectif non chartiste, demi-sortie, cash OK",flush=True)

def run(hist,selected):
    tables={t:mf.monthly_signals(hist[t]) for t in selected}
    raw_execute=pf.execute;raw_mark=pf.mark
    result=[]
    with rsi.variant(None),mf.annotate(tables),patch.object(config,"MAX_BONUS_POSITIONS",0):
        with patch.object(bt,"rank_at",extended_rank(bt.rank_at)):
            for start,end in WINDOWS:
                cache={}
                for name,mode,line,cap,stop,total,reserve in SPECS:
                    exposures=[]
                    def mark(state,prices,day=None):
                        val=raw_mark(state,prices,day)
                        exposures.append(1-state["cash"]/val if val>0 else 0)
                        return val
                    with ExitStack() as stack:
                        stack.enter_context(bt.size_parameters(line,cap,line*stop,total))
                        stack.enter_context(patch.object(config,"MIN_CASH",reserve))
                        stack.enter_context(patch.object(pf,"mark",mark))
                        stack.enter_context(mf.restrict_entries() if mode=="strict" else relaxed_mode(stop,raw_execute))
                        res=bt.replay(hist,selected,start,end,weekly_cache=cache,after_partial_only=True)
                    item={"name":name,"mode":mode,"start":str(start),"end":str(end),"line_eur":line,
                          "positions_max":cap,"stop_initial_cap":stop,"total_risk_eur":total,"cash_reserve":reserve,
                          "days_exposure_above_90_pct":float(np.mean(np.asarray(exposures)>=.90)),**{k:res[k] for k in KEYS}}
                    print("EXPOSURE_RESULT",json.dumps(item,ensure_ascii=False,allow_nan=False),flush=True)
                    result.append(item)
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--self-test",action="store_true");p.add_argument("--output",type=Path,default=Path("exposure_rally_results.json"))
    a=p.parse_args();self_test()
    if a.self_test:return
    requested=[t for t in config.WATCHLIST if t not in config.ETF_TICKERS]
    hist,selected,excluded=bt.download_history(requested,WINDOWS[0][0],WINDOWS[-1][1],allow_partial=True)
    print("COVERAGE",len(selected),len(requested),flush=True)
    out={"coverage":{"requested":len(requested),"included":len(selected),"excluded":excluded},
         "source":"Yahoo Finance OHLCV journalier ajuste","results":run(hist,selected),
         "limitations":["Portefeuilles fictifs, capital initial 20k EUR reinitialise par fenetre, aucune transaction reelle ni fusion.",
           "Au maximum un nouvel achat hebdomadaire faute de macro historique. Regime indice, sorties score/MM40, limite DD 10%, pas de levier, demi-sortie et stop suiveur identiques.",
           "Strict: stop min(2 ATR,10%); rally: stop fixe 10/15%, RSI>60, ATR>5%, volume/impulsion et score de classement; cible +20% est seuil de sortie, pas projection chartiste. Retrait du filtre objectif et mensuel: variante experimentale.",
           "Reserve 0 dans variantes, budget risque global 2000 EUR marque au dernier prix. Stop et risque initial ne garantissent pas la perte maximale. Contrainte risque et drawdown peuvent maintenir du cash.",
           "Univers actuel, historique incomplet, composition survivante. 2025/26 deja explores; pas de test prospectif independant. Pas de fondamentaux ni consensus historiques, ni macro.", 
           "Frais 0,1% par ordre, change approxime, ni spread ni fiscalite. Calcule avec moteur et donnees existants, sans optimisation a posteriori."]}
    a.output.write_text(json.dumps(out,ensure_ascii=False,indent=2,allow_nan=False))
    print("RESULT_READY",flush=True)

if __name__=="__main__":main()
