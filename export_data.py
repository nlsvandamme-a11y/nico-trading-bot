"""Genere site/data/latest.json : ce que l'appli web affiche.

Usage :  python export_data.py          (donnees reelles)
         python export_data.py --demo   (donnees fictives)
"""
import json
import math
import pathlib
import sys
from datetime import datetime

import companies
import config
import explain
import portfolio as pf
import weekend_run as wr


def clean(x):
    """JSON strict : NaN/inf deviennent null (le navigateur refuse NaN) ; types numpy convertis."""
    if hasattr(x, "item") and not isinstance(x, (dict, list)):
        x = x.item()
    if isinstance(x, float) and not math.isfinite(x):
        return None
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items()}
    if isinstance(x, list):
        return [clean(v) for v in x]
    return x


def main(demo: bool):
    res = [r for i, t in enumerate(config.WATCHLIST) if (r := wr.analyse(t, demo, i)) and r["score"] is not None]
    ranked = sorted(res, key=lambda r: r["score"], reverse=True)
    picks = wr.build_portfolio(ranked)
    prices = {r["ticker"]: r["f"]["price"] for r in res}
    state = pf.load("portfolio_demo.json" if demo else pf.STATE)
    orders = pf.plan_orders(state, picks, prices)
    eq = pf.equity(state, prices)
    positions = []
    for t, p in state["positions"].items():
        px = prices.get(t, p["entry"])
        positions.append({"ticker": t, "qty": p["qty"], "entry": p["entry"], "price": px,
                          "stop": p["stop"], "pnl": (px - p["entry"]) * p["qty"],
                          "pnl_pct": px / p["entry"] - 1})
    details = {}
    for r in ranked:
        sig = explain.all_signals(r, r.get("info"), r.get("consensus"))
        ident = companies.identity(r["ticker"], (r.get("info") or {}).get("longName"))
        details[r["ticker"]] = {**ident, "signals": sig, "series": r.get("series"),
                                "sma50": r["f"]["sma50"], "sma200": r["f"]["sma200"], "atr": r["f"]["atr"],
                                "score": r["score"], "tech": r["tech"], "fund": r["fund"], "cons": r["cons"]}
    out = {
        "generated": datetime.now().isoformat(timespec="minutes"),
        "demo": demo,
        "capital": config.CAPITAL,
        "portfolio": {"equity": round(eq, 2), "cash": round(state["cash"], 2),
                      "perf": eq / config.CAPITAL - 1, "positions": positions,
                      "curve": state["equity"], "stats": pf.stats(state)},
        "orders": orders,
        "details": details,
        "ranking": [{"ticker": r["ticker"], "score": r["score"], "tech": r["tech"],
                     "fund": r["fund"], "cons": r["cons"], "price": r["f"]["price"]} for r in ranked],
        "rules": {"max_positions": config.MAX_POSITIONS, "max_weight": config.MAX_WEIGHT,
                  "min_cash": config.MIN_CASH, "stop_atr": config.STOP_ATR_MULT,
                  "min_score": config.MIN_SCORE},
    }
    dest = pathlib.Path("site/data")
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "latest.json").write_text(json.dumps(clean(out), indent=1, allow_nan=False))
    print(f"OK : {len(ranked)} titres, {len(orders)} ordres -> site/data/latest.json")


if __name__ == "__main__":
    main("--demo" in sys.argv)
