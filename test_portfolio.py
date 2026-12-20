"""Tests déterministes sans Yahoo ni connexion à un courtier."""
import os
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
import pandas as pd
import config, data, indicators, scoring, portfolio as pf, weekend_run as wr, run

class ScannerTests(unittest.TestCase):
    def test_daily_to_weekly(self):
        frame=pd.DataFrame({"Open":[10,11,12,99],"High":[12,15,14,100],"Low":[9,10,8,90],
                            "Close":[11,12,13,99],"Volume":[3,4,5,50]},
                           index=pd.to_datetime(["2026-12-14","2026-12-17","2026-12-18","2026-12-21"]))
        week=indicators.weekly_bars(frame,date(2026,12,18))
        self.assertEqual(len(week),1)
        self.assertEqual(week.iloc[0].to_dict(),{"Open":10,"High":15,"Low":8,"Close":13,"Volume":12})

    def test_same_weekend_and_monday_cutoff(self):
        for d in (date(2026,12,19),date(2026,12,20),date(2026,12,21)):
            self.assertEqual(indicators.last_closed_friday(d),date(2026,12,18))

    def test_stale_data(self):
        self.assertIsNone(indicators.technical_features(data.synthetic_history(1),date(2026,12,25)))

    def test_rsi_edge_cases(self):
        self.assertEqual(indicators.rsi(pd.Series(range(100))).iloc[-1],100)
        self.assertEqual(indicators.rsi(pd.Series([5]*100)).iloc[-1],50)

    def test_score_weights_and_missing(self):
        self.assertAlmostEqual(scoring.global_score(100,50,80,40),70.5)
        self.assertIsNone(scoring.global_score(100,50,None,40))
        self.assertAlmostEqual(scoring.global_score(100,None,None,50,etf=True),85)
        self.assertIsNone(scoring.fundamental_score({"trailingPE":10}))
        self.assertEqual(scoring.fundamental_score({"trailingPE":-10,"returnOnEquity":0,"profitMargins":0}),0)

    def test_consensus_constraints(self):
        self.assertIsNone(scoring.consensus_score({"target":150,"rating":0},100))
        self.assertIsNone(scoring.consensus_score({"target":150},100))
        self.assertAlmostEqual(scoring.consensus_score({"target":125,"rating":1},100),100)
        self.assertEqual(data.fx_rate("USD",date(2026,12,18),demo=True),.92)
        self.assertIsNone(data.fx_rate("GBP",date(2026,12,18),demo=True))

    def test_demo_ranked_and_eur(self):
        rows=wr.scan(True)
        self.assertEqual(len(rows),len(config.WATCHLIST))
        us=next(r for r in rows if r["ticker"]=="AAPL")
        self.assertAlmostEqual(us["f"]["price_eur"],us["f"]["price"]*.92)
        self.assertTrue(all(r["cutoff"]=="2026-12-18" for r in rows))

def pick(ticker,price=100,atr=2):
    return {"ticker":ticker,"score":90,"alloc":1000,"trend_ok":True,
            "f":{"price":price,"price_eur":price,"atr_eur":atr,"sma40":90,"target":{"target_local":price*1.5,"upside":.5,"method":"test"}}}

def order(ticker,qty=25):
    return {"ticker":ticker,"side":"BUY","qty":qty,"stop":96,"risk_distance":4,"why":"test","target_local":180,"target_eur":180,"reference_fx":1}

