"""Transforme les chiffres d'un titre en raisons lisibles : ce qui plaide pour, ce qui plaide contre."""


def _pct(x, signed=True):
    s = f"{x * 100:+.1f}" if signed else f"{x * 100:.1f}"
    return s.replace(".", ",") + " %"


def _n(x, d=1):
    return f"{x:,.{d}f}".replace(",", " ").replace(".", ",")


def technical_signals(f: dict) -> list[dict]:
    out = []
    p, s50, s200 = f["price"], f["sma50"], f["sma200"]
    out.append({"ok": p > s50, "label": (
        f"Le cours ({_n(p, 2)}) est {"au-dessus de" if p > s50 else "sous"} la moyenne mobile 50 jours ({_n(s50, 2)}) : "
        + ("tendance de court terme haussière." if p > s50 else "tendance de court terme faible.")),
        "group": "Technique"})
    out.append({"ok": s50 > s200, "label": (
        f"La moyenne 50 jours est {"au-dessus de" if s50 > s200 else "sous"} la moyenne 200 jours ({_n(s200, 2)}) : "
        + ("tendance de fond haussière." if s50 > s200 else "tendance de fond baissière.")),
        "group": "Technique"})
    out.append({"ok": p > s200, "label": (
        f"Le cours est {"au-dessus de" if p > s200 else "sous"} la moyenne 200 jours, la référence des investisseurs "
        "de long terme."), "group": "Technique"})
    r = f["rsi"]
    if 45 <= r <= 65:
        out.append({"ok": True, "label": f"RSI à {_n(r, 0)} : zone saine, ni surachetée ni essoufflée.", "group": "Technique"})
    elif r > 72:
        out.append({"ok": False, "label": f"RSI à {_n(r, 0)} : titre suracheté, risque de repli à court terme.", "group": "Technique"})
    elif r > 65:
        out.append({"ok": None, "label": f"RSI à {_n(r, 0)} : élan fort mais proche de la surchauffe.", "group": "Technique"})
    elif r >= 35:
        out.append({"ok": None, "label": f"RSI à {_n(r, 0)} : élan modéré.", "group": "Technique"})
    else:
        out.append({"ok": False, "label": f"RSI à {_n(r, 0)} : titre en perte de vitesse.", "group": "Technique"})
    out.append({"ok": f["macd_hist"] > 0, "label": (
        "MACD positif : l'élan est haussier." if f["macd_hist"] > 0 else "MACD négatif : l'élan est baissier."),
        "group": "Technique"})
    out.append({"ok": f["perf_6m"] > 0, "label": f"Évolution sur 6 mois : {_pct(f['perf_6m'])}.", "group": "Technique"})
    d = f["dist_high_52w"]
    out.append({"ok": d > -0.10, "label": (
        "Au plus haut sur 52 semaines." if d > -0.005 else f"À {_pct(d)} de son plus haut sur 52 semaines."),
        "group": "Technique"})
    return out


def fundamental_signals(info: dict | None) -> list[dict]:
    if not info:
        return []
    out = []
    pe = info.get("trailingPE") or info.get("forwardPE")
    if pe:
        out.append({"ok": 0 < pe <= 28, "label": f"PER de {_n(pe, 1)} : "
                    + ("valorisation raisonnable." if 0 < pe <= 28 else "valorisation élevée."), "group": "Fondamental"})
    roe = info.get("returnOnEquity")
    if roe is not None:
        out.append({"ok": roe >= 0.15, "label": f"Rentabilité des capitaux propres (ROE) : {_pct(roe, False)}.",
                    "group": "Fondamental"})
    de = info.get("debtToEquity")
    if de is not None:
        out.append({"ok": de < 100, "label": f"Dette / capitaux propres : {_n(de, 0)} %.", "group": "Fondamental"})
    g = info.get("revenueGrowth")
    if g is not None:
        out.append({"ok": g > 0.05, "label": f"Croissance du chiffre d'affaires : {_pct(g)}.", "group": "Fondamental"})
    m = info.get("profitMargins")
    if m is not None:
        out.append({"ok": m > 0.10, "label": f"Marge nette : {_pct(m, False)}.", "group": "Fondamental"})
    return out


def consensus_signals(cons: dict | None, price: float) -> list[dict]:
    if not cons:
        return []
    out = []
    if cons.get("target"):
        up = cons["target"] / price - 1
        out.append({"ok": up > 0.05, "label": f"Objectif de cours moyen des analystes : {_n(cons['target'], 2)} ({_pct(up)}).",
                    "group": "Consensus"})
    if cons.get("rating"):
        out.append({"ok": cons["rating"] <= 2.5, "label": f"Note moyenne des analystes : {_n(cons['rating'], 1)} sur 5 (1 = achat fort).",
                    "group": "Consensus"})
    return out


def all_signals(r: dict, info: dict | None, cons: dict | None) -> list[dict]:
    sig = technical_signals(r["f"]) + fundamental_signals(info) + consensus_signals(cons, r["f"]["price"])
    if not info:
        sig.append({"ok": None, "label": "Pas de données fondamentales disponibles : ce critère n'entre pas dans le score.", "group": "Fondamental"})
    if not cons:
        sig.append({"ok": None, "label": "Pas de consensus des analystes saisi : ce critère n'entre pas dans le score.", "group": "Consensus"})
    return sig
