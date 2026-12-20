"""Test hors-ligne : 3 semaines simulees sur donnees fictives."""
import config
import portfolio as pf
import weekend_run as wr

st = pf.new_state()
for week in range(3):
    res = [r for i, t in enumerate(config.WATCHLIST) if (r := wr.analyse(t, True, i + week)) and r["score"] is not None]
    ranked = sorted(res, key=lambda r: r["score"], reverse=True)
    picks = wr.build_portfolio(ranked)
    prices = {r["ticker"]: r["f"]["price"] * (1 + 0.01 * week) for r in res}
    orders = pf.plan_orders(st, picks, prices)
    pf.execute(st, orders, prices, f"sem{week + 1}")
    pf.trail_stops(st, {r["ticker"]: r["f"]["atr"] for r in res}, prices)
    eq = pf.mark(st, prices, f"sem{week + 1}")
    print(f"sem{week + 1}: {len(orders)} ordres, {len(st['positions'])} positions, "
          f"cash {st['cash']:.0f}, valeur {eq:.0f}")
    assert len(st["positions"]) <= config.MAX_POSITIONS
    assert st["cash"] >= 0
print(pf.stats(st))
