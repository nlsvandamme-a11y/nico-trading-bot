"""Scanner hebdomadaire, sans placement d'ordre réel."""
from datetime import date, timedelta
import sys
import os
import json
from pathlib import Path
import config, data, indicators, scoring, universe, portfolio as pf

DEMO_FRIDAY = date(2026, 12, 18)
def market(ticker): return "eu" if "." in ticker else "us"
def benchmark_ticker(ticker, members=None):
    if ticker in config.ETF_BENCHMARKS: return config.ETF_BENCHMARKS[ticker]
    if ticker == "CSPX.AS": return "SXR8.DE"
    if ticker in config.ETF_TICKERS: return config.BENCHMARK_WORLD
    idx=universe.primary_index(ticker,members)
    if idx=="Nasdaq-100": return config.BENCHMARK_NDX
    if idx=="CAC 40": return config.BENCHMARK_CAC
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

def demo_history(ticker):
    # Identifiant stable dans la liste de travail ; même historique en exécution.
    import hashlib
    seed=int.from_bytes(hashlib.sha256(ticker.encode()).digest()[:4],"big")
    return data.synthetic_history(seed,drift=.0012-.00005*(seed%40))

def price_row(ticker,hist,bf,fx,cutoff,bench,indices,eligible=True,demo=False):
    if not data.valid_history(hist):return None
    f=indicators.technical_features(hist,cutoff)
    if not f or fx is None:return None
    tech,mom=scoring.technical_score(f),scoring.momentum_score(f,bf)
    # Bonus borné, sans transformer Bollinger en filtre obligatoire.
    if scoring.valid(tech) and (f.get("bollinger") or {}).get("bullish"):
        tech=min(100,tech+5)
    f={**f,"price_eur":f["price"]*fx,"atr_eur":f["atr"]*fx}
    return {"ticker":ticker,"f":f,"tech":tech,"fund":None,"cons":None,"momentum":mom,
            "score":None,"trend_ok":bool(scoring.trend_ok(f)),"etf":ticker in config.ETF_TICKERS,
            "currency":"EUR" if market(ticker)=="eu" else "USD","fx":fx,"benchmark":bench,
            "regime":market_regime(bf),"chart":indicators.weekly_chart(hist,cutoff) if demo or os.environ.get("NICO_ALLOW_CHART_PUBLICATION")=="1" else [],
            "consensus_source":"Non évalué (préfiltre technique)","consensus_date":None,"cutoff":cutoff.isoformat(),
            "indices":list(indices),"in_universe":eligible,"stage":"technique"}

# Entonnoir exclusif : le premier motif d'exclusion est compté une seule fois.
FILTER_REASONS = ("indice", "tendance", "objectif_absent", "potentiel_insuffisant",
                  "score_absent", "score_insuffisant", "taille", "admissible")

