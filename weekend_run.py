"""Scanner hebdomadaire, sans placement d'ordre réel."""
from datetime import date
import sys
import os
import json
from pathlib import Path
import config, data, indicators, scoring

DEMO_FRIDAY = date(2026, 12, 18)
def market(ticker): return "eu" if "." in ticker else "us"
def benchmark_ticker(ticker):
    if ticker == "CSPX.AS": return "SXR8.DE"  # proxy S&P 500 coté en EUR
    if ticker in config.ETF_TICKERS: return config.BENCHMARK_WORLD
    return config.BENCHMARK_EU if market(ticker) == "eu" else config.BENCHMARK_US

def consensus_for(ticker, info, cutoff, currency):
    c = data.load_consensus().get(ticker)
    if c and c.get("source") == "Zonebourse" and c.get("currency") == currency:
        try:
            age = (cutoff - date.fromisoformat(c["date"])).days
            if 0 <= age <= 30 and scoring.consensus_score(c, 1) is not None:
                return c, "Zonebourse (saisie datée)", c["date"]
        except (ValueError, KeyError, TypeError):
            pass
    if info and scoring.valid(info.get("numberOfAnalystOpinions")) and info["numberOfAnalystOpinions"] >= 3:
        return {"target": info.get("targetMeanPrice"), "rating": info.get("recommendationMean")}, "Yahoo Finance", date.today().isoformat()
    return None, "Indisponible", None

def analyse(ticker, demo=False, i=0, execution=False, cutoff=None):
    cutoff = cutoff or (DEMO_FRIDAY if demo else indicators.last_closed_friday())
    etf = ticker in config.ETF_TICKERS
    # Cet univers initial ne contient que des titres cotés en EUR ou USD.
    expected = "EUR" if market(ticker) == "eu" else "USD"
    bench = benchmark_ticker(ticker)
    if demo:
        hist = data.synthetic_history(i, drift=0.0012 - 0.00005*i)
        bh = data.synthetic_history(99, drift=0.0003)
        info = {"currency":expected, "trailingPE":15+i, "returnOnEquity":0.22-0.005*i,
                "debtToEquity":40+10*i,"revenueGrowth":0.15-0.005*i,"profitMargins":0.2}
        cons = {"target":float(hist.Close.iloc[-1])*1.2,"rating":1.8}
        source, source_date = "Simulation", cutoff.isoformat()
    else:
        hist, info = data.fetch_history(ticker), data.fetch_info(ticker)
        bh = data.fetch_history(bench)
        # En cas de devise absente ou inattendue : ne pas engager le portefeuille.
        if not info or info.get("currency") != expected: return None
        cons, source, source_date = consensus_for(ticker, info, cutoff, expected)
    f = indicators.technical_features(hist, cutoff)
    bf = indicators.technical_features(bh, cutoff)
    fx = data.fx_rate(expected, cutoff, demo)
    if not f or fx is None: return None
    tech, mom = scoring.technical_score(f), scoring.momentum_score(f, bf)
    fund = None if etf else scoring.fundamental_score(info)
    co = None if etf else scoring.consensus_score(cons, f["price"])
    score = scoring.global_score(tech, fund, co, mom, etf=etf)
    # Le score actions incomplet ou la tendance insuffisante ne déclenchent pas d'achat.
    f = {**f, "price_eur": f["price"]*fx, "atr_eur": f["atr"]*fx}
    return {"ticker":ticker,"f":f,"tech":tech,"fund":fund,"cons":co,"momentum":mom,
            "score":score,"trend_ok":bool(scoring.trend_ok(f)),"etf":etf,"currency":expected,
            "fx":fx,"benchmark":bench,"regime":market_regime(bf),"chart":indicators.weekly_chart(hist,cutoff) if demo or os.environ.get("NICO_ALLOW_CHART_PUBLICATION")=="1" else [],"consensus_source":("Non applicable" if etf else source),
            "consensus_date":(None if etf else source_date),"cutoff":cutoff.isoformat()}

def scan(demo=False, cutoff=None):
    rows = [r for i,t in enumerate(config.WATCHLIST) if (r:=analyse(t,demo,i,cutoff=cutoff))]
    return sorted(rows, key=lambda r: r["score"] if r["score"] is not None else -1, reverse=True)

def market_regime(f):
    """Filtre de prix de l'indice, pas une prédiction macro-économique."""
    if not f or not all(scoring.valid(f.get(k)) for k in ("price","sma20","sma40")):
        return "indisponible"
    if f["price"] < f["sma40"]:
        return "défavorable"
    if f["price"] > f["sma20"] > f["sma40"]:
        return "favorable"
    return "mixte"

def macro_context(available_day,path="macro_context.json"):
    """Overlay manuel, sourcé et daté. Jamais de contexte inventé."""
    try:
        row=json.loads(Path(path).read_text())
        age=(available_day-date.fromisoformat(row["date"])).days
        if not (0<=age<=7 and row["status"] in ("favorable","neutre","défavorable")
                and row["source"].startswith("https://") and row["summary"].strip()):
            raise ValueError()
        return {k:row[k] for k in ("date","status","source","summary")}
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return {"status":"non renseigné","summary":"Pas d’analyse macro sourcée et récente : prudence."}

def entry_policy(ranked,macro):
    """Filtre régional + budget de nouveaux achats. Les sorties restent libres."""
    eligible=[r for r in ranked if r.get("regime") in ("favorable","mixte")]
    status=macro.get("status")
    if status=="défavorable": return [],0
    cap=config.MAX_NEW_PER_WEEK if status=="favorable" else 1
    # Une zone mixte ne peut pas justifier une deuxième entrée.
    if not any(r.get("regime")=="favorable" for r in eligible):cap=min(cap,1)
    return eligible,cap

def build_portfolio(ranked):
    # La sélection est une liste de candidats, non une obligation d'investir.
    picks = [r for r in ranked if r["score"] is not None and r["score"] >= config.MIN_SCORE and r["trend_ok"]
             and r["f"].get("target") and r["f"]["target"]["upside"] > config.MIN_TECH_UPSIDE]
    # Ne pas tronquer avant le contrôle des titres déjà détenus ou trop chers.
    lines = []
    for p in picks:
        price, atr = p["f"]["price_eur"], p["f"]["atr_eur"]
        distance = config.STOP_ATR_MULT*atr
        if not 0 < distance < price: continue
        qty = min(int(config.MAX_LINE_EUR//price), int(config.MAX_RISK_EUR//distance))
        if qty >= config.MIN_ORDER_QTY:
            lines.append({**p,"alloc":qty*price,"qty":qty,"stop":price-distance})
    return lines

def fmt(x): return "n/d" if x is None else f"{x:.0f}"

def report(ranked, portfolio):
    out = ["# NICO TRADING BOT — Analyse hebdomadaire", "", "Simulation uniquement.", "",
           "## Candidats", ""]
    for p in portfolio:
        out.append(f"- {p['ticker']} : {p['qty']} titres (environ {p['alloc']:.0f} EUR), score {fmt(p['score'])}")
    if not portfolio: out.append("Aucun candidat : pas de nouvel achat.")
    out += ["","| Titre | Global | Technique | Fondamental | Consensus | Momentum |","|---|---|---|---|---|---|"]
    for r in ranked:
        out.append("| " + " | ".join([r["ticker"], *[fmt(r[k]) for k in ("score","tech","fund","cons","momentum")]]) + " |")
    return "\n".join(out)

if __name__ == "__main__":
    ranked = scan("--demo" in sys.argv)
    print(report(ranked, build_portfolio(ranked)))
