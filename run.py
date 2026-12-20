"""Point d'entree des automatisations.

  python run.py weekend [--demo]   analyse + ordres prevus pour lundi (le portefeuille ne bouge pas)
  python run.py monday  [--demo]   execute les ordres au dernier cours disponible, met a jour le portefeuille

En mode --demo, l'etat est sauvegarde dans portfolio_demo.json (jamais dans portfolio.json).
"""
import pathlib
import sys

import config
import export_data
import portfolio as pf
import weekend_run as wr


def monday(demo: bool):
    res = [r for i, t in enumerate(config.WATCHLIST)
           if (r := wr.analyse(t, demo, i, execution=True)) and r["score"] is not None]
    ranked = sorted(res, key=lambda r: r["score"], reverse=True)
    picks = wr.build_portfolio(ranked)
    prices = {r["ticker"]: r["f"]["price"] for r in res}          # decisions : cloture de vendredi
    atrs = {r["ticker"]: r["f"]["atr"] for r in res}
    opens = {r["ticker"]: r["next_open"] for r in res if r["next_open"]}      # execution : ouverture de lundi
    closes = {r["ticker"]: r["next_close"] for r in res if r["next_close"]}   # valorisation : cloture de lundi
    path = "portfolio_demo.json" if demo else pf.STATE
    state = pf.load(path)
    orders = pf.plan_orders(state, picks, prices)
    skipped = [o["ticker"] for o in orders if o["ticker"] not in opens]
    orders = [o for o in orders if o["ticker"] in opens]  # pas d'ouverture connue (ferie...) : on reporte
    pf.execute(state, orders, opens)
    mark_prices = {**prices, **closes}
    pf.trail_stops(state, atrs, mark_prices)
    eq = pf.mark(state, mark_prices)
    pf.save(state, path)
    print(f"Lundi : {len(orders)} ordres executes a l'ouverture, valeur {eq:.0f} EUR"
          + (f", reportes faute de cours : {skipped}" if skipped else ""))


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "weekend"
    demo = "--demo" in sys.argv
    if mode == "monday":
        monday(demo)
    elif mode != "weekend":
        sys.exit("Mode inconnu : utilise weekend ou monday")
    else:
        path = pathlib.Path("portfolio_demo.json" if demo else pf.STATE)
        if not path.exists():
            pf.save(pf.new_state(), path)  # premier lancement : portefeuille vide de 20 000 EUR
    export_data.main(demo)