def entry_filter_reason(r, prefilter=False):
    """Audit en lecture seule. Pas de modification des seuils ni des signaux."""
    if not r.get("in_universe",True) or r.get("regime") not in ("favorable","mixte"):
        return "indice"
    if not r["trend_ok"]:return "tendance"
    f=r["f"];target=f.get("target") or {}
    if not scoring.valid(target.get("target_local")):return "objectif_absent"
    # Même comparaison stricte que le moteur d'ordres, en devise locale.
    if not pf.target_pass(f["price"],target["target_local"]):return "potentiel_insuffisant"
    score=(scoring.global_score(r["tech"],100,100,r["momentum"],etf=r["etf"])
           if prefilter else r.get("score"))
    if not scoring.valid(score):return "score_absent"
    if score<config.MIN_SCORE:return "score_insuffisant"
    p,dist=f["price_eur"],config.STOP_ATR_MULT*f["atr_eur"]
    if not 0<dist<p or min(int(config.MAX_LINE_EUR//(p*(1+config.FEE))),int(config.MAX_RISK_EUR//dist))<config.MIN_ORDER_QTY:
        return "taille"
    return "admissible"

def potentially_eligible(r):
    # Le préfiltre utilise un plafond théorique, jamais une note inventée.
    return entry_filter_reason(r,prefilter=True)=="admissible"

def filter_audit(rows,prefilter=False):
    counts=dict.fromkeys(FILTER_REASONS,0)
    for r in rows:
        counts[entry_filter_reason(r,prefilter)]+=1
    return counts


def enrich(r,info,cutoff,demo=False):
    r["stage"]="fondamentaux"
    if not info or info.get("currency")!=r["currency"]:
        r["stage"]="devise/données non vérifiées"
        r["consensus_source"]="Indisponible"
        return r
    if demo:
        cons,source,source_date={"target":r["f"]["price"]*1.2,"rating":1.8},"Simulation",cutoff.isoformat()
    else:
        cons,source,source_date=consensus_for(r["ticker"],info,cutoff,r["currency"])
    r["fund"]=None if r["etf"] else scoring.fundamental_score(info)
    r["cons"]=None if r["etf"] else scoring.consensus_score(cons,r["f"]["price"])
    r["score"]=scoring.global_score(r["tech"],r["fund"],r["cons"],r["momentum"],etf=r["etf"])
    r["consensus_source"]="Non applicable" if r["etf"] else source
    r["consensus_date"]=None if r["etf"] else source_date
    return r

def analyse(ticker,demo=False,i=0,execution=False,cutoff=None):
    cutoff=cutoff or (DEMO_FRIDAY if demo else indicators.last_closed_friday())
    rows=universe.members(cutoff+timedelta(days=3))
    expected="EUR" if market(ticker)=="eu" else "USD"
    bench=benchmark_ticker(ticker,rows)
    hist=demo_history(ticker) if demo else data.fetch_history(ticker)
    bh=demo_history(bench) if demo else data.fetch_history(bench)
    bf=indicators.technical_features(bh,cutoff) if data.valid_history(bh) else None
    r=price_row(ticker,hist,bf,data.fx_rate(expected,cutoff,demo),cutoff,bench,rows.get(ticker,{}).get("indices",[]),ticker in rows,demo)
    if r is None:return None
    info={"currency":expected,"trailingPE":15+i%10,"returnOnEquity":.22,"debtToEquity":40,"revenueGrowth":.15,"profitMargins":.2} if demo else data.fetch_info(ticker)
    return enrich(r,info,cutoff,demo)

def scan_with_summary(demo=False,cutoff=None,held=(),price_loader=None,info_loader=None):
    cutoff=cutoff or (DEMO_FRIDAY if demo else indicators.last_closed_friday())
    effective=cutoff+timedelta(days=3)
    members=universe.members(effective)
    tickers=sorted(set(members)|set(held))
    refs={t:benchmark_ticker(t,members) for t in tickers}
    assets=sorted(set(tickers)|set(refs.values()))
    histories={t:demo_history(t) for t in assets} if demo else (price_loader or data.fetch_histories)(assets)
    features={t:indicators.technical_features(histories.get(t),cutoff) if data.valid_history(histories.get(t)) else None for t in set(refs.values())}
    fx={c:data.fx_rate(c,cutoff,demo) for c in ("EUR","USD")}
    rows=[];requested_full=0
    for t in tickers:
        cur="EUR" if market(t)=="eu" else "USD"
        r=price_row(t,histories.get(t),features[refs[t]],fx[cur],cutoff,refs[t],members.get(t,{}).get("indices",[]),t in members,demo)
        if r is None:continue
        rows.append(r)
    # Enrichissement informatif : ne change pas les filtres d'achat.
    top = sorted((r for r in rows if r["in_universe"] and not r["etf"]),
                 key=lambda r: (-(.7*(r["tech"] or 0)+.3*(r["momentum"] or 0)),r["ticker"]))[:30]
    top_tickers = {r["ticker"] for r in top}
    for r in rows:
        t,cur=r["ticker"],r["currency"]
        if demo or t in held or t in top_tickers or potentially_eligible(r):
            requested_full+=1
            info={"currency":cur,"trailingPE":20,"returnOnEquity":.22,"debtToEquity":40,"revenueGrowth":.15,"profitMargins":.2} if demo else (info_loader or data.fetch_info)(t)
            enrich(r,info,cutoff,demo)
    ranked=sorted(rows,key=lambda r:(-(r["score"] if r["score"] is not None else -1),-r["tech"],r["ticker"]))
    summary=universe.summary(members,effective)
    scanned={r["ticker"] for r in rows if r["in_universe"]}
    coverage={idx:sum(t in scanned for t,r in members.items() if r["kind"]=="stock" and idx in r["indices"])/summary["counts"][idx] for idx in universe.INDEXES}
    universe_rows=[r for r in ranked if r["in_universe"]]
    prefiltered=[r for r in universe_rows if potentially_eligible(r)]
    summary.update(scanned=len(scanned),requested=len(members),missing=sorted(set(members)-scanned),
                   filter_audit=filter_audit(universe_rows,prefilter=True),
                   full_filter_audit=filter_audit(prefiltered),
                   coverage=coverage,index_regimes={idx:market_regime(features.get(ref)) for idx,ref in zip(universe.INDEXES,(config.BENCHMARK_US,config.BENCHMARK_NDX,config.BENCHMARK_CAC))},
                   full_requested=requested_full,full_scored=sum(r["score"] is not None for r in ranked),
                   technical_candidates=sum(potentially_eligible(r) for r in ranked),
                   entry_data_ok=summary["fresh"] and all(v>=config.MIN_SCAN_COVERAGE for v in coverage.values()) and all(features.get(ref) is not None for ref in (config.BENCHMARK_US,config.BENCHMARK_NDX,config.BENCHMARK_CAC)))
    return ranked,summary

def scan(demo=False,cutoff=None):
    return scan_with_summary(demo,cutoff)[0]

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
    eligible=[r for r in ranked if r.get("in_universe",True) and r.get("regime") in ("favorable","mixte")]
    status=macro.get("status")
    if status=="défavorable": return [],0
    cap=config.MAX_NEW_PER_WEEK if status=="favorable" else 1
    # Une zone mixte ne peut pas justifier une deuxième entrée.
    if not any(r.get("regime")=="favorable" for r in eligible):cap=min(cap,1)
    return eligible,cap

def build_portfolio(ranked):
    # La sélection est une liste de candidats, non une obligation d'investir.
    picks = [r for r in ranked if entry_filter_reason(r)=="admissible"]
    # Ne pas tronquer avant le contrôle des titres déjà détenus ou trop chers.
    lines = []
    for p in picks:
        price, atr = p["f"]["price_eur"], p["f"]["atr_eur"]
        distance = config.STOP_ATR_MULT*atr
        if not 0 < distance < price: continue
        qty = min(int(config.MAX_LINE_EUR//(price*(1+config.FEE))), int(config.MAX_RISK_EUR//distance))
        if qty >= config.MIN_ORDER_QTY:
            lines.append({**p,"alloc":qty*price*(1+config.FEE),"qty":qty,"stop":price-distance})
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
    ranked,summary=scan_with_summary("--demo" in sys.argv)
    if "--diagnostic" in sys.argv:
        # Seuls les comptes et la couverture sont publiés, aucun cours ni recommandation actuelle.
        summary["complete_candidates"]=len(build_portfolio(entry_policy(ranked,{"status":"non renseigné"})[0]))
        print(json.dumps(summary,ensure_ascii=False,indent=2))
    else:print(report(ranked,build_portfolio(ranked)))
