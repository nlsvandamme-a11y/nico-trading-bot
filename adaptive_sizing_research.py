"""Recherche isolee: tailles des lignes et exposition adaptative, portefeuille fictif."""
from contextlib import contextmanager, ExitStack
from datetime import date
from pathlib import Path
from unittest.mock import patch
import argparse, json, math
import numpy as np
import backtest as bt
import config, portfolio as pf, weekend_run as wr
import rsi60_research as rsi
import monthly_filter_research as mf
from exposure_rally_research import KEYS

WINDOWS={
 "early":(date(2018,1,1),date(2020,12,31)),
 "development":(date(2023,1,1),date(2024,12,31)),
 "recent":(date(2025,1,1),date(2026,11,30)),
}
# Seuils et scenarios fixes avant execution; capital fictif 20k reinitialise par fenetre.
# (nom, budget nominal par ligne, limite de positions, regime, capitalisation)
SPECS=(
 ("fixed_2000",2000,10,False,False),
 ("fixed_2500",2500,8,False,False),
 ("fixed_4000",4000,5,False,False),
 ("fixed_5000",5000,4,False,False),
 ("regime_5000",5000,4,True,False),
 ("compound_5000",5000,4,False,True),
 ("regime_compound_5000",5000,4,True,True),
)
TOTAL_RISK=2000.
TARGET=.10
STOP_CAP=.10

def line_budget(base,eq,regime,adaptive,compound):
    # Reinvestissement et reduction symetrique en cas de perte. Pas de levier.
    nominal=min(1.5*base,base*max(0.,eq)/config.CAPITAL) if compound else base
    return nominal*(.5 if adaptive and regime=="mixte" else 1.)

