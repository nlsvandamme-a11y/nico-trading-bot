"""Portefeuille fictif, tous les montants et prix de comptabilisation en EUR."""
import json
import pathlib
from datetime import date, timedelta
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

def share_id(ticker):
    return config.SAME_SHARE_CLASS.get(ticker,ticker)

def target_pass(price,target):
    # Comparaison stricte, sans faux passage de 20 % dû aux flottants.
    return valid_price(price) and valid_price(target) and target>price*(1+config.MIN_TECH_UPSIDE)+1e-8*price

def position_limit(state,prices,day=None):
    """Au-delà de 20 lignes : bénéfices réalisés et capital global positifs,
    trimestre glissant complet et rendement au moins équivalent à +20 %/an.
    Aucun appel de fonds, aucune ouverture d'extra si conditions perdues."""
    day=date.fromisoformat(day) if isinstance(day,str) else day or date.today()
    cutoff=(day-timedelta(days=config.QUARTER_DAYS)).isoformat()
    known=[e for e in state["equity"] if e["date"]<=day.isoformat()]
    old=[e for e in known if e["date"]<=cutoff]
    eq=equity(state,prices)
    realized=sum(t.get("pnl",0) for t in state["trades"] if t["side"]=="SELL" and t["date"]<=day.isoformat())
    base=old[-1]["value"] if old else None
    enough_history=bool(old and known and (date.fromisoformat(cutoff)-date.fromisoformat(old[-1]["date"])).days<=7
                        and (day-date.fromisoformat(known[-1]["date"])).days<=7)
    quarterly=eq/base-1 if enough_history and valid_price(base) else None
    profits=max(0,min(realized,eq-config.CAPITAL))
    bonus=min(config.MAX_BONUS_POSITIONS,int(profits//config.MAX_LINE_EUR)) if quarterly is not None and quarterly>=config.QUARTER_TARGET else 0
    return {"limit":config.MAX_POSITIONS+bonus,"bonus":bonus,"quarter_return":quarterly,
            "realized_profit":round(realized,2),"eligible_profit":round(profits,2)}

def target_eur(order_or_position,fx=None):
    local=order_or_position.get("target_local")
    if valid_price(local) and valid_price(fx):return local*fx
    return order_or_position.get("target_eur")

def planned_take_profit(pos,fx=None):
    # Rendement net des seuls frais simulés, en euros (hors impôts).
    gain=pos["entry"]*(1+config.TAKE_PROFIT)*(1+FEE)/(1-FEE)
    target=target_eur(pos,fx)
    if not valid_price(target):return None
    return min(target,gain)

def plan_orders(state,picks,prices,ranked=None,entry_limit=None,day=None):
    """Les ventes nécessitent un signal de sortie, pas simplement un rang moins élevé."""
    orders=[]
    lookup={r["ticker"]:r for r in (ranked or picks)}
    for t,pos in state["positions"].items():
        px=prices.get(t)
        if not valid_price(px): continue
        r=lookup.get(t)
        if px<=pos["stop"]:
            why="stop-loss"
        elif not pos.get("half_taken") and r and ((r.get("score") is not None and r["score"]<config.EXIT_SCORE) or r["f"]["price"]<r["f"]["sma40"]):
            why=" et ".join(x for x,ok in (("score inférieur à "+str(config.EXIT_SCORE),r.get("score") is not None and r["score"]<config.EXIT_SCORE),("cours sous la MM40",r["f"]["price"]<r["f"]["sma40"])) if ok)
        else: continue
        orders.append({"side":"SELL","ticker":t,"qty":pos["qty"],"why":why})
    if any(not valid_price(prices.get(t)) for t in state["positions"]): return orders
    eq=equity(state,prices)
    if eq <= state["peak"]*(1-config.DD_STOP): return orders
    sold={o["ticker"] for o in orders}
    retained={t:p for t,p in state["positions"].items() if t not in sold}
    cash=state["cash"]+sum(prices[o["ticker"]]*o["qty"]*(1-FEE) for o in orders)
    room=max(0,position_limit(state,prices,day)['limit']-len(retained))
    risk=risk_used({"positions":retained},prices)
    # La limite vaut même en l’absence de contexte explicite.
    budget=max(0,min(config.MAX_NEW_PER_WEEK,entry_limit if entry_limit is not None else 1))
    if not state["trades"]: budget=min(budget,config.FIRST_ENTRY_MAX)
    for p in picks:
        t=p["ticker"]
        if room<=0 or budget<=0: break
        if any(share_id(k)==share_id(t) for k in state["positions"]) or any(o["side"]=="BUY" and share_id(o["ticker"])==share_id(t) for o in orders): continue  # même ISIN, même exposition
        if p.get("regime")=="mixte" and any(o["side"]=="BUY" for o in orders): continue
        if any(o["side"]=="BUY" and o.get("regime")=="mixte" for o in orders): continue
        px=p["f"]["price_eur"]; distance=config.STOP_ATR_MULT*p["f"]["atr_eur"]
        if not valid_price(px) or not 0<distance<px: continue
        target=p["f"].get("target") or {}
        local=target.get("target_local")
        fx=p.get("fx",px/p["f"]["price"] if valid_price(p["f"].get("price")) else None)
        target_value=local*fx if valid_price(local) and valid_price(fx) else None
        if not target_pass(px,target_value):continue
        # build_portfolio a déjà calculé une quantité entière, frais inclus.
        # Ne pas la réduire une seconde fois à cause d'un arrondi de l'enveloppe.
        alloc=min(config.MAX_LINE_EUR,p["alloc"] if "qty" not in p else config.MAX_LINE_EUR,cash-eq*config.MIN_CASH)
        qty=min(int(max(0,alloc)//(px*(1+FEE))),int(config.MAX_RISK_EUR//distance),int(max(0,config.MAX_TOTAL_RISK_EUR-risk)//distance))
        qty=min(qty,p.get("qty",qty))
        if qty<config.MIN_ORDER_QTY: continue
        orders.append({"side":"BUY","ticker":t,"qty":qty,"stop":px-distance,"risk_distance":distance,
                       "why":f"score {p['score']:.0f} ; potentiel chartiste {target_value/px-1:.1%} ; {target.get('method','objectif technique')}",
                       "regime":p.get("regime"),"reference_price":px,
                       "target_local":local,"target_eur":target_value,"target_method":target.get("method"),
                       "target_upside":target_value/px-1,"reference_fx":fx})
        room-=1;budget-=1;cash-=qty*px*(1+FEE);risk+=qty*distance
    return orders

def execute(state,orders,prices,day=None,fx_rates=None):
    """Revalide le cash, la taille et le risque à l'ouverture. Pas de levier."""
    day=day or date.today().isoformat()
    executed=[]
    for o in sorted(orders,key=lambda x:x["side"]!="SELL"):
        t=o["ticker"]; px=prices.get(t)
        if not valid_price(px): continue
        if o["side"]=="SELL":
            pos=state["positions"].get(t)
            if pos is None: continue
            # Uniquement les prises de bénéfices explicites sont partielles.
            partial=bool(o.get("partial"))
            if partial and (pos.get("half_taken") or pos["qty"]<2):continue
            qty=pos["qty"]//2 if partial else pos["qty"]
            if qty<=0:continue
            total_cost=pos.get("cost",pos["entry"]*pos["qty"]*(1+FEE))
            allocated_cost=total_cost*qty/pos["qty"]
            proceeds=qty*px*(1-FEE)
            state["cash"]+=proceeds
            if partial:
                pos["qty"]-=qty
                pos["cost"]=total_cost-allocated_cost
                pos["half_taken"]=True
                pos["stop"]=max(pos["stop"],pos["entry"]*(1+FEE)/(1-FEE))
                pos["last_price"]=px
            else:
                state["positions"].pop(t)
            trade={"date":day,"side":"SELL","ticker":t,"qty":qty,"price":px,"fee":qty*px*FEE,
                   "pnl":proceeds-allocated_cost,"why":o["why"],"partial":partial}
        else:
            if any(share_id(k)==share_id(t) for k in state["positions"]) or len(state["positions"])>=position_limit(state,prices,day)["limit"]: continue
            if any(not valid_price(prices.get(k)) for k in state["positions"]): continue
            eq=equity(state,prices)
            if eq<=state["peak"]*(1-config.DD_STOP): continue
            distance=o.get("risk_distance")
            if not valid_price(distance) or distance>=px: continue
            fx=(fx_rates or {}).get(t,o.get("reference_fx"))
            target=target_eur(o,fx)
            if not target_pass(px,target):continue
            remaining=max(0,config.MAX_TOTAL_RISK_EUR-risk_used(state,prices))
            cash=max(0,state["cash"]-eq*config.MIN_CASH)
            qty=min(o["qty"],int(config.MAX_LINE_EUR//(px*(1+FEE))),int(cash//(px*(1+FEE))),
                    int(config.MAX_RISK_EUR//distance),int(remaining//distance))
            if qty<config.MIN_ORDER_QTY: continue
            cost=qty*px*(1+FEE)
            state["cash"]-=cost
            state["positions"][t]={"qty":qty,"entry":px,"stop":px-distance,"cost":cost,"last_price":px,"date":day,"target_local":o.get("target_local"),"target_eur":target,
                                     "target_method":o.get("target_method"),"half_taken":False,"initial_qty":qty,"entry_fx":fx}
            trade={"date":day,"side":"BUY","ticker":t,"qty":qty,"price":px,"fee":qty*px*FEE,"why":o["why"]}
        state["trades"].append(trade);executed.append(trade)
    return executed

def session_openings(state, pending, quotes, day):
    """Séquence Europe puis USA, même moteur en rejeu et en simulation.
    Une vente à l'ouverture américaine ne finance jamais un achat européen
    antérieur. Les prix non encore ouverts restent à la dernière valeur connue.
    Une cotation détenue manquante bloque les achats, pas les ventes."""
    seen={t:p.get("last_price",p["entry"]) for t,p in state["positions"].items()
          if t in quotes and valid_price(quotes[t].get("open"))}
    monday=date.fromisoformat(day).weekday()==0
    executed=[]
    for region in ("eu","us"):
        opening={t:q["open"] for t,q in quotes.items()
                 if ("eu" if "." in t else "us")==region and valid_price(q.get("open"))}
        seen.update(opening)
        gap=[{"ticker":t,"side":"SELL","qty":p["qty"],"why":"gap sous stop"}
             for t,p in state["positions"].items() if t in opening and opening[t]<=p["stop"]]
        executed.extend(execute(state,gap,opening,day))
        stopped={o["ticker"] for o in gap}
        if monday:
            orders=[o for o in pending if o["ticker"] in opening and o["ticker"] not in stopped]
            executed.extend(execute(state,orders,seen,day,fx_rates={
                t:q.get("fx") for t,q in quotes.items() if t in opening and valid_price(q.get("fx"))}))
    return executed

def session_exits(state,quotes,day):
    """Objectif ou +20 % net. Gap favorable connu à l'ouverture, sinon
    stop prioritaire si haut et bas touchent les deux niveaux le même jour."""
    executed=[]
    for t,pos in list(state["positions"].items()):
        q=quotes.get(t)
        if not q or not valid_price(q.get("open")) or not valid_price(q.get("low")):continue
        op=q["open"];low=q["low"];high=q.get("high")
        threshold=planned_take_profit(pos,q.get("fx"))
        def sell(px,why,partial=False):
            executed.extend(execute(state,[{"side":"SELL","ticker":t,"qty":pos["qty"],"why":why,"partial":partial}],{t:px},day))
        if op<=pos["stop"]:
            sell(op,"gap sous stop");continue
        if not pos.get("half_taken") and pos["qty"]>=2 and valid_price(threshold) and op>=threshold:
            sell(op,"prise de bénéfices : objectif ou +20 % net à l’ouverture",True)
        if low<=pos["stop"]:
            sell(min(op,pos["stop"]),"stop-loss en séance");continue
        if not pos.get("half_taken") and pos["qty"]>=2 and valid_price(threshold) and valid_price(high) and high>=threshold:
            sell(threshold,"prise de bénéfices : objectif ou +20 % net",True)
            # Le stop rehaussé est valable à la prochaine séance, pas rétroactivement.
    return executed

def trail_stops(state,atrs,prices,after_partial_only=False):
    for t,pos in state["positions"].items():
        if after_partial_only and not pos.get("half_taken"):continue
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
    realized_by_line={};closed_pnls=[]
    for trade in state["trades"]:
        ticker=trade["ticker"]
        if trade["side"]=="BUY":realized_by_line[ticker]=0
        elif trade["side"]=="SELL":
            realized_by_line[ticker]=realized_by_line.get(ticker,0)+trade["pnl"]
            if not trade.get("partial"):
                closed_pnls.append(realized_by_line.pop(ticker))
    partial_exits=sum(bool(t.get("partial")) for t in sells)
    peak=config.CAPITAL;mdd=0
    for v in eq:
        peak=max(peak,v);mdd=min(mdd,v/peak-1)
    return {"perf":eq[-1]/config.CAPITAL-1,"max_drawdown":mdd,"trades_clos":len(closed_pnls),"partial_exits":partial_exits,
            "realized_profit":round(sum(t["pnl"] for t in sells),2),
            "taux_reussite":sum(x>0 for x in closed_pnls)/len(closed_pnls) if closed_pnls else None}
