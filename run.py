"""Point d'entree des automatisations.

  python run.py weekend [--demo]      analyse + ordres prevus pour lundi (le portefeuille ne bouge pas)
  python run.py monday-eu [--demo]    lundi matin : execute a l'ouverture les ordres sur les titres europeens
  python run.py monday-us [--demo]    lundi apres-midi : idem pour les titres americains, puis valorise le portefeuille

Les decisions viennent toujours des donnees jusqu'a vendredi ; seul le prix d'execution
(ouverture de lundi, sur chaque place) change. En mode --demo, l'etat va dans portfolio_demo.json.
"""
import pathlib
import sys

import config
import export_data
import portfolio as pf
import weekend_run as wr

EU_SUFFIXES = (".AS", ".PA", ".DE", ".BR", ".MI", ".MC", ".L", ".SW", ".LS", ".HE", ".CO", ".ST", ".OL")


def market(ticker: str) -> str:
    return "eu" if ticker.upper().endswith(EU_SUFFIXES) else "us"


def monday(demo: bool, which: str):
    res = [r for i, t in enumerate(config.WATCHLIST)
           if (r := wr.analyse(t, demo, i, execution=True)) and r["score"] is not None]
    ranked = sorted(res, key=lambda r: r["score"], reverse=True)
    picks = wr.build_portfolio(ranked)
    prices = {r["ticker"]: r["f"]["price"] for r in res}          # decisions : cloture de vendredi
    atrs = {r["ticker"]: r["f"]["atr"] for r in res}
    opens = {r["ticker"]: r["next_open"] for r in res if r["next_open"]}      # execution : ouverture de lundi
    closes = {r["ticker"]: r["next_close"] for r in res if r["next_close"]}   # valorisation : dernier cours
    path = "portfolio_demo.json" if demo else pf.STATE
    state = pf.load(path)
    orders = [o for o in pf.plan_orders(state, picks, prices) if market(o["ticker"]) == which]
    skipped = [o["ticker"] for o in orders if o["ticker"] not in opens]
    orders = [o for o in orders if o["ticker"] in opens]  # pas d'ouverture connue (ferie...) : on reporte
    pf.execute(state, orders, opens)
    mark_prices = {**prices, **closes}
    pf.trail_stops(state, atrs, mark_prices)
    eq = pf.equity(state, mark_prices)
    if which == "us":  # un seul point par lundi sur la courbe : apres la derniere place
        eq = pf.mark(state, mark_prices)
    pf.save(state, path)
    print(f"Lundi ({which}) : {len(orders)} ordres executes a l'ouverture, valeur {eq:.0f} EUR"
          + (f", reportes faute de cours : {skipped}" if skipped else ""))


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "weekend"
    demo = "--demo" in sys.argv
    if mode in ("monday-eu", "monday-us"):
        monday(demo, mode[-2:])
    elif mode == "weekend":
        path = pathlib.Path("portfolio_demo.json" if demo else pf.STATE)
        if not path.exists():
            pf.save(pf.new_state(), path)  # premier lancement : portefeuille vide de 20 000 EUR
    else:
        sys.exit("Mode inconnu : weekend, monday-eu ou monday-us")
    export_data.main(demo)
