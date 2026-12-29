"""Simulation prospective World + actions, séparée du portefeuille V8.
Reprend le scénario world_reserve_global_guard du PR #17, avec contrôle
de couverture indépendant par indice. Aucun courtier."""
from contextlib import contextmanager, ExitStack
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
import argparse, json, math
import pandas as pd
import config, data, indicators, scoring, universe, weekend_run as wr, portfolio as pf

VERSION = "world-v1"
ETF = "DCAM.PA"
ISIN = "FR001400U5Q4"
STATE = Path("world_paper_state.json")
REPORT = Path("site/data/world_paper.json")
DURATION = 91
PARAMS = dict(MAX_POSITIONS=4, MAX_BONUS_POSITIONS=0, MAX_LINE_EUR=7500.,
              MAX_WEIGHT=.375, MAX_RISK_EUR=750., MAX_TOTAL_RISK_EUR=2000., MIN_CASH=0.,
              MIN_TECH_UPSIDE=.10, TAKE_PROFIT=.10, MAX_NEW_PER_WEEK=1, FIRST_ENTRY_MAX=1)
pf_balance = pf.equity

def new_state():
    return {**pf.new_state(), "version":VERSION, "start":None, "end":None,
            "reserve_qty":0, "reserve_mark":0., "reserve_trades":[],
            "benchmark":{"cash":config.CAPITAL,"qty":0,"mark":0.,"curve":[],"fee":0.},
            "plan":None}

def read_state(path=STATE):
    state=json.loads(path.read_text()) if path.exists() else new_state()
    if state.get("version")!=VERSION or state.get("currency")!="EUR":
        raise ValueError("État World incompatible : migration requise.")
    return state

def save_json(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False))
    tmp.replace(path)

def reserve_value(state):
    return state["reserve_qty"]*state["reserve_mark"]

def value(state,prices=None):
    return pf_balance(state,prices or {})+reserve_value(state)

def trend(f):
    return f["price"]>f["sma20"]>f["sma40"] and f["rsi"]>60 and f["macd_hist"]>0

def technical(f):
    r=f["rsi"]
    return (15*(f["price"]>f["sma20"])+15*(f["sma20"]>f["sma40"])+10*(f["price"]>f["sma40"])
            +(20 if r>60 else 10 if 45<=r<=60 else 0)+15*(f["macd_hist"]>0)
            +15*(f["price"]>f["high20"])+10*(f["volume_ratio"]>=1.2))

def monthly_ok(frame,cutoff):
    """Même règle que monthly_filter_research, mois terminés uniquement."""
    if frame is None or frame.empty:return False
    close=frame.Close.copy()
    close.index=pd.DatetimeIndex(close.index).tz_localize(None).normalize()
    close=close.sort_index().loc[:pd.Timestamp(cutoff)]
    month=pd.Timestamp(cutoff).to_period("M")
    if cutoff!=month.end_time.date():month-=1
    close.index=close.index.to_period("M")
    m=close.groupby(level=0).last()
    if m.empty or m.index.min()>month:return False
    m=m.reindex(pd.period_range(m.index.min(),month,freq="M"))
    d=m.diff().gt(0)
    sig=d & d.shift(1,fill_value=False) & d.shift(2,fill_value=False) & (m>m.rolling(5).mean()) & (m.rolling(5).mean()>m.rolling(10).mean()) & (m>m.shift(1).rolling(6).max()) & m.rolling(10).count().eq(10)
    return bool(sig.get(month,False))

