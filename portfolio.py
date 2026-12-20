"""Portefeuille fictif, tous les montants et prix de comptabilisation en EUR."""
import json
import pathlib
from datetime import date
import math
import config
FEE = config.FEE
STATE = pathlib.Path("portfolio.json")

def new_state():
    return {"currency":"EUR","cash":config.CAPITAL,"positions":{},"trades":[],"equity":[],"peak":config.CAPITAL,"processed":[]}

def load(path=STATE):
    p = pathlib.Path(path)
    if not p.exists(): return new_state()
    st = json.loads(p.read_text())
    if st.get("currency") != "EUR" and (st["positions"] or st["trades"]):
        raise ValueError("Ancien portefeuille sans conversion EUR : migration nécessaire, aucun ordre exécuté.")
    st.setdefault("currency","EUR")
    st.setdefault("processed",[])
    return st

def save(state,path=STATE):
    p=pathlib.Path(path)
    tmp=p.with_suffix(p.suffix+".tmp")
    tmp.write_text(json.dumps(state,indent=2,allow_nan=False))
    tmp.replace(p)

def valid_price(px):
    return isinstance(px,(int,float)) and math.isfinite(px) and px>0

def equity(state,prices):
    # Dernière valorisation connue si une donnée manque. Les nouveaux achats sont bloqués.
    return state["cash"]+sum(p["qty"]*(prices[t] if valid_price(prices.get(t)) else p.get("last_price",p["entry"])) for t,p in state["positions"].items())

def risk_used(state, prices):
    return sum(p["qty"]*max(0, (prices[t] if valid_price(prices.get(t)) else p.get("last_price",p["entry"]))-p["stop"]) for t,p in state["positions"].items())