def resize(p,limit):
    px=p["f"]["price_eur"];dist=config.STOP_ATR_MULT*p["f"]["atr_eur"]
    qty=min(p["qty"],int(limit//(px*(1+pf.FEE))),int((limit*STOP_CAP)//dist))
    return {**p,"qty":qty,"alloc":qty*px*(1+pf.FEE),"research_line_budget":limit}

@contextmanager
def adaptive_orders(base,adaptive,compound):
    original_plan=pf.plan_orders
    original_execute=pf.execute
    def plan(state,picks,prices,ranked=None,entry_limit=None,day=None):
        eq=pf.equity(state,prices)
        resized=[resize(p,line_budget(base,eq,p.get("regime"),adaptive,compound)) for p in picks]
        resized=[p for p in resized if p["qty"]>=config.MIN_ORDER_QTY]
        limits={p["ticker"]:p["research_line_budget"] for p in resized}
        orders=original_plan(state,resized,prices,ranked,entry_limit,day)
        return [{**o,"research_line_budget":limits[o["ticker"]]} if o["side"]=="BUY" else o for o in orders]
    def execute(state,orders,prices,day=None,fx_rates=None):
        out=[]
        for o in rsi.cap_at_open(orders,prices):
            if o["side"]=="BUY" and "research_line_budget" in o:
                px=prices.get(o["ticker"]);dist=o.get("risk_distance")
                if not pf.valid_price(px) or not pf.valid_price(dist):continue
                limit=o["research_line_budget"]
                q=min(o["qty"],int(limit//(px*(1+pf.FEE))),int((limit*STOP_CAP)//dist))
                if q<config.MIN_ORDER_QTY:continue
                o={**o,"qty":q}
            out.append(o)
        return original_execute(state,out,prices,day,fx_rates)
    with patch.object(pf,"plan_orders",plan),patch.object(pf,"execute",execute):
        yield

def self_test():
    assert line_budget(5000,20000,"favorable",True,True)==5000
    assert line_budget(5000,20000,"mixte",True,False)==2500
    assert line_budget(5000,24000,"mixte",True,True)==3000
    assert line_budget(5000,16000,"favorable",False,True)==4000
    assert line_budget(5000,40000,"favorable",False,True)==7500
    p={"ticker":"X","score":99,"regime":"mixte","fx":1.,
       "f":{"price":100.,"price_eur":100.,"atr_eur":4.,"target":{"target_local":130.}},"qty":49}
    with bt.size_parameters(5000,4,500,TOTAL_RISK),patch.object(config,"MIN_TECH_UPSIDE",TARGET),patch.object(config,"MIN_CASH",0.),adaptive_orders(5000,True,False):
        st=pf.new_state();orders=pf.plan_orders(st,[p],{"X":100.},entry_limit=1,day=date(2025,1,3))
        assert len(orders)==1 and orders[0]["qty"]==24 and orders[0]["research_line_budget"]==2500
        trades=pf.execute(st,orders,{"X":110.},"2025-01-06",{"X":1.})
        assert len(trades)==1 and st["positions"]["X"]["cost"]<=2500. and st["cash"]>=0.
        assert (st["positions"]["X"]["entry"]-st["positions"]["X"]["stop"])*st["positions"]["X"]["qty"]<=250.
    print("Assertions: tailles regime/capital, limite au prix ouverture, risque, cash OK",flush=True)

def run(hist,selected,start,end):
    tables={t:mf.monthly_signals(hist[t]) for t in selected}
    cache={};rows=[];raw_mark=pf.mark
    with rsi.variant(None),mf.annotate(tables),mf.restrict_entries(),patch.object(config,"MAX_BONUS_POSITIONS",0),patch.object(config,"MIN_CASH",0.),patch.object(config,"MIN_TECH_UPSIDE",TARGET),patch.object(config,"TAKE_PROFIT",TARGET):
        for name,base,cap,adaptive,compound in SPECS:
            exposures=[]
            def mark(state,prices,day=None):
                val=raw_mark(state,prices,day)
                exposures.append(1-state["cash"]/val if val>0 else 0)
                return val
            # Plafond de construction des candidats; budget individuel recalcule
            # a la planification, puis quantite revalidee a l'ouverture.
            max_line=base*1.5 if compound else base
            with ExitStack() as stack:
                stack.enter_context(bt.size_parameters(max_line,cap,max_line*STOP_CAP,TOTAL_RISK))
                stack.enter_context(patch.object(pf,"mark",mark))
                if adaptive or compound:
                    stack.enter_context(adaptive_orders(base,adaptive,compound))
                result=bt.replay(hist,selected,start,end,weekly_cache=cache,after_partial_only=True)
            row={"name":name,"start":str(start),"end":str(end),"line_nominal_eur":base,
                 "positions_max":cap,"regime_half_size":adaptive,"compound":compound,
                 "days_above_90_pct":float(np.mean(np.asarray(exposures)>=.90)),
                 **{k:result[k] for k in KEYS}}
            print("SIZE_RESULT",json.dumps(row,ensure_ascii=False,allow_nan=False),flush=True)
            rows.append(row)
    return rows

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--window",choices=list(WINDOWS),default="recent")
    a=p.parse_args();self_test()
    if a.self_test:return
    start,end=WINDOWS[a.window]
    requested=[t for t in config.WATCHLIST if t not in config.ETF_TICKERS]
    hist,selected,excluded=bt.download_history(requested,start,end,allow_partial=True)
    print("COVERAGE",a.window,len(selected),len(requested),flush=True)
    out={"window":a.window,"source":"Yahoo Finance ajustee OHLCV",
         "coverage":{"requested":len(requested),"included":len(selected),"excluded":excluded},
         "results":run(hist,selected,start,end),
         "limitations":["Simulation seulement. Potentiel chartiste strictement >10%, demi-sortie au premier des seuils (objectif graphique ou +10% net frais), stop suiveur ensuite.",
           "Filtres RSI>60, tendance, MACD, score technique/momentum, filtre mensuel et indice, une entree max par semaine sans macro. Stop initial min(2 ATR,10%); risque global estime 2000 EUR identique. Aucune reserve imposee, aucun levier, arret nouvelles entrees au DD 10%.",
           "Regime mixte: taille divisee par deux, favorable: taille pleine. Capitalisation: ligne 25% de la valorisation a la planification plafonnee a 7500 EUR, reduite de moitie en mixte si scenario combine; risque global reste fixe.",
           "Univers actuel, historique incomplet; survivance et selection. 2018-2020 periode anterieure aux recherches precedentes, mais non test prospectif ni univers historique exact. Couverture peut differer par fenetre.",
           "Pas de fondamentaux/consensus ni macro historiques. Frais simules 0.1%, change approximatif, pas de spread/fiscalite. Pertes au gap potentiellement superieures au stop."]}
    Path("adaptive_sizing_"+a.window+".json").write_text(json.dumps(out,ensure_ascii=False,indent=2,allow_nan=False))
    print("RESULT_READY",flush=True)

if __name__=="__main__":main()
