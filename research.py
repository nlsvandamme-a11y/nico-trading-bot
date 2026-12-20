"""Recherche encadrée : assouplir les filtres d'entrée UN PAR UN, sans jamais toucher au moteur réel.

Protocole fixé AVANT d'examiner les résultats (ne pas le modifier après coup) :

1. Les variantes ci-dessous sont les seules testées. Chacune change au plus deux réglages.
2. Calibrage sur 2021-2023, validation sur 2024-2025. La validation ne sert jamais à choisir.
3. Règle de choix, appliquée sur le calibrage seul : parmi les variantes dont le recul maximal
   reste supérieur à -15 %, retenir celle au meilleur rendement annualisé, à condition qu'elle
   batte la référence d'au moins 1 point par an. Sinon, la référence est conservée.
4. Le résultat de validation de la variante retenue est ensuite lu une seule fois.
   Un bon calibrage suivi d'une mauvaise validation signifie : réglage taillé pour le passé, on l'abandonne.

Biais connus : composition actuelle des indices (survivance), pas d'archives macro ni fondamentales
(modèle technique + momentum), frais 0,1 %, pas de spread ni de fiscalité. Rien ici ne prouve un rendement futur.
Un seul réglage change le moteur de production : celui que décide l'utilisatrice, à la main, après lecture.
"""
import argparse
from contextlib import contextmanager
from datetime import date
import json
from pathlib import Path

import backtest
import config

PERIODS = [("calibrage", date(2021, 1, 1), date(2023, 12, 31)),
           ("validation", date(2024, 1, 1), date(2025, 12, 31))]

VARIANTS = [
    ("Référence V7", {}),
    ("Score d'entrée 75", {"MIN_SCORE": 75}),
    ("Score d'entrée 70", {"MIN_SCORE": 70}),
    ("Score d'entrée 65", {"MIN_SCORE": 65}),
    ("Objectif graphique minimal 15 %", {"MIN_TECH_UPSIDE": 0.15}),
    ("Objectif graphique minimal 10 %", {"MIN_TECH_UPSIDE": 0.10}),
    ("Score 70 + objectif 15 %", {"MIN_SCORE": 70, "MIN_TECH_UPSIDE": 0.15}),
    ("Score 70 + objectif 10 %", {"MIN_SCORE": 70, "MIN_TECH_UPSIDE": 0.10}),
    ("Score 65 + objectif 10 %", {"MIN_SCORE": 65, "MIN_TECH_UPSIDE": 0.10}),
]
MAX_DRAWDOWN_FLOOR = -0.15
MIN_EDGE = 0.01
METRICS = ("net_return", "annualized_return", "max_drawdown", "avg_exposure", "peak_exposure", "mean_positions",
           "executed_buys", "closed_trades", "win_rate", "fees_eur", "weeks_with_candidates", "weeks_with_buy_plan",
           "weeks_candidates_but_no_buy_plan", "annual_returns", "benchmarks_total_return_eur")


@contextmanager
def overrides(values):
    unknown = [k for k in values if not hasattr(config, k)]
    if unknown:
        raise KeyError(f"Réglage inconnu : {unknown}")
    original = {k: getattr(config, k) for k in values}
    try:
        for k, v in values.items():
            setattr(config, k, v)
        yield
    finally:
        for k, v in original.items():
            setattr(config, k, v)


def run_variants(hist, universe, periods=PERIODS, variants=VARIANTS, synthetic=False):
    caches = {name: {} for name, _, _ in periods}  # notes hebdomadaires partagées : elles ne dépendent pas des seuils
    out = []
    for label, values in variants:
        row = {"variante": label, "reglages": values, "periodes": {}}
        with overrides(values):
            for name, start, end in periods:
                r = backtest.replay(hist, universe, start, end, None, synthetic, caches[name])
                row["periodes"][name] = {**{k: r[k] for k in METRICS},
                                         "raisons_de_rejet": dict(sorted(r["filter_audit_title_weeks"].items(),
                                                                         key=lambda kv: -kv[1])[:4])}
        out.append(row)
    return out