def rank(histories,members,held,cutoff,rates):
    """Proxy technique/momentum de recherche, sans note fondamentale fabriquée."""
    stocks={t:r for t,r in members.items() if r["kind"]=="stock"}
    tickers=sorted(set(stocks)|set(held))
    refs={t:wr.benchmark_ticker(t,members) for t in tickers}
    index_refs=dict(zip(universe.INDEXES,(config.BENCHMARK_US,config.BENCHMARK_NDX,config.BENCHMARK_CAC)))
    features={t:indicators.technical_features(histories.get(t),cutoff) if data.valid_history(histories.get(t)) else None
              for t in set(tickers)|set(refs.values())|set(index_refs.values())}
    rows=[]
    missing_data=dict.fromkeys(("historique_absent","historique_insuffisant","change_indisponible"),0)
    for t in tickers:
        f,b=features.get(t),features.get(refs[t]);fx=rates["EUR" if wr.market(t)=="eu" else "USD"]
        if f is None or not pf.valid_price(fx):
            if t in stocks:
                reason=("historique_insuffisant" if data.valid_history(histories.get(t)) else "historique_absent") if f is None else "change_indisponible"
                missing_data[reason]+=1
            continue
        tech,mom=technical(f),scoring.momentum_score(f,b)
        score=(65*tech+15*mom)/80 if mom is not None else None
        rows.append(dict(ticker=t,f={**f,"price_eur":f["price"]*fx,"atr_eur":f["atr"]*fx},
                         score=score,tech=tech,momentum=mom,fx=fx,regime=wr.market_regime(b),
                         trend_ok=trend(f),monthly_ok=monthly_ok(histories[t],cutoff),in_universe=t in stocks,etf=False,
                         primary_index=universe.primary_index(t,members)))
    rows.sort(key=lambda r:(-(r["score"] if r["score"] is not None else -1),r["ticker"]))
    scanned={r["ticker"] for r in rows}
    coverage_counts={idx:{"scanned":sum(t in scanned for t,r in stocks.items() if idx in r["indices"]),
                           "requested":sum(idx in r["indices"] for r in stocks.values())} for idx in universe.INDEXES}
    coverage={idx:n["scanned"]/max(1,n["requested"]) for idx,n in coverage_counts.items()}
    universe_fresh=universe.fresh(cutoff+timedelta(days=3))
    benchmarks={idx:{"available":features.get(t) is not None,"regime":wr.market_regime(features.get(t))}
                for idx,t in index_refs.items()}
    # Un indice indisponible ne doit pas interdire les autres. La composition
    # datée reste un garde-fou commun ; le benchmark primaire reste inchangé.
    market_ready={idx:bool(universe_fresh and coverage_counts[idx]["requested"]>0
                           and coverage[idx]>=config.MIN_SCAN_COVERAGE and benchmarks[idx]["available"])
                  for idx in universe.INDEXES}
    ready=any(market_ready.values())
    return rows,{"requested":len(stocks),"scanned":len(scanned&set(stocks)),"coverage":coverage,"entry_data_ok":ready,
                 "coverage_counts":coverage_counts,"minimum_coverage":config.MIN_SCAN_COVERAGE,
                 "universe_fresh":universe_fresh,"benchmarks":benchmarks,"missing_data":missing_data,
                 "market_ready":market_ready}

def market_scan(cutoff,held):
    members=universe.members(cutoff+timedelta(days=3))
    tickers={t for t,r in members.items() if r["kind"]=="stock"}|set(held)
    assets=tickers|{wr.benchmark_ticker(t,members) for t in tickers}
    hist=data.fetch_histories(assets,start=str(cutoff-timedelta(days=365*3)),end=str(cutoff+timedelta(days=1)))
    return rank(hist,members,held,cutoff,{c:data.fx_rate(c,cutoff) for c in ("EUR","USD")})

def capped(r):
    f=r["f"].copy();f["atr_eur"]=min(f["atr_eur"],.10*f["price_eur"]/config.STOP_ATR_MULT)
    return {**r,"f":f}

def line_budget(eq,regime):
    return min(7500.,max(0.,eq)*.25)*(.5 if regime=="mixte" else 1.)

