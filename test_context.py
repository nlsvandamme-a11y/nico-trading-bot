import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
import config, portfolio as pf, weekend_run as wr
from test_portfolio import pick, order

class ContextTests(unittest.TestCase):
    def test_market_regime(self):
        self.assertEqual(wr.market_regime({"price":110,"sma20":100,"sma40":90}),"favorable")
        self.assertEqual(wr.market_regime({"price":95,"sma20":100,"sma40":90}),"mixte")
        self.assertEqual(wr.market_regime({"price":85,"sma20":100,"sma40":90}),"défavorable")
        self.assertEqual(wr.market_regime(None),"indisponible")
    def test_macro_fails_closed_to_one(self):
        cutoff=date(2026,12,19)
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"macro.json"
            self.assertEqual(wr.macro_context(cutoff,p)["status"],"non renseigné")
            r={"date":"2026-12-19","status":"favorable","source":"https://example.com","summary":"Test"}
            p.write_text(json.dumps(r))
            self.assertEqual(wr.macro_context(cutoff,p)["status"],"favorable")
            self.assertEqual(wr.macro_context(date(2026,12,18),p)["status"],"non renseigné")
            self.assertEqual(wr.macro_context(date(2026,12,27),p)["status"],"non renseigné")
    def test_progressive_orders_and_risk(self):
        state=pf.new_state()
        rows=[{**pick(str(i),100,1),"regime":"favorable"} for i in range(5)]
        prices={p["ticker"]:100 for p in rows}
        self.assertEqual(len(pf.plan_orders(state,rows,prices,entry_limit=2)),config.FIRST_ENTRY_MAX)
        pf.execute(state,[order("0",2)],prices)
        self.assertEqual(len(pf.plan_orders(state,rows,prices,entry_limit=2)),2)
        self.assertEqual(len(pf.plan_orders(state,rows,prices,entry_limit=1)),1)
        self.assertEqual(len(pf.plan_orders(state,rows,prices,entry_limit=0)),0)
        rows[1]["regime"]="mixte"
        self.assertEqual(len(pf.plan_orders(state,rows,prices,entry_limit=2)),1)
    def test_no_buy_in_bear_market_or_adverse_macro(self):
        rows=[{"ticker":"A","regime":"favorable"},{"ticker":"B","regime":"défavorable"},{"ticker":"C","regime":"indisponible"}]
        self.assertEqual(wr.entry_policy(rows,{"status":"défavorable"}),([],0))
        self.assertEqual(wr.entry_policy(rows,{"status":"non renseigné"}),([rows[0]],1))
        self.assertEqual(wr.entry_policy(rows,{"status":"favorable"}),([rows[0]],2))
    def test_sale_allowed_without_entry(self):
        state=pf.new_state();pf.execute(state,[order("A",2)],{"A":100})
        orders=pf.plan_orders(state,[],{"A":90},entry_limit=0)
        self.assertEqual(orders[0]["side"],"SELL")

if __name__=="__main__":unittest.main()