class PortfolioTests(unittest.TestCase):
    def test_initial_risk_and_limits(self):
        state=pf.new_state(); picks=[pick(str(i),100,4) for i in range(10)]
        prices={p["ticker"]:100 for p in picks}
        orders=pf.plan_orders(state,picks,prices)
        self.assertLessEqual(len(orders),config.MAX_POSITIONS)
        self.assertLessEqual(sum(o["qty"]*o["risk_distance"] for o in orders),400)
        self.assertTrue(all(o["qty"]*o["risk_distance"]<=100 for o in orders))
        pf.execute(state,orders,prices)
        self.assertGreaterEqual(state["cash"],config.CAPITAL*.05)
        self.assertLessEqual(pf.risk_used(state,prices),400+1e-8)

    def test_gap_resizes_and_duplicate_does_not_buy(self):
        state=pf.new_state()
        trade=pf.execute(state,[order("A",qty=25)],{"A":130})[0]
        self.assertLessEqual(trade["qty"]*130*(1+pf.FEE),config.MAX_LINE_EUR)
        self.assertEqual(state["positions"]["A"]["stop"],126)
        self.assertEqual(pf.execute(state,[order("A")],{"A":130}),[])

    def test_missing_held_quote_blocks_buys_and_never_forces_sale(self):
        state=pf.new_state();pf.execute(state,[order("A")],{"A":100})
        self.assertEqual(pf.plan_orders(state,[pick("B")],{"B":100}),[])
        self.assertEqual(pf.execute(state,[order("B")],{"B":100}),[])

    def test_cross_market_future_sale_does_not_fund_earlier_buy(self):
        state=pf.new_state()
        pf.execute(state,[order("AAPL",9)],{"AAPL":100},"2026-12-18")
        state["cash"]=30
        state["peak"]=100
        # Sans vente US, cash insuffisant pour l'achat européen.
        qs={"AIR.PA":{"open":100,"fx":1},"AAPL":{"open":90,"fx":1}}
        pf.session_openings(state,[order("AIR.PA",4)],qs,"2026-12-21")
        self.assertNotIn("AIR.PA",state["positions"])
        self.assertNotIn("AAPL",state["positions"])
        self.assertGreater(state["cash"],30)

    def test_missing_held_session_blocks_opening_purchase(self):
        state=pf.new_state()
        pf.execute(state,[order("AAPL",2)],{"AAPL":100},"2026-12-18")
        self.assertEqual(pf.session_openings(state,[order("AIR.PA",5)],{"AIR.PA":{"open":100}},"2026-12-21"),[])
        self.assertIn("AAPL",state["positions"])

    def test_preselected_quantity_does_not_double_count_fees(self):
        row={**pick("AIR.PA",100,2),"regime":"favorable"}
        picks=wr.build_portfolio([row])
        planned=pf.plan_orders(pf.new_state(),picks,{"AIR.PA":100})
        self.assertEqual(planned[0]["qty"],picks[0]["qty"])
        self.assertLessEqual(planned[0]["qty"]*100*(1+config.FEE),config.MAX_LINE_EUR)

    def test_fee_pnl_and_drawdown(self):
        state=pf.new_state();pf.execute(state,[order("A",2)],{"A":100})
        trade=pf.execute(state,[{"side":"SELL","ticker":"A","qty":1,"why":"test"}],{"A":110})[0]
        self.assertAlmostEqual(trade["pnl"],19.58)
        pf.mark(state,{},"2026-12-21");pf.mark(state,{},"2026-12-21")
        self.assertEqual(len(state["equity"]),1)
        state["equity"]=[{"date":"2026-12-21","value":18000}]
        self.assertAlmostEqual(pf.stats(state)["max_drawdown"],-.1)

    def test_drawdown_blocks_entry(self):
        state=pf.new_state();state["peak"]=25000
        self.assertEqual(pf.execute(state,[order("A")],{"A":100}),[])

    def test_legacy_state_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"portfolio.json";p.write_text(json.dumps({"cash":100,"positions":{"A":{"qty":1}},"trades":[]}))
            with self.assertRaises(ValueError): pf.load(p)

class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.old=os.getcwd();os.chdir(self.temp.name)
    def tearDown(self):
        os.chdir(self.old);self.temp.cleanup()

    def test_demo_roundtrip_and_safe_export(self):
        p=run.weekly(True)
        self.assertEqual(p,run.weekly(True))
        st=run.daily(True)
        self.assertEqual(st,run.daily(True))
        self.assertTrue(Path("site/data/latest_demo.json").exists())
        self.assertFalse(Path("site/data/latest.json").exists())

    def test_frozen_plan_gap_and_same_day_stop(self):
        p=run.weekly(True)
        state=pf.new_state()
        pf.execute(state,[order("AAPL",10)],{"AAPL":100},"2026-12-18")
        pf.save(state,"portfolio_demo.json")
        p["pending"]=[order("MSFT",10)]
        Path("plan_demo.json").write_text(json.dumps(p))
        st=run.daily(True,quotes={"AAPL":{"open":90,"low":85,"close":92},"MSFT":{"open":105,"low":99,"close":102}})
        self.assertFalse(st["positions"])
        sells=[t for t in st["trades"] if t["side"]=="SELL"]
        self.assertEqual([(t["ticker"],t["price"]) for t in sells],[("AAPL",90),("MSFT",101)])
        self.assertEqual(st,run.daily(True,quotes={}))

    def test_stale_plan_refuses_execution(self):
        run.weekly(True)
        with self.assertRaises(ValueError):run.daily(True,date(2026,12,28))

if __name__=="__main__":unittest.main()
