"""Publication d'un rapport de simulation ; les données fictives restent isolées."""
import json
import os
import pathlib
from datetime import datetime, timezone
import config
import portfolio as pf

def details(r, include_chart=False):
    f=r["f"]
    return {
        "cutoff":r.get("cutoff"),"price_local":f.get("price"),"sma20":f.get("sma20"),
        "sma40":f.get("sma40"),"rsi":f.get("rsi"),"macd_hist":f.get("macd_hist"),
        "volume_ratio":f.get("volume_ratio"),"high20":f.get("high20"),"atr":f.get("atr"),
        "perf_3m":f.get("perf_3m"),"perf_6m":f.get("perf_6m"),"benchmark":r.get("benchmark"),
        "target":f.get("target"),
        "chart":r.get("chart",[]) if include_chart else [],
        "chart_status":"available" if include_chart and r.get("chart") else "not_published",
    }

def publish(state,plan,prices,demo=False):
    # La série dérivée est optionnelle sur le site public jusqu'à validation des droits.
    include_chart=demo or os.environ.get("NICO_ALLOW_CHART_PUBLICATION")=="1"
    eq=pf.equity(state,prices)
    positions=[]
    for t,p in state["positions"].items():
        px=prices.get(t,p.get("last_price",p["entry"]))
        cost=p.get("cost",p["entry"]*p["qty"]*(1+pf.FEE))
        pnl=px*p["qty"]*(1-pf.FEE)-cost
        positions.append({"ticker":t,"qty":p["qty"],"entry":p["entry"],"price":px,"stop":p["stop"],
                          "pnl":pnl,"pnl_pct":pnl/cost,"stale":t not in prices,
                          "initial_qty":p.get("initial_qty",p["qty"]),"half_taken":p.get("half_taken",False),
                          "target_local":p.get("target_local"),"target_eur":p.get("target_eur"),
                          "target_method":p.get("target_method"),"take_profit_estimate":pf.planned_take_profit(p)})
    latest_day=max([plan["cutoff"]]+[e["date"] for e in state["equity"]])
    out={"generated":datetime.now(timezone.utc).isoformat(timespec="minutes"),
         "cutoff":plan["cutoff"],"demo":demo,"capital":config.CAPITAL,
         "portfolio":{"equity":round(eq,2),"cash":round(state["cash"],2),
                      "perf":eq/config.CAPITAL-1,"positions":positions,"curve":state["equity"],"stats":pf.stats(state),
                      "capacity":pf.position_limit(state,prices,latest_day)},
         "scan":plan.get("scan"),"macro":plan.get("macro"),"entry_limit":plan.get("entry_limit"),
         "orders":plan["pending"],"decisions":plan.get("orders",plan["pending"]),
         "executions":[t for t in state["trades"] if t["date"]>plan["cutoff"]], "journal":state["trades"][-50:], "ranking":[{"ticker":r["ticker"],"score":r["score"],"tech":r["tech"],
             "fund":r["fund"],"cons":r["cons"],"momentum":r["momentum"],"price":r["f"]["price_eur"],
             "indices":r.get("indices",[]),"stage":r.get("stage"),"in_universe":r.get("in_universe",True),"etf":r["etf"],"currency":r["currency"],"consensus_source":r["consensus_source"],
             "consensus_date":r["consensus_date"],"trend_ok":r["trend_ok"],"regime":r.get("regime"),"analysis":details(r,include_chart)} for r in plan["ranked"]],
         "rules":{"max_positions":config.MAX_POSITIONS,"max_bonus_positions":config.MAX_BONUS_POSITIONS,
             "min_tech_upside":config.MIN_TECH_UPSIDE,"take_profit":config.TAKE_PROFIT,
             "quarter_target":config.QUARTER_TARGET,"quarter_days":config.QUARTER_DAYS,"min_order_qty":config.MIN_ORDER_QTY,"max_weight":config.MAX_WEIGHT,"max_line_eur":config.MAX_LINE_EUR,
             "max_risk_eur":config.MAX_RISK_EUR,"max_total_risk_eur":config.MAX_TOTAL_RISK_EUR,
             "min_cash":config.MIN_CASH,"stop_atr":config.STOP_ATR_MULT,"min_score":config.MIN_SCORE,
             "dd_stop":config.DD_STOP,"objective":config.TARGET_ANNUAL,"exit_score":config.EXIT_SCORE,
             "max_new_per_week":config.MAX_NEW_PER_WEEK,"first_entry_max":config.FIRST_ENTRY_MAX,
             "weights":config.WEIGHTS,"etf_weights":config.ETF_WEIGHTS,"fee":config.FEE}}
    dest=pathlib.Path("site/data");dest.mkdir(parents=True,exist_ok=True)
    (dest/("latest_demo.json" if demo else "latest.json")).write_text(json.dumps(out,indent=1,allow_nan=False))