@contextmanager
def engine(state):
    """Réutilise le moteur d'ordres testé ; paramètres et equity temporaires."""
    raw_execute=pf.execute
    def equity(s,prices):
        return pf_balance(s,prices)+(0. if s.get("_virtual_cash") else reserve_value(state))
    def execute(s,orders,prices,day=None,fx_rates=None):
        if s.get("_virtual_cash"):raise ValueError("Cash virtuel interdit à l’exécution")
        adjusted=[]
        for o in orders:
            if o["side"]=="BUY":
                px=prices.get(o["ticker"]);dist=o.get("risk_distance");limit=o.get("line_budget")
                if not all(pf.valid_price(x) for x in (px,dist,limit)):continue
                dist=min(dist,.10*px)
                qty=min(o["qty"],int(limit//(px*(1+pf.FEE))),int((limit*.10)//dist))
                if qty<config.MIN_ORDER_QTY:continue
                o={**o,"risk_distance":dist,"qty":qty,"stop":px-dist}
            adjusted.append(o)
        # Corrige uniquement le libellé historique +20%, devenu +10% dans ce mode.
        trades=raw_execute(s,adjusted,prices,day,fx_rates)
        for t in trades:t["why"]=t["why"].replace("+20 %","+10 %")
        return trades
    with ExitStack() as stack:
        for k,v in PARAMS.items():stack.enter_context(patch.object(config,k,v))
        stack.enter_context(patch.object(pf,"equity",equity))
        stack.enter_context(patch.object(pf,"execute",execute))
        yield

def filter_audit(rows):
    """Diagnostic en lecture seule sous les paramètres temporaires du mode World.
    Premier critère bloquant, avant les limites dynamiques et le contrôle de couverture.
    """
    counts=dict.fromkeys(("indice","mensuel","tendance","objectif_absent","potentiel_insuffisant",
                          "score_absent","score_insuffisant","taille","admissible"),0)
    for r in rows:
        if not r.get("in_universe",True) or r.get("etf"):continue
        reason=("indice" if r.get("regime") not in ("favorable","mixte") else
                "mensuel" if not r.get("monthly_ok") else wr.entry_filter_reason(capped(r)))
        counts[reason]+=1
    return counts

def make_plan(state,rows,summary,cutoff):
    prices={r["ticker"]:r["f"]["price_eur"] for r in rows}
    eq=value(state,prices)
    with engine(state):
        audit=filter_audit(rows)
        # Filtrer uniquement les entrées, jamais les sorties ni le suivi des stops.
        # Un titre à double appartenance suit son benchmark primaire (Nasdaq).
        ready_markets=summary.get("market_ready",{})
        covered=[r for r in rows if ready_markets.get(r.get("primary_index")) is True]
        eligible,cap=wr.entry_policy(covered,{"status":"non renseigné"})
        if not summary["entry_data_ok"]:eligible,cap=[],0
        data_blocked=audit["admissible"]-filter_audit(covered if summary["entry_data_ok"] else [])["admissible"]
        picks=wr.build_portfolio([capped(r) for r in eligible if r.get("monthly_ok") and r["ticker"]!=ETF])
        resized=[];limits={}
        for p in picks:
            px=p["f"]["price_eur"];dist=config.STOP_ATR_MULT*p["f"]["atr_eur"];limit=line_budget(eq,p["regime"])
            qty=min(p["qty"],int(limit//(px*(1+pf.FEE))),int((limit*.10)//dist))
            if qty<config.MIN_ORDER_QTY:continue
            resized.append({**p,"qty":qty,"alloc":qty*px*(1+pf.FEE)});limits[p["ticker"]]=limit
        cash=state["cash"];state["cash"]=cash+reserve_value(state);state["_virtual_cash"]=True
        try:orders=pf.plan_orders(state,resized,prices,rows,entry_limit=cap,day=cutoff)
        finally:state["cash"]=cash;state.pop("_virtual_cash",None)
        orders=[{**o,"line_budget":limits[o["ticker"]]} if o["side"]=="BUY" else o for o in orders]
        pf.trail_stops(state,{r["ticker"]:r["f"]["atr_eur"] for r in rows},prices,after_partial_only=True)
    return {"cutoff":str(cutoff),"orders":orders,"pending":orders.copy(),"scan":{**summary,"admissible":len(resized),"filter_audit":audit,"data_blocked_candidates":data_blocked},
            "candidates":[{"ticker":r["ticker"],"score":r["score"],"rsi":r["f"]["rsi"],"target_upside":r["f"]["target"]["target_local"]/r["f"]["price"]-1,"regime":r["regime"]} for r in resized]}

def buffer_for(pending,day):
    if day.weekday()!=0:return 0.
    return sum(o["qty"]*o["reference_price"]*(1+pf.FEE)*1.03 for o in pending if o["side"]=="BUY")

def rebalance(state,px,buffer,day):
    """L'ETF est négocié avant les actions ; aucune avance de cash."""
    if not pf.valid_price(px):raise ValueError("Prix ETF invalide")
    state["reserve_mark"]=px
    q=state["reserve_qty"];cash=state["cash"]
    sell=min(q,max(0,math.ceil((buffer-cash)/(px*(1-pf.FEE)))))
    buy=0 if sell else max(0,math.floor((cash-buffer)/(px*(1+pf.FEE))))
    if sell or buy:
        n=sell or buy;fee=n*px*pf.FEE;side="SELL" if sell else "BUY"
        state["cash"]+=n*px-fee if sell else -n*px-fee
        state["reserve_qty"]+=buy-sell
        state["reserve_trades"].append({"date":str(day),"ticker":ETF,"side":side,"qty":n,"price":px,"fee":fee,
                                        "why":"Libérer les fonds pour une action" if sell else "Investir les liquidités disponibles"})
    if state["cash"]<-1e-7 or state["reserve_qty"]<0:raise ValueError("Financement incohérent")
    b=state["benchmark"]
    if b["qty"]==0:
        b["qty"]=int(b["cash"]//(px*(1+pf.FEE)));b["fee"]=b["qty"]*px*pf.FEE
        b["cash"]-=b["qty"]*px+b["fee"]
    b["mark"]=px

def expected_sessions(day):
    import exchange_calendars as xc
    return {r for r,c in [("eu","XPAR"),("us","XNYS")] if xc.get_calendar(c).is_session(pd.Timestamp(day))}

def apply_session(state,day,quotes,etf_quote,open_markets):
    """Séance entièrement observée. Les prix non fournis ne sont pas inventés."""
    plan=state["plan"];tag=str(day)
    if tag in state["processed"]:return
    pending=plan["pending"] if day.weekday()==0 else []
    if "eu" not in open_markets and state["benchmark"]["qty"]==0:
        # Pas d’entrée actions avant le démarrage du témoin World.
        pending=[o for o in pending if o["side"]=="SELL"]
    needed={t for t in set(state["positions"])|{o["ticker"] for o in pending} if wr.market(t) in open_markets}
    def valid_quote(q):
        return bool(q and all(pf.valid_price(q.get(k)) for k in ("open","close","low","high","fx"))
                    and q["low"]<=q["open"]<=q["high"])
    if any(not valid_quote(quotes.get(t)) for t in needed) or ("eu" in open_markets and not valid_quote(etf_quote)):
        raise ValueError("Cours de séance incomplets : état conservé, relancer après correction de la source.")
    quotes={t:q for t,q in quotes.items() if t in needed}
    if "eu" in open_markets:rebalance(state,etf_quote["open"],buffer_for(pending,day),day)
    with engine(state):
        pf.session_openings(state,pending,quotes,tag)
        pf.session_exits(state,quotes,tag)
        if "eu" in open_markets:
            state["reserve_mark"]=etf_quote["close"];state["benchmark"]["mark"]=etf_quote["close"]
        pf.mark(state,{t:q["close"] for t,q in quotes.items()},tag)
    plan["pending"]=[]
    b=state["benchmark"];b["curve"].append({"date":tag,"value":round(b["cash"]+b["qty"]*b["mark"],2)})
    state["processed"].append(tag)
    if state["cash"]<-1e-7 or len(state["positions"])>4:raise ValueError("Invariant portefeuille")

def missing_sessions(state,before):
    if not state["start"]:return []
    d=date.fromisoformat(state["start"]);end=min(before,date.fromisoformat(state["end"])+timedelta(days=1))
    out=[]
    while d<end:
        if d.weekday()<5 and expected_sessions(d) and str(d) not in state["processed"]:out.append(str(d))
        d+=timedelta(days=1)
    return out

def weekly(state,today):
    if today.weekday() not in (5,6):raise ValueError("Plan uniquement le week-end")
    cutoff=indicators.last_closed_friday(today)
    if state["plan"] and state["plan"]["cutoff"]==str(cutoff):return
    if state["end"] and today>date.fromisoformat(state["end"]):return
    missing=missing_sessions(state,today)
    if missing:raise ValueError("Séances à réconcilier avant nouveau plan : "+", ".join(missing))
    if state["start"] is None:
        start=cutoff+timedelta(days=3);state["start"]=str(start);state["end"]=str(start+timedelta(days=DURATION-1))
    rows,summary=market_scan(cutoff,state["positions"])
    state["plan"]=make_plan(state,rows,summary,cutoff)

def daily(state,today):
    if not state["plan"]:raise ValueError("Créer le plan du week-end avant la séance")
    if str(today) in state["processed"]:return
    if today.weekday()>4 or not date.fromisoformat(state["start"])<=today<=date.fromisoformat(state["end"]):return
    if missing_sessions(state,today):raise ValueError("Séances antérieures manquantes : relancer dans l’ordre")
    if not 3<=(today-date.fromisoformat(state["plan"]["cutoff"])).days<=7:raise ValueError("Plan périmé, aucun ordre")
    markets=expected_sessions(today)
    if not markets:return
    import run
    cutoff=date.fromisoformat(state["plan"]["cutoff"])
    tickers=set(state["positions"])|({o["ticker"] for o in state["plan"]["pending"]} if today.weekday()==0 else set())
    qs={t:run.get_session(t,today,False,cutoff) for t in tickers if wr.market(t) in markets}
    etf=run.get_session(ETF,today,False,cutoff) if "eu" in markets else None
    apply_session(state,today,qs,etf,markets)

def drawdown(curve):
    peak=config.CAPITAL;result=0.
    for x in curve:
        peak=max(peak,x["value"]);result=min(result,x["value"]/peak-1)
    return result

def execution_kind(trade):
    """Le moteur utilise des OHLC journaliers : aucun horodatage intraday inventé."""
    why=trade.get("why","")
    if trade["ticker"]==ETF or trade["side"]=="BUY" or why=="gap sous stop" or "à l’ouverture" in why or why=="stop-loss" or "score inférieur à " in why or "cours sous la MM40" in why:
        return "opening"
    if why=="stop-loss en séance" or why.startswith("prise de bénéfices"):
        return "intraday"
    return "unknown"

def simulated_open(trade):
    """Heure théorique d'ouverture, pas heure réelle de passage d'un ordre."""
    if execution_kind(trade)!="opening":return None
    try:
        import exchange_calendars as xc
        t=trade["ticker"]
        cal=xc.get_calendar("XAMS" if t.endswith(".AS") else "XPAR" if wr.market(t)=="eu" else "XNYS")
        stamp=pd.Timestamp(trade["date"])
        if not cal.is_session(stamp):return None
        return cal.session_open(stamp).isoformat()
    except Exception:
        # L'indisponibilité d'une heure de référence ne doit pas bloquer la simulation.
        return None

def journal_details(state):
    """Journal enrichi, coût moyen pondéré frais inclus, sans modifier l'état."""
    trades=sorted(state["reserve_trades"]+state["trades"],key=lambda r:r["date"])
    balances={}
    details=[]
    for trade in trades:
        t=trade["ticker"];qty=trade["qty"];gross=trade["price"]*qty;fee=trade["fee"]
        held,cost=balances.get(t,(0,0.))
        if trade["side"]=="BUY":
            net=gross+fee;held+=qty;cost+=net
            pru=cost/held if held>0 else None
        else:
            net=gross-fee
            pru=cost/held if held>=qty>0 else None
            if pru is None:held,cost=0,0.
            else:
                held-=qty;cost=pru*held
        balances[t]=(held,cost)
        details.append({**trade,"pru_eur":pru,"net_total":net,
                        "execution_kind":execution_kind(trade),"execution_at":simulated_open(trade)})
    etf_qty,etf_cost=balances.get(ETF,(0,0.))
    etf_pru=etf_cost/etf_qty if etf_qty>0 and etf_qty==state["reserve_qty"] else None
    return list(reversed(details))[:50],etf_pru

def report(state):
    eq=value(state);b=state["benchmark"];base=b["cash"]+b["qty"]*b["mark"];plan=state["plan"] or {}
    journal,etf_pru=journal_details(state)
    positions=[{"ticker":t,"qty":p["qty"],"entry":p["entry"],"pru_eur":p["cost"]/p["qty"] if p.get("cost") is not None and p["qty"]>0 else None,"value":p["qty"]*p["last_price"],"stop":p["stop"],
                "half_taken":p.get("half_taken",False),"target_eur":p.get("target_eur")} for t,p in state["positions"].items()]
    return {"version":VERSION,"mode":"Simulation uniquement","start":state["start"],"end":state["end"],
            "as_of":state["processed"][-1] if state["processed"] else None,"initial":config.CAPITAL,
            "equity":round(eq,2),"etf_value":round(reserve_value(state),2),"etf_qty":state["reserve_qty"],"etf_pru":etf_pru,
            "cash":round(state["cash"],2),"stock_value":round(eq-state["cash"]-reserve_value(state),2),
            "benchmark":round(base,2),"perf":eq/config.CAPITAL-1,"benchmark_perf":base/config.CAPITAL-1,
            "drawdown":drawdown(state["equity"]),"benchmark_drawdown":drawdown(b["curve"]),
            "fees":round(sum(t["fee"] for t in state["trades"]+state["reserve_trades"]),2),"benchmark_fees":round(b["fee"],2),
            "curve":state["equity"],"benchmark_curve":b["curve"],"positions":positions,
            "plan":{"cutoff":plan.get("cutoff"),"scan":plan.get("scan"),"candidates":plan.get("candidates",[]),"pending":plan.get("pending",[])},
            "journal":journal,
            "guard_active":eq<=state["peak"]*(1-config.DD_STOP)}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("mode",choices=["weekend","daily"]);p.add_argument("--retry-date",type=date.fromisoformat)
    a=p.parse_args();now=datetime.now(timezone.utc);today=now.date();state=read_state()
    if a.retry_date:
        if a.mode!="daily" or not state["plan"] or a.retry_date>today:raise ValueError("Relance uniquement d’une séance déjà planifiée")
        today=a.retry_date
    if a.mode=="daily" and today==now.date() and now.hour<22:raise ValueError("Attendre 22h UTC")
    (weekly if a.mode=="weekend" else daily)(state,today)
    save_json(STATE,state);save_json(REPORT,report(state))

if __name__=="__main__":main()

