"""Portefeuille virtuel + regles de risque. Etat sauvegarde dans portfolio.json."""
import json
import pathlib
from datetime import date

import config

FEE = 0.001            # 0,1 % de frais par ordre (hypothese prudente)
DD_STOP = 0.15         # si le portefeuille perd 15 % depuis son pic : plus d'achats
STATE = pathlib.Path("portfolio.json")


def new_state():
    return {"cash": config.CAPITAL, "positions": {}, "trades": [], "equity": [], "peak": config.CAPITAL}


def load(path=STATE):
    p = pathlib.Path(path)
    return json.loads(p.read_text()) if p.exists() else new_state()


def save(state, path=STATE):
    pathlib.Path(path).write_text(json.dumps(state, indent=2))


def equity(state, prices):
    return state["cash"] + sum(p["qty"] * prices.get(t, p["entry"]) for t, p in state["positions"].items())


def plan_orders(state, picks, prices):
    """picks : lignes de build_portfolio (ticker, score, atr...). Retourne la liste des ordres du lundi."""
    orders = []
    wanted = {p["ticker"] for p in picks}
    # Ventes : sorti du top, ou stop touche
    for t, pos in state["positions"].items():
        px = prices.get(t, pos["entry"])
        if px <= pos["stop"]:
            orders.append({"side": "SELL", "ticker": t, "qty": pos["qty"], "why": "stop-loss"})
        elif t not in wanted:
            orders.append({"side": "SELL", "ticker": t, "qty": pos["qty"], "why": "sorti de la selection"})
    # Achats : respecte max positions, poids max, cash minimum, coupe-circuit drawdown
    eq = equity(state, prices)
    if eq < state["peak"] * (1 - DD_STOP):
        return orders  # coupe-circuit : on ne rachete pas
    sold = {o["ticker"] for o in orders}
    kept = [t for t in state["positions"] if t not in sold]
    cash = state["cash"] + sum(prices.get(o["ticker"], 0) * o["qty"] for o in orders)
    room = config.MAX_POSITIONS - len(kept)
    for p in picks:
        if room <= 0 or p["ticker"] in kept:
            continue
        alloc = min(p["alloc"], eq * config.MAX_WEIGHT, cash - eq * config.MIN_CASH)
        qty = int(alloc // p["f"]["price"])
        if qty > 0:
            orders.append({"side": "BUY", "ticker": p["ticker"], "qty": qty,
                           "stop": p["f"]["price"] - config.STOP_ATR_MULT * p["f"]["atr"],
                           "why": f"score {p['score']:.0f}"})
            cash -= qty * p["f"]["price"] * (1 + FEE)
            room -= 1
    return orders


def execute(state, orders, prices, day=None):
    day = day or date.today().isoformat()
    for o in orders:
        px = prices[o["ticker"]]
        if o["side"] == "SELL":
            pos = state["positions"].pop(o["ticker"])
            state["cash"] += o["qty"] * px * (1 - FEE)
            state["trades"].append({"date": day, "side": "SELL", "ticker": o["ticker"], "qty": o["qty"],
                                    "price": px, "pnl": (px - pos["entry"]) * o["qty"], "why": o["why"]})
        else:
            cost = o["qty"] * px * (1 + FEE)
            if cost > state["cash"]:
                continue
            state["cash"] -= cost
            state["positions"][o["ticker"]] = {"qty": o["qty"], "entry": px, "stop": o["stop"], "date": day}
            state["trades"].append({"date": day, "side": "BUY", "ticker": o["ticker"], "qty": o["qty"],
                                    "price": px, "why": o["why"]})
    return state


def trail_stops(state, atrs, prices):
    """Stop suiveur : ne descend jamais."""
    for t, pos in state["positions"].items():
        if t in atrs and t in prices:
            pos["stop"] = max(pos["stop"], prices[t] - config.STOP_ATR_MULT * atrs[t])


def mark(state, prices, day=None):
    eq = equity(state, prices)
    state["peak"] = max(state["peak"], eq)
    state["equity"].append({"date": day or date.today().isoformat(), "value": round(eq, 2)})
    return eq


def stats(state):
    eq = [e["value"] for e in state["equity"]]
    sells = [t for t in state["trades"] if t["side"] == "SELL"]
    wins = [t for t in sells if t["pnl"] > 0]
    peak, mdd = 0, 0
    for v in eq:
        peak = max(peak, v)
        mdd = min(mdd, v / peak - 1)
    return {"perf": (eq[-1] / config.CAPITAL - 1) if eq else 0.0, "max_drawdown": mdd,
            "trades_clos": len(sells), "taux_reussite": (len(wins) / len(sells)) if sells else None}