def plan_orders(state,picks,prices,ranked=None,entry_limit=None):
    """Les ventes nécessitent un signal de sortie, pas simplement un rang moins élevé."""
    orders=[]
    lookup={r["ticker"]:r for r in (ranked or picks)}
    for t,pos in state["positions"].items():
        px=prices.get(t)
        if not valid_price(px): continue
        r=lookup.get(t)
        if px<=pos["stop"]:
            why="stop-loss"
        elif r and r.get("score") is not None and (r["score"]<config.EXIT_SCORE or r["f"]["price"]<r["f"]["sma40"]):
            why=" et ".join(x for x,ok in (("score inférieur à "+str(config.EXIT_SCORE),r["score"]<config.EXIT_SCORE),("cours sous la MM40",r["f"]["price"]<r["f"]["sma40"])) if ok)
        else: continue
        orders.append({"side":"SELL","ticker":t,"qty":pos["qty"],"why":why})
    if any(not valid_price(prices.get(t)) for t in state["positions"]): return orders
    eq=equity(state,prices)
    if eq <= state["peak"]*(1-config.DD_STOP): return orders
    sold={o["ticker"] for o in orders}
    retained={t:p for t,p in state["positions"].items() if t not in sold}
    cash=state["cash"]+sum(prices[o["ticker"]]*o["qty"]*(1-FEE) for o in orders)
    room=config.MAX_POSITIONS-len(retained)
    risk=risk_used({"positions":retained},prices)
    # La limite vaut même en l’absence de contexte explicite.
    budget=max(0,min(config.MAX_NEW_PER_WEEK,entry_limit if entry_limit is not None else 1))
    if not state["trades"]: budget=min(budget,config.FIRST_ENTRY_MAX)
    for p in picks:
        t=p["ticker"]
        if room<=0 or budget<=0: break
        if t in state["positions"]: continue  # ni double achat ni rachat immédiat après stop
        if p.get("regime")=="mixte" and any(o["side"]=="BUY" for o in orders): continue
        if any(o["side"]=="BUY" and o.get("regime")=="mixte" for o in orders): continue
        px=p["f"]["price_eur"]; distance=config.STOP_ATR_MULT*p["f"]["atr_eur"]
        if not valid_price(px) or not 0<distance<px: continue
        alloc=min(config.MAX_LINE_EUR,p["alloc"],cash-eq*config.MIN_CASH)
        qty=min(int(max(0,alloc)//(px*(1+FEE))),int(config.MAX_RISK_EUR//distance),int(max(0,config.MAX_TOTAL_RISK_EUR-risk)//distance))
        if qty<=0: continue
        orders.append({"side":"BUY","ticker":t,"qty":qty,"stop":px-distance,"risk_distance":distance,
                       "why":f"score {p['score']:.0f} ; tendance et filtres d’entrée validés","regime":p.get("regime"),"reference_price":px})
        room-=1;budget-=1;cash-=qty*px*(1+FEE);risk+=qty*distance
    return orders

def execute(state,orders,prices,day=None):
    """Revalide le cash, la taille et le risque à l'ouverture. Pas de levier."""
    day=day or date.today().isoformat()
    executed=[]
    for o in sorted(orders,key=lambda x:x["side"]!="SELL"):
        t=o["ticker"]; px=prices.get(t)
        if not valid_price(px): continue
        if o["side"]=="SELL":
            pos=state["positions"].get(t)
            if pos is None: continue
            qty=pos["qty"]
            proceeds=qty*px*(1-FEE)
            state["cash"]+=proceeds
            state["positions"].pop(t)
            trade={"date":day,"side":"SELL","ticker":t,"qty":qty,"price":px,"fee":qty*px*FEE,
                   "pnl":proceeds-pos.get("cost",pos["entry"]*qty*(1+FEE)),"why":o["why"]}
        else:
            if t in state["positions"] or len(state["positions"])>=config.MAX_POSITIONS: continue
            if any(not valid_price(prices.get(k)) for k in state["positions"]): continue
            eq=equity(state,prices)
            if eq<=state["peak"]*(1-config.DD_STOP): continue
            distance=o.get("risk_distance")
            if not valid_price(distance) or distance>=px: continue
            remaining=max(0,config.MAX_TOTAL_RISK_EUR-risk_used(state,prices))
            cash=max(0,state["cash"]-eq*config.MIN_CASH)
            qty=min(o["qty"],int(config.MAX_LINE_EUR//(px*(1+FEE))),int(cash//(px*(1+FEE))),
                    int(config.MAX_RISK_EUR//distance),int(remaining//distance))
            if qty<=0: continue
            cost=qty*px*(1+FEE)
            state["cash"]-=cost
            state["positions"][t]={"qty":qty,"entry":px,"stop":px-distance,"cost":cost,"last_price":px,"date":day}
            trade={"date":day,"side":"BUY","ticker":t,"qty":qty,"price":px,"fee":qty*px*FEE,"why":o["why"]}
        state["trades"].append(trade);executed.append(trade)
    return executed

def trail_stops(state,atrs,prices):
    for t,pos in state["positions"].items():
        if t in atrs and valid_price(prices.get(t)):
            pos["stop"]=max(pos["stop"],prices[t]-config.STOP_ATR_MULT*atrs[t])

def mark(state,prices,day=None):
    day=day or date.today().isoformat()
    for t,p in state["positions"].items():
        if valid_price(prices.get(t)): p["last_price"]=prices[t]
    eq=equity(state,prices); state["peak"]=max(state["peak"],eq)
    state["equity"]=[e for e in state["equity"] if e["date"]!=day]
    state["equity"].append({"date":day,"value":round(eq,2)})
    return eq

def stats(state):
    eq=[config.CAPITAL]+[e["value"] for e in state["equity"]]
    sells=[t for t in state["trades"] if t["side"]=="SELL"]
    peak=config.CAPITAL;mdd=0
    for v in eq:
        peak=max(peak,v);mdd=min(mdd,v/peak-1)
    return {"perf":eq[-1]/config.CAPITAL-1,"max_drawdown":mdd,"trades_clos":len(sells),
            "taux_reussite":sum(t["pnl"]>0 for t in sells)/len(sells) if sells else None}
