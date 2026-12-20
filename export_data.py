"""Publication d'un rapport de simulation ; les données fictives restent isolées."""
import json
import pathlib
from datetime import datetime, timezone
import config
import portfolio as pf

def publish(state,plan,prices,demo=False):
    eq=pf.equity(state,prices)
    positions=[]
    for t,p in state["positions"].items():
        px=prices.get(t,p.get("last_price",p["entry"]))
        cost=p.get("cost",p["entry"]*p["qty"]*(1+pf.FEE))
        pnl=px*p["qty"]*(1-pf.FEE)-cost
        positions.append({"ticker":t,"qty":p["qty"],"entry":p["entry"],"price":px,"stop":p["stop"],
                          "pnl":pnl,"pnl_pct":pnl/cost,"stale":t not in prices})
    out={"generated":datetime.now(timezone.utc).isoformat(timespec="minutes"),
         "cutoff":plan["cutoff"],"demo":demo,"capital":config.CAPITAL,
         "portfolio":{"equity":round(eq,2),"cash":round(state["cash"],2),
                      "perf":eq/config.CAPITAL-1,"positions":positions,"curve":state["equity"],"stats":pf.stats(state)},
         "orders":plan["pending"],"ranking":[{"ticker":r["ticker"],"score":r["score"],"tech":r["tech"],
             "fund":r["fund"],"cons":r["cons"],"momentum":r["momentum"],"price":r["f"]["price_eur"],
             "etf":r["etf"],"currency":r["currency"],"consensus_source":r["consensus_source"],
             "consensus_date":r["consensus_date"],"trend_ok":r["trend_ok"]} for r in plan["ranked"]],
         "rules":{"max_positions":config.MAX_POSITIONS,"max_weight":config.MAX_WEIGHT,"max_line_eur":config.MAX_LINE_EUR,
             "max_risk_eur":config.MAX_RISK_EUR,"max_total_risk_eur":config.MAX_TOTAL_RISK_EUR,
             "min_cash":config.MIN_CASH,"stop_atr":config.STOP_ATR_MULT,"min_score":config.MIN_SCORE,
             "dd_stop":config.DD_STOP,"objective":config.TARGET_ANNUAL}}
    dest=pathlib.Path("site/data");dest.mkdir(parents=True,exist_ok=True)
    (dest/("latest_demo.json" if demo else "latest.json")).write_text(json.dumps(out,indent=1,allow_nan=False))
