"""Analyse du week-end : classe l'univers, choisit max 8 titres, genere le rapport du lundi.

Usage :  python weekend_run.py          (donnees reelles Yahoo)
         python weekend_run.py --demo   (donnees fictives, test hors-ligne)
"""
import sys
from datetime import date

import config
import data
import indicators
import scoring


def analyse(ticker, demo=False, i=0, execution=False):
    """execution=True : lancement du lundi soir. L'analyse porte sur les donnees jusqu'a vendredi,
    et on recupere l'ouverture et la cloture de lundi pour executer et valoriser."""
    next_open = next_close = None
    if demo:
        hist = data.synthetic_history(i, drift=0.0008 - 0.00005 * i)
        if execution:
            next_open = next_close = float(hist["Close"].iloc[-1])
        info = {"trailingPE": 15 + i, "returnOnEquity": 0.22 - 0.005 * i,
                "debtToEquity": 40 + 10 * i, "revenueGrowth": 0.15 - 0.005 * i, "profitMargins": 0.2}
        cons = {"target": hist["Close"].iloc[-1] * (1.2 - 0.01 * i), "rating": 1.8 + 0.1 * (i % 5)}
    else:
        hist, info = data.fetch_history(ticker), data.fetch_info(ticker)
        cons = data.load_consensus().get(ticker)
        if execution and hist is not None and len(hist) > 1:
            # Seance du jour = lundi seulement si la derniere barre est datee d'aujourd'hui
            if hist.index[-1].date() == date.today():
                next_open = float(hist["Open"].iloc[-1])
                next_close = float(hist["Close"].iloc[-1])
                hist = hist.iloc[:-1]
    f = indicators.technical_features(hist)
    if not f:
        return None
    t = scoring.technical_score(f)
    fu = scoring.fundamental_score(info)
    co = scoring.consensus_score(cons, f["price"])
    return {"ticker": ticker, "f": f, "tech": t, "fund": fu, "cons": co,
            "score": scoring.global_score(t, fu, co),
            "next_open": next_open, "next_close": next_close,
            "series": indicators.chart_series(hist),
            "info": {k: info.get(k) for k in ("trailingPE", "forwardPE", "returnOnEquity", "debtToEquity",
                                              "revenueGrowth", "profitMargins", "longName")} if info else None,
            "consensus": cons}


def build_portfolio(ranked):
    picks = [r for r in ranked if r["score"] >= config.MIN_SCORE][: config.MAX_POSITIONS]
    investable = config.CAPITAL * (1 - config.MIN_CASH)
    total = sum(p["score"] for p in picks) or 1
    lines = []
    for p in picks:
        alloc = min(investable * p["score"] / total, config.CAPITAL * config.MAX_WEIGHT)
        price = p["f"]["price"]
        lines.append({**p, "alloc": alloc, "qty": int(alloc // price),
                      "stop": price - config.STOP_ATR_MULT * p["f"]["atr"]})
    return lines


def fmt(x):
    return "n/d" if x is None else f"{x:.0f}"


def report(ranked, portfolio):
    out = [f"# NICO TRADING BOT - Rapport du {date.today():%d/%m/%Y}", "",
           "Portefeuille virtuel, aucune garantie de rendement. Ce n'est pas un conseil en investissement.", "",
           "## Decisions pour lundi", ""]
    if not portfolio:
        out.append("Aucun titre ne passe le seuil : on reste en cash.")
    for p in portfolio:
        out.append(f"- ACHAT {p['ticker']} : {p['qty']} titres (~{p['alloc']:.0f} EUR), "
                   f"stop {p['stop']:.2f}, score {p['score']:.0f}")
    out += ["", "## Classement complet", "", "| Titre | Global | Tech | Fond. | Consensus |", "|---|---|---|---|---|"]
    for r in ranked:
        out.append(f"| {r['ticker']} | {fmt(r['score'])} | {fmt(r['tech'])} | {fmt(r['fund'])} | {fmt(r['cons'])} |")
    return "\n".join(out)


if __name__ == "__main__":
    demo = "--demo" in sys.argv
    tickers = config.WATCHLIST
    res = [r for i, t in enumerate(tickers) if (r := analyse(t, demo, i)) and r["score"] is not None]
    ranked = sorted(res, key=lambda r: r["score"], reverse=True)
    text = report(ranked, build_portfolio(ranked))
    open("rapport.md", "w").write(text)
    print(text)
