"""Comparaison des stops techniques sur portefeuille fictif. Aucun ordre reel."""
from contextlib import contextmanager, ExitStack
from datetime import date
from pathlib import Path
from unittest.mock import patch
import argparse,json,math
import numpy as np
import pandas as pd
import backtest as bt
import config, indicators, portfolio as pf, weekend_run as wr
import rsi60_research as rsi
import monthly_filter_research as mf
from exposure_rally_research import KEYS
from adaptive_sizing_research import WINDOWS,adaptive_orders,TOTAL_RISK

# Reference = variante retenue precedente, memes tailles adaptatives.
SPECS=(
 ("reference_10","legacy",.10,False),
 ("control_20","legacy",.20,False),
 ("support_20","support",.20,True),
 ("bollinger_20","bollinger",.20,True),
 ("combined_20","combined",.20,True),
)
ARM=.10
INITIAL_RISK_CAP=.10
BUFFER_ATR=.10

def level_table(hist,end):
    """Pivots bas confirmes apres deux bougies; Bollinger 20 semaines / 2 sigma.
    Chaque ligne ne contient que les informations connues a sa cloture."""
    w=indicators.weekly_bars(hist,end)
    if w is None or w.empty:return pd.DataFrame()
    l=w.Low;c=w.Close
    pivot=l.where((l<l.shift(1))&(l<=l.shift(2))&(l<l.shift(-1))&(l<=l.shift(-2)))
    confirmed=pivot.shift(2)
    recent=[]
    for i,close in enumerate(c):
        valid=confirmed.iloc[max(0,i-25):i+1].dropna()
        recent.append(float(valid[valid<close].max()) if (valid<close).any() else np.nan)
    mid=c.rolling(20).mean();lower=mid-2*c.rolling(20).std(ddof=0)
    return pd.DataFrame({"support":recent,"bb_mid":mid,"bb_low":lower},index=w.index)

def annotate_rows(rows,tables,cutoff):
    stamp=pd.Timestamp(cutoff)
    out=[]
    for r in rows:
        t=tables.get(r["ticker"])
        levels=t.loc[stamp].to_dict() if t is not None and stamp in t.index else {}
        out.append({**r,"research_levels":{k:float(v) for k,v in levels.items() if pf.valid_price(float(v))}})
    return out

@contextmanager
def annotate(tables):
    raw=bt.rank_at
    def rank(hist,universe,cutoff,*args,**kwargs):
        return annotate_rows(raw(hist,universe,cutoff,*args,**kwargs),tables,cutoff)
    with patch.object(bt,"rank_at",rank):yield

def choose_level(row,mode):
    f=row["f"];px=f.get("price");atr=f.get("atr")
    if not pf.valid_price(px) or not pf.valid_price(atr):return None
    keys={"support":("support",),"bollinger":("bb_mid","bb_low"),
          "combined":("support","bb_mid","bb_low")}[mode]
    choices=[]
    for k in keys:
        v=row.get("research_levels",{}).get(k)
        if pf.valid_price(v) and v<px:
            stop=v-BUFFER_ATR*atr
            if pf.valid_price(stop):choices.append((stop,k))
    return max(choices,default=None)

def entry_candidate(row,mode):
    level=choose_level(row,mode)
    fx=row.get("fx");px=row["f"].get("price_eur")
    if level is None or not pf.valid_price(fx) or not pf.valid_price(px):return None
    local,method=level;dist=px-local*fx
    # 10% = risque maximum autorise, jamais un stop arbitrairement place a 10%.
    if not 0<dist<=px*INITIAL_RISK_CAP:return None
    return {**row,"research_stop_local":local,"research_stop_method":method,
            "f":{**row["f"],"atr_eur":dist/config.STOP_ATR_MULT}}

def open_anchor(order,px,fx):
    level=order.get("research_stop_local")
    if not all(pf.valid_price(v) for v in (level,px,fx)):return None
    stop=level*fx;dist=px-stop
    if not 0<dist<=INITIAL_RISK_CAP*px:return None
    return {**order,"risk_distance":dist,"stop":stop}

def profit_threshold(pos,fx=None):
    if not pf.valid_price(pos.get("entry")):return None
    return pos["entry"]*(1+.20)*(1+pf.FEE)/(1-pf.FEE)

def armed_threshold(pos):
    return pos["entry"]*(1+ARM)*(1+pf.FEE)/(1-pf.FEE)

