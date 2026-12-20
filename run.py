"""Plan figé le samedi, simulation des séances après clôture, aucun ordre réel."""
import argparse
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import config, data, indicators, portfolio as pf, weekend_run as wr, export_data, macro as macro_data

def paths(demo):
    return (Path("portfolio_demo.json"),Path("plan_demo.json")) if demo else (pf.STATE,Path("plan.json"))

def write_json(path,value):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value,indent=2,allow_nan=False))
    tmp.replace(path)

def weekly(demo=False,today=None):
    today=today or (wr.DEMO_FRIDAY+timedelta(days=1) if demo else datetime.now(timezone.utc).date())
    cutoff=indicators.last_closed_friday(today)
    if today.weekday()!=5: raise ValueError("Le plan doit être produit le samedi après clôture.")
    state_path,plan_path=paths(demo)
    state=pf.load(state_path)
    if plan_path.exists():
        existing=json.loads(plan_path.read_text())
        if existing["cutoff"]==cutoff.isoformat():
            return existing
    ranked=wr.scan(demo,cutoff)
    prices={r["ticker"]:r["f"]["price_eur"] for r in ranked}
    macro={"status":"non renseigné","summary":"Simulation sans donnée macro réelle."} if demo else macro_data.context(today)
    if not demo:
        manual=wr.macro_context(today)
        # Le commentaire manuel peut renforcer la prudence, jamais assouplir le filtre automatique.
        if manual["status"] in ("défavorable","neutre"):
            macro["manual"]=manual
            if manual["status"]=="défavorable" or macro["status"]=="favorable":
                macro["status"]=manual["status"]
                macro["summary"]+=" · Prudence renforcée par la saisie manuelle."
    eligible,cap=wr.entry_policy(ranked,macro)
    picks=wr.build_portfolio(eligible)
    if not state["trades"]: cap=min(cap,config.FIRST_ENTRY_MAX)
    orders=pf.plan_orders(state,picks,prices,ranked,entry_limit=cap)
    plan={"cutoff":cutoff.isoformat(),"demo":demo,"macro":macro,"entry_limit":cap,"ranked":ranked,"orders":orders,"pending":orders.copy()}
    # Un stop fixé samedi ne s'applique qu'aux séances suivantes.
    pf.trail_stops(state,{r["ticker"]:r["f"]["atr_eur"] for r in ranked},prices)
    pf.save(state,state_path)
    write_json(plan_path,plan)
    export_data.publish(state,plan,prices,demo)
    return plan

def get_session(ticker,session,demo,cutoff):
    currency="EUR" if wr.market(ticker)=="eu" else "USD"
    if demo:
        hist=data.synthetic_history(config.WATCHLIST.index(ticker),drift=0.0012-0.00005*config.WATCHLIST.index(ticker))
        raw=data.session_prices(hist,cutoff)
    else:
        raw=data.session_prices(data.fetch_history(ticker),session)
    previous=data.fx_rate(currency,session-timedelta(days=1),demo)
    closing=data.fx_rate(currency,session,demo)
    if not raw or previous is None or closing is None: return None
    # Faute de cotations FX intraday, taux de la veille pour l'ouverture et le stop,
    # dernier taux journalier pour la valorisation. Approximation documentée.
    return {"open":raw["open"]*previous,"low":raw["low"]*previous,"close":raw["close"]*closing}

def daily(demo=False,today=None,quotes=None):
    today=today or (wr.DEMO_FRIDAY+timedelta(days=3) if demo else datetime.now(timezone.utc).date())
    if today.weekday()>4: raise ValueError("Pas de simulation de séance le week-end.")
    state_path,plan_path=paths(demo)
    if not plan_path.exists(): raise ValueError("Aucun plan hebdomadaire : lancer weekend avant daily.")
    plan=json.loads(plan_path.read_text())
    cutoff=date.fromisoformat(plan["cutoff"])
    if not 3 <= (today-cutoff).days <= 7: raise ValueError("Plan périmé : pas de nouvel ordre.")
    state=pf.load(state_path)
    tag=today.isoformat()
    if tag in state["processed"]: return state
    tickers=set(state["positions"])|{o["ticker"] for o in plan["pending"]}
    qs=quotes if quotes is not None else {t:q for t in tickers if (q:=get_session(t,today,demo,cutoff))}
    opens={t:q["open"] for t,q in qs.items()}
    # Le gap est traité à l'ouverture, avant les ordres d'entrée.
    gap_orders=[]
    for t,pos in state["positions"].items():
        q=qs.get(t)
        if q and q["open"]<=pos["stop"]:
            gap_orders.append({"side":"SELL","ticker":t,"qty":pos["qty"],"why":"gap sous stop"})
    pf.execute(state,gap_orders,opens,tag)
    stopped={o["ticker"] for o in gap_orders}
    # Ordres du plan valables le lundi uniquement : en l'absence de cotation,
    # ne jamais inventer un prix ni simuler un achat à une ouverture passée.
    if today.weekday()==0:
        candidates=[o for o in plan["pending"] if o["ticker"] not in stopped and o["ticker"] in opens]
        pf.execute(state,candidates,opens,tag)
    plan["pending"]=[]
    # Un stop touché plus tard ne finance pas rétroactivement les entrées de l'ouverture.
    stop_orders=[];fills={}
    for t,pos in state["positions"].items():
        q=qs.get(t)
        if q and q["low"]<=pos["stop"]:
            stop_orders.append({"side":"SELL","ticker":t,"qty":pos["qty"],"why":"stop-loss en séance"})
            fills[t]=min(q["open"],pos["stop"])
    pf.execute(state,stop_orders,fills,tag)
    closes={t:q["close"] for t,q in qs.items()}
    # Ne pas inscrire une valorisation complète si des cours de positions manquent.
    if all(t in closes for t in state["positions"]):
        pf.mark(state,closes,tag)
    else:
        for t,p in state["positions"].items():
            if t in closes: p["last_price"]=closes[t]
    state["processed"].append(tag)
    pf.save(state,state_path)
    write_json(plan_path,plan)
    export_data.publish(state,plan,closes,demo)
    return state

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=["weekend","daily"])
    parser.add_argument("--demo",action="store_true")
    args=parser.parse_args()
    if not args.demo and args.mode=="daily" and datetime.now(timezone.utc).hour<22:
        raise SystemExit("Attendre 22h UTC pour simuler à partir de la séance terminée.")
    if args.mode=="weekend": weekly(args.demo)
    else: daily(args.demo)