def choose(rows):
    """Règle 3 du protocole, calibrage uniquement."""
    base = rows[0]["periodes"]["calibrage"]["annualized_return"]
    ok = [r for r in rows[1:] if r["periodes"]["calibrage"]["max_drawdown"] > MAX_DRAWDOWN_FLOOR]
    ok = [r for r in ok if r["periodes"]["calibrage"]["annualized_return"] >= base + MIN_EDGE]
    if not ok:
        return rows[0]["variante"]
    best = max(ok, key=lambda r: (r["periodes"]["calibrage"]["annualized_return"], -len(r["reglages"])))
    return best["variante"]


def pct(x, signed=False):
    return "n/d" if x is None else (f"{x * 100:+.1f} %" if signed else f"{x * 100:.1f} %")


def markdown(rows, chosen, meta):
    lines = ["# Recherche NICO : assouplissement des filtres", ""]
    if meta["synthetic"]:
        lines += ["**DONNÉES FICTIVES : test technique, aucune valeur de marché.**", ""]
    lines += [
             f"Univers : {meta['universe_size']} titres inclus (sur {meta['requested']} demandés). "
             "Technique + momentum, composition actuelle des indices, frais 0,1 %.", "",
             f"**Variante retenue par la règle (calibrage seul) : {chosen}**", ""]
    for name, start, end in PERIODS:
        lines += [f"## {name.capitalize()} ({start:%d/%m/%Y} au {end:%d/%m/%Y})", "",
                  "| Variante | Annualisé | Recul max | Exposition moy. | Achats | Ventes | Réussite |",
                  "|---|---|---|---|---|---|---|"]
        for r in rows:
            p = r["periodes"][name]
            mark = " ✅" if r["variante"] == chosen and r["variante"] != rows[0]["variante"] else ""
            lines.append(f"| {r['variante']}{mark} | {pct(p['annualized_return'], True)} | {pct(p['max_drawdown'])} | "
                         f"{pct(p['avg_exposure'])} | {p['executed_buys']} | {p['closed_trades']} | {pct(p['win_rate'])} |")
        b = rows[0]["periodes"][name]["benchmarks_total_return_eur"]
        lines += ["", "Références achetées et conservées, cumulé sur la période : "
                  + " · ".join(f"{k} {pct(v, True)}" for k, v in b.items()), ""]
    lines += ["## Où le bot bloque (référence, calibrage)", ""]
    for k, v in rows[0]["periodes"]["calibrage"]["raisons_de_rejet"].items():
        lines.append(f"- {k} : {v} titre-semaines")
    lines += ["", "Ces résultats ne prouvent aucun rendement futur."]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--demo", action="store_true")
    src.add_argument("--yahoo", action="store_true")
    parser.add_argument("--universe", choices=["base", "expanded", "indices"], default="indices")
    parser.add_argument("--allow-partial", action="store_true")
    parser.add_argument("--output", type=Path, default=Path("research_result.json"))
    parser.add_argument("--summary", type=Path, default=Path("research_summary.md"))
    args = parser.parse_args()
    universe = {"base": config.BASE_WATCHLIST, "expanded": config.LEGACY_WATCHLIST, "indices": config.WATCHLIST}[args.universe]
    requested = len(universe)
    first, last = PERIODS[0][1], PERIODS[-1][2]
    if args.demo:
        hist = backtest.synthetic_data(universe, first, last)
    else:
        hist, universe, _ = backtest.download_history(universe, first, last, args.allow_partial)
    rows = run_variants(hist, universe, synthetic=args.demo)
    chosen = choose(rows)
    meta = {"universe_size": len(universe), "requested": requested, "synthetic": args.demo}
    result = {"meta": meta, "retenue_par_la_regle": chosen, "variantes": rows,
              "protocole": "Voir l'en-tête de research.py : fixé avant les résultats."}
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
    args.summary.write_text(markdown(rows, chosen, meta))
    print(args.summary.read_text())


if __name__ == "__main__":
    main()
