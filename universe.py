"""Instantané sourcé des trois indices, distinct des historiques de prix.
Le calendrier explicite empêche de confondre une annonce et sa date d'effet.
"""
from datetime import date
import json
from pathlib import Path
from collections import Counter

FILE = Path(__file__).parent / "site/data/universe.json"
SNAPSHOT = json.loads(FILE.read_text())
INDEXES = ("S&P 500", "Nasdaq-100", "CAC 40")
MAX_AGE_DAYS = 45

def members(on=None):
    """Liste de travail au jour d'exécution prévu (un ticker, plusieurs indices)."""
    on = on or max(date.fromisoformat(p["date"]) for p in SNAPSHOT["changes"])
    if isinstance(on,str): on = date.fromisoformat(on)
    rows = {r["ticker"]:{**r,"indices":list(r["indices"])} for r in SNAPSHOT["rows"]}
    for p in sorted(SNAPSHOT["changes"],key=lambda p:p["date"]):
        if on < date.fromisoformat(p["date"]):continue
        for t in p["remove"]:
            if t not in rows or p["index"] not in rows[t]["indices"]:
                raise ValueError(f"Changement d'indice incohérent : {t}")
            rows[t]["indices"].remove(p["index"])
        for a in p["add"]:
            t=a["ticker"]
            if t not in rows: rows[t]={**a,"indices":[]}
            if p["index"] not in rows[t]["indices"]: rows[t]["indices"].append(p["index"])
    return {t:r for t,r in sorted(rows.items()) if r["indices"]}

def fresh(on):
    if isinstance(on,str): on=date.fromisoformat(on)
    age=(on-date.fromisoformat(SNAPSHOT["as_of"])).days
    return 0 <= age <= MAX_AGE_DAYS

def issuer_groups():
    # Même CIK = même émetteur ; classes A/C, A/B ne créent pas deux expositions.
    rows=members().values()
    counts=Counter(r.get("cik") for r in rows if r.get("cik"))
    return {r["ticker"]:"CIK:"+r["cik"] for r in rows if r.get("cik") and counts[r["cik"]]>1}

def summary(rows,on):
    stocks=[r for r in rows.values() if r["kind"]=="stock"]
    counts={idx:sum(idx in r["indices"] for r in stocks) for idx in INDEXES}
    return {"composition_date":SNAPSHOT["as_of"],"retrieved":SNAPSHOT["retrieved"],
            "effective_date":on.isoformat() if isinstance(on,date) else on,
            "fresh":fresh(on),"max_age_days":MAX_AGE_DAYS,"stock_count":len(stocks),
            "etf_count":len(rows)-len(stocks),"counts":counts,
            "overlaps":sum(len(r["indices"])>1 for r in stocks),
            "sources":{idx:SNAPSHOT["sources"][idx] for idx in INDEXES},
            "announced_changes":[{"date":p["date"],"index":p["index"],"source":p["source"]} for p in SNAPSHOT["changes"]]}

def primary_index(ticker,rows=None):
    r=(rows if rows is not None else members()).get(ticker,{})
    # Priorité Nasdaq-100 pour les doubles appartenances : règle stable, pas
    # de choix opportuniste de la tendance la plus favorable.
    return next((i for i in ("Nasdaq-100","S&P 500","CAC 40") if i in r.get("indices",[])),None)