def tighten(state,ranked,prices,mode):
    lookup={r["ticker"]:r for r in ranked}
    for t,pos in state["positions"].items():
        if not (pos.get("research_armed") or pos.get("half_taken")):continue
        row=lookup.get(t)
        if row is None:continue
        level=choose_level(row,mode)
        fx=row.get("fx");px=prices.get(t)
        if level is None or not pf.valid_price(fx) or not pf.valid_price(px):continue
        stop=level[0]*fx
        if pos["stop"]<stop<px:
            pos["stop"]=stop
            pos["research_stop_method"]=level[1]

@contextmanager
def technical_stops(mode):
    raw_build=wr.build_portfolio;raw_plan=pf.plan_orders;raw_execute=pf.execute
    raw_exits=pf.session_exits
    week=[]
    def build(rows):
        return raw_build([p for r in rows if (p:=entry_candidate(r,mode)) is not None])
    def plan(state,picks,prices,ranked=None,entry_limit=None,day=None):
        week[:]=ranked or picks
        chosen={p["ticker"]:p for p in picks}
        orders=raw_plan(state,picks,prices,ranked,entry_limit,day)
        return [{**o,"research_stop_local":chosen[o["ticker"]]["research_stop_local"],
                 "research_stop_method":chosen[o["ticker"]]["research_stop_method"]}
                if o["side"]=="BUY" else o for o in orders]
    def execute(state,orders,prices,day=None,fx_rates=None):
        out=[]
        for o in orders:
            if o["side"]=="BUY":
                t=o["ticker"];fx=(fx_rates or {}).get(t,o.get("reference_fx"))
                o=open_anchor(o,prices.get(t),fx)
                if o is None:continue
            out.append(o)
        # Le moteur standard remonte automatiquement au prix de revient a la demi-sortie.
        # Ici le stop reste au niveau chartiste retenu; aucun nouveau niveau invente.
        previous={t:p["stop"] for t,p in state["positions"].items()}
        trades=raw_execute(state,out,prices,day,fx_rates)
        for tr in trades:
            t=tr["ticker"]
            if tr["side"]=="SELL" and tr.get("partial") and t in state["positions"] and t in previous:
                state["positions"][t]["stop"]=previous[t]
        return trades
    def exits(state,quotes,day):
        trades=raw_exits(state,quotes,day)
        # Amorcage apres seance, sans rehausser retroactivement le stop.
        # Nouveau niveau utilisable uniquement au prochain signal hebdomadaire.
        for t,pos in state["positions"].items():
            high=quotes.get(t,{}).get("high")
            if pf.valid_price(high) and high>=armed_threshold(pos):
                pos["research_armed"]=True
        return trades
    def trail(state,atrs,prices,after_partial_only=False):
        tighten(state,week,prices,mode)
    with ExitStack() as st:
        for obj,key,value in [(wr,"build_portfolio",build),(pf,"plan_orders",plan),
                              (pf,"execute",execute),(pf,"session_exits",exits),
                              (pf,"trail_stops",trail)]:
            st.enter_context(patch.object(obj,key,value))
        yield

def self_test():
    ix=pd.date_range("2020-01-03",periods=35,freq="W-FRI")
    w=pd.DataFrame({"Open":120.,"High":125.,"Low":115.,"Close":120.,"Volume":100.},index=ix)
    w.loc[ix[25],"Low"]=105.
    a=level_table(w,ix[-1].date())
    assert pd.isna(a.loc[ix[26],"support"]) and a.loc[ix[27],"support"]==105.
    b=level_table(w.loc[:ix[27]],ix[27].date())
    assert a.loc[ix[27],"support"]==b.loc[ix[27],"support"]
    assert a.loc[ix[27],"bb_mid"]==120.
    row={"ticker":"X","fx":1.,"f":{"price":100.,"price_eur":100.,"atr":5.},
         "research_levels":{"support":95.,"bb_mid":96.,"bb_low":75.}}
    assert choose_level(row,"combined")== (95.5,"bb_mid")
    assert choose_level(row,"support")== (94.5,"support")
    assert entry_candidate(row,"combined")["research_stop_local"]==95.5
    assert entry_candidate({**row,"research_levels":{"support":80.}},"support") is None
    o={"research_stop_local":95.5}
    assert math.isclose(open_anchor(o,104.,1.)["stop"],95.5)
    assert open_anchor(o,110.,1.) is None and open_anchor(o,95.,1.) is None
    st={"positions":{"X":{"stop":90.,"entry":100.,"research_armed":False}}}
    tighten(st,[row],{"X":100.},"combined")
    assert st["positions"]["X"]["stop"]==90.
    st["positions"]["X"]["research_armed"]=True
    tighten(st,[row],{"X":100.},"combined")
    assert st["positions"]["X"]["stop"]==95.5
    tighten(st,[{**row,"research_levels":{"support":80.}}],{"X":100.},"support")
    assert st["positions"]["X"]["stop"]==95.5
    assert profit_threshold({"entry":100.})>120. and armed_threshold({"entry":100.})>110.
    state=pf.new_state()
    state["positions"]["X"]={"qty":10,"entry":100.,"stop":95.5,"cost":1001.,"last_price":100.,"half_taken":False}
    with technical_stops("combined"):
        trades=pf.execute(state,[{"side":"SELL","ticker":"X","qty":10,"partial":True,"why":"test"}],{"X":121.},"2025-01-06")
        assert trades and state["positions"]["X"]["qty"]==5 and state["positions"]["X"]["stop"]==95.5
    print("Assertions : pivots causaux, Bollinger, ancrage a ouverture, risque, stop non decroissant OK",flush=True)

def run(hist,selected,start,end):
    monthly={t:mf.monthly_signals(hist[t]) for t in selected}
    tables={t:level_table(hist[t],end) for t in selected}
    cache={};results=[]
    with rsi.variant(None),mf.annotate(monthly),mf.restrict_entries(),annotate(tables),patch.object(config,"MAX_BONUS_POSITIONS",0),patch.object(config,"MIN_CASH",0.),patch.object(config,"MIN_TECH_UPSIDE",.10):
        for name,mode,take,technical in SPECS:
            with ExitStack() as stack:
                stack.enter_context(bt.size_parameters(7500,4,750,TOTAL_RISK))
                stack.enter_context(patch.object(config,"TAKE_PROFIT",take))
                stack.enter_context(adaptive_orders(5000,True,True))
                if take==.20:stack.enter_context(patch.object(pf,"planned_take_profit",profit_threshold))
                if technical:stack.enter_context(technical_stops(mode))
                res=bt.replay(hist,selected,start,end,weekly_cache=cache,after_partial_only=True)
            row={"name":name,"start":str(start),"end":str(end),"stop_mode":mode,"take_profit":take,
                 "technical_stop_from_10pct":technical,**{k:res[k] for k in KEYS}}
            print("STOP_RESULT",json.dumps(row,ensure_ascii=False,allow_nan=False),flush=True)
            results.append(row)
    return results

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
         "limitations":["Simulation fictive, 4 lignes adaptatives (25% valorisation plafonnee a 7500 EUR, moitie en regime mixte), budget risque global 2000 EUR. Potentiel graphique >10% a entree, une entree max par semaine.",
         "Reference: demi-sortie au premier des seuils objectif chartiste ou +10% net. Controle 20: demi-sortie +20% net seulement, stop initial ATR, stop suiveur apres demi-sortie.",
         "Variantes techniques: support bas confirme 2 semaines a gauche/droite parmi les 26 confirmations recentes; Bollinger 20 / 2 sigma, milieu ou bas sous cours. Choix du niveau valide le plus proche sous cours puis marge 0.1 ATR. Pas de niveau dans les 10% a entree ou ouverture = pas achat. A +10% net touche en seance, armement pour la prochaine revue hebdomadaire. Stop ne recule jamais. A +20% net demi-sortie. Le stop reste exclusivement chartiste apres demi-sortie, sans remontage automatique au prix de revient; sorties score/MM40 avant demi-sortie conservees.",
         "Objectif chartiste >10% a entree peut etre inferieur au seuil de vente +20%; dans ces variantes le seuil +20% ne prouve pas une cible chartiste.",
         "Univers actuel, biais de survivance et exclusion, periodes deja explorees. Pas de fondamentaux ni macro historiques. Frais 0.1%, change approximatif, pas de spread/fiscalite. Pertes au gap potentiellement superieures au stop."]}
    Path("technical_stops_"+a.window+".json").write_text(json.dumps(out,ensure_ascii=False,indent=2,allow_nan=False))
    print("RESULT_READY",flush=True)

if __name__=="__main__":main()
