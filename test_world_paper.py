import copy
from datetime import date
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import pandas as pd
import world_paper as w
import config, portfolio as pf

MON=date(2026,12,28); TUE=date(2026,12,29); FRI=date(2026,12,25)
def quote(p,low=None,high=None,close=None):
    return {"open":p,"low":p if low is None else low,"high":p if high is None else high,
            "close":p if close is None else close,"fx":1.}
def row(t="AAPL", price=100., regime="favorable",monthly=True,target=125., atr=8.):
    return {"ticker":t,"score":95.,"regime":regime,"monthly_ok":monthly,"trend_ok":True,
            "etf":False,"in_universe":True,"primary_index":"CAC 40" if t.endswith(".PA") else "Nasdaq-100","fx":1.,"f":{"price":price,"price_eur":price,"atr_eur":atr,
               "sma40":80.,"rsi":65.,"target":{"target_local":target,"method":"résistance"}}}
def empty_plan(st,cutoff=FRI):
    st["plan"]={"cutoff":str(cutoff),"orders":[],"pending":[]}
    return st
def scan(ready=True,markets=None):
    if markets is None:markets={i:ready for i in w.universe.INDEXES}
    return {"entry_data_ok":any(markets.values()),"market_ready":markets}
def plan(st,rows,ready=True,cutoff=FRI,markets=None):
    st["plan"]=w.make_plan(st,rows,scan(ready,markets),cutoff)
    return st["plan"]["pending"]

class WorldPaperTests(unittest.TestCase):
    def test_initial_and_twin(self):
        st=empty_plan(w.new_state())
        w.apply_session(st,MON,{},quote(100.,close=110.),{"eu","us"})
        self.assertEqual(st["reserve_qty"],199)
        self.assertAlmostEqual(st["cash"],80.1)
        self.assertEqual(w.report(st)["equity"],w.report(st)["benchmark"])
        self.assertAlmostEqual(w.value(st),21970.1)
        self.assertEqual(len(st["reserve_trades"]),1)
        old=copy.deepcopy(st)
        w.apply_session(st,MON,{},quote(100.),{"eu","us"})
        self.assertEqual(st,old)
    def test_journal_pru_including_fees_and_partial_sales(self):
        st=w.new_state()
        def trade(day,side,qty,price,fee):
            return dict(date=day,ticker=w.ETF,side=side,qty=qty,price=price,fee=fee,why="Test")
        st["reserve_trades"]=[
            trade("2026-12-28","BUY",10,100.,1.),
            trade("2026-12-29","BUY",10,120.,1.2),
            trade("2026-12-30","SELL",5,130.,.65),
            trade("2026-12-31","BUY",5,90.,.45)]
        st["reserve_qty"]=20
        old=copy.deepcopy(st)
        with patch.object(w,"simulated_open",return_value="2026-12-28T08:00:00+00:00"):
            journal,pru=w.journal_details(st)
        self.assertAlmostEqual(journal[-1]["pru_eur"],100.1)
        self.assertAlmostEqual(journal[-2]["pru_eur"],110.11)
        self.assertAlmostEqual(journal[-3]["pru_eur"],110.11)
        self.assertAlmostEqual(journal[-3]["net_total"],649.35)
        self.assertAlmostEqual(pru,(15*110.11+450.45)/20)
        self.assertEqual(st,old)
    def test_execution_reference_is_opening_not_intraday(self):
        buy=dict(ticker=w.ETF,date="2026-12-28",side="BUY",why="Test")
        sale=dict(ticker="AAPL",date="2026-12-29",side="SELL",why="stop-loss en séance")
        self.assertEqual(w.execution_kind(buy),"opening")
        self.assertEqual(w.execution_kind(sale),"intraday")
        self.assertIsNone(w.simulated_open(sale))
        try:import exchange_calendars
        except ImportError:self.skipTest("Calendrier de bourse absent localement")
        self.assertEqual(pd.Timestamp(w.simulated_open(buy)),pd.Timestamp("2026-12-28T08:00:00Z"))
        self.assertEqual(pd.Timestamp(w.simulated_open(dict(buy,ticker="AAPL"))),pd.Timestamp("2026-12-28T14:30:00Z"))
        self.assertEqual(pd.Timestamp(w.simulated_open(dict(buy,ticker="AAPL",date="2027-03-15"))),pd.Timestamp("2027-03-15T13:30:00Z"))
    def test_fund_action_with_etf_and_real_cash(self):
        st=empty_plan(w.new_state())
        w.apply_session(st,MON,{},quote(100.),{"eu","us"})
        next_monday=date(2027,1,4)
        cash_before=st["cash"]
        orders=plan(st,[row()],cutoff=date(2027,1,1))
        self.assertEqual(len(orders),1)
        self.assertEqual(st["cash"],cash_before)
        self.assertEqual(st["reserve_qty"],199)
        self.assertNotIn("_virtual_cash",st)
        w.apply_session(st,next_monday,{"AAPL":quote(100.)},quote(100.),{"eu","us"})
        self.assertEqual(len(st["positions"]),1)
        self.assertLess(st["reserve_qty"],199)
        self.assertGreaterEqual(st["cash"],0)
        self.assertLessEqual(st["positions"]["AAPL"]["cost"],w.line_budget(19980.1,"favorable"))
        self.assertEqual(st["positions"]["AAPL"]["stop"],90.)
        self.assertEqual(st["benchmark"]["qty"],199)
        self.assertEqual(config.MAX_LINE_EUR,1000.)
        self.assertEqual(pf.equity,w.pf_balance)
    def test_first_purchase_and_cadence(self):
        st=w.new_state()
        orders=plan(st,[row(),row("NVDA")])
        self.assertEqual(len(orders),1)
        w.apply_session(st,MON,{"AAPL":quote(100.)},quote(100.),{"eu","us"})
        self.assertGreater(st["reserve_qty"],0)
        self.assertEqual(len(st["positions"]),1)
        self.assertGreaterEqual(st["cash"],0.)
    def test_filters_and_size(self):
        st=w.new_state()
        self.assertFalse(plan(st,[row(monthly=False)]))
        self.assertFalse(plan(st,[row(target=110.)]))
        self.assertFalse(plan(st,[row()],False))
        self.assertEqual(plan(st,[row(regime="mixte")])[0]["qty"],24)
        self.assertEqual(w.line_budget(40000,"favorable"),7500.)
        self.assertFalse(w.trend({"price":100,"sma20":95,"sma40":90,"rsi":60,"macd_hist":1}))
    def test_scan_audit_remains_available_when_entries_blocked(self):
        st=w.new_state()
        rows=[row(),row("NVDA",monthly=False),row("MSFT",target=110.),row("GOOG",regime="défavorable"),
              {**row("META"),"score":77.}, {**row("AMZN"),"trend_ok":False}]
        self.assertFalse(plan(st,rows,False))
        scan=st["plan"]["scan"]
        self.assertEqual(scan["admissible"],0)
        self.assertEqual(scan["filter_audit"]["admissible"],1)
        self.assertEqual(scan["filter_audit"]["mensuel"],1)
        self.assertEqual(scan["filter_audit"]["potentiel_insuffisant"],1)
        self.assertEqual(scan["filter_audit"]["indice"],1)
        self.assertEqual(scan["filter_audit"]["score_insuffisant"],1)
        self.assertEqual(scan["filter_audit"]["tendance"],1)
        self.assertEqual(sum(scan["filter_audit"].values()),len(rows))
        self.assertEqual(config.MIN_TECH_UPSIDE,.20)
    def test_regional_coverage_allows_only_ready_primary_index(self):
        markets={"S&P 500":True,"Nasdaq-100":True,"CAC 40":False}
        st=w.new_state()
        rows=[{**row("AI.PA"),"score":100.},row("AAPL"),{**row("XOM"),"primary_index":"S&P 500"}]
        orders=plan(st,rows,markets=markets)
        self.assertEqual(len(orders),1)
        self.assertEqual(orders[0]["ticker"],"AAPL")
        self.assertEqual(st["plan"]["scan"]["data_blocked_candidates"],1)
        self.assertEqual(st["plan"]["scan"]["admissible"],2)
        markets["Nasdaq-100"]=False
        orders=plan(st,rows,markets=markets)
        self.assertEqual([o["ticker"] for o in orders],["XOM"])
        self.assertEqual(st["plan"]["scan"]["data_blocked_candidates"],2)
        self.assertFalse(plan(st,[row("UNKNOWN")|{"primary_index":None}],markets=markets))
    def test_regional_block_keeps_sell_orders(self):
        st=w.new_state();plan(st,[row("AI.PA")])
        w.apply_session(st,MON,{"AI.PA":quote(100.)},quote(100.),{"eu","us"})
        orders=plan(st,[row("AI.PA",price=85.,target=120.),row("AAPL")],
                    markets=dict.fromkeys(w.universe.INDEXES,False),cutoff=date(2027,1,1))
        self.assertEqual([(o["side"],o["ticker"]) for o in orders],[("SELL","AI.PA")])
    def test_rank_market_coverage_and_reference_guards(self):
        members={"AAPL":{"kind":"stock","indices":["S&P 500","Nasdaq-100"]},
                 "XOM":{"kind":"stock","indices":["S&P 500"]},
                 "NVDA":{"kind":"stock","indices":["Nasdaq-100"]},
                 "AI.PA":{"kind":"stock","indices":["CAC 40"]}}
        feature={"price":100.,"sma20":95.,"sma40":90.,"rsi":65.,"macd_hist":1.,
                 "high20":99.,"volume_ratio":1.4,"atr":5.}
        hist={t:feature for t in (set(members)-{"AI.PA"})|{config.BENCHMARK_US,config.BENCHMARK_NDX}}
        with patch.object(w.data,"valid_history",side_effect=lambda f:f is not None),             patch.object(w.indicators,"technical_features",side_effect=lambda f,cutoff:f),             patch.object(w.wr,"market_regime",side_effect=lambda f:"favorable" if f else "inconnu"),             patch.object(w.scoring,"momentum_score",side_effect=lambda f,b:95. if b else None),             patch.object(w,"monthly_ok",return_value=True),patch.object(w.universe,"fresh",return_value=True) as fresh:
            rows,summary=w.rank(hist,members,{},FRI,{"EUR":1.,"USD":.9})
            self.assertEqual(summary["market_ready"],{"S&P 500":True,"Nasdaq-100":True,"CAC 40":False})
            self.assertTrue(summary["entry_data_ok"])
            self.assertEqual(summary["coverage"]["CAC 40"],0.)
            self.assertEqual(next(r for r in rows if r["ticker"]=="AAPL")["primary_index"],"Nasdaq-100")
            hist.pop(config.BENCHMARK_NDX)
            _,summary=w.rank(hist,members,{},FRI,{"EUR":1.,"USD":.9})
            self.assertTrue(summary["market_ready"]["S&P 500"])
            self.assertFalse(summary["market_ready"]["Nasdaq-100"])
            fresh.return_value=False
            _,summary=w.rank(hist,members,{},FRI,{"EUR":1.,"USD":.9})
            self.assertFalse(summary["entry_data_ok"])
            self.assertFalse(any(summary["market_ready"].values()))
    def test_guard_does_not_liquidate_etf(self):
        st=empty_plan(w.new_state())
        w.apply_session(st,MON,{},quote(100.,close=85.),{"eu","us"})
        st["peak"]=20000.
        self.assertTrue(w.report(st)["guard_active"])
        self.assertFalse(plan(st,[row()],cutoff=date(2027,1,1)))
        self.assertEqual(st["reserve_qty"],199)
    def test_partial_and_trailing(self):
        st=w.new_state();plan(st,[row()])
        w.apply_session(st,MON,{"AAPL":quote(100.)},quote(100.),{"eu","us"})
        pos=st["positions"]["AAPL"];qty=pos["qty"]
        w.apply_session(st,TUE,{"AAPL":quote(100.,99.,112.,111.)},quote(100.),{"eu","us"})
        self.assertEqual(pos["qty"],qty-qty//2)
        self.assertTrue(pos["half_taken"])
        self.assertIn("+10 %",st["trades"][-1]["why"])
        old_stop=pos["stop"]
        w.make_plan(st,[row(price=120.,atr=2.,target=160.)],scan(),date(2027,1,1))
        self.assertGreater(pos["stop"],old_stop)
    def test_missing_data_does_not_mutate(self):
        st=w.new_state();plan(st,[row()]);before=copy.deepcopy(st)
        with self.assertRaises(ValueError):w.apply_session(st,MON,{},quote(100.),{"eu","us"})
        self.assertEqual(st,before)
        with self.assertRaises(ValueError):w.apply_session(st,MON,{"AAPL":quote(100.)},None,{"eu","us"})
        self.assertEqual(st,before)
    def test_future_month_not_used(self):
        d=pd.date_range("2025-01-31",periods=12,freq="ME")
        f=pd.DataFrame({"Close":range(100,112)},index=d)
        self.assertTrue(w.monthly_ok(f,date(2025,12,20)))
        f.loc[d[-1],"Close"]=20
        self.assertTrue(w.monthly_ok(f,date(2025,12,20)))
        self.assertFalse(w.monthly_ok(f,date(2025,12,31)))
    def test_state_roundtrip_and_report(self):
        st=empty_plan(w.new_state())
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"world.json";w.save_json(path,st)
            self.assertEqual(w.read_state(path),st)
        self.assertIsNone(w.report(st)["as_of"])
        self.assertEqual(w.report(st)["equity"],20000.)
    def test_weekend_freezes_dates(self):
        st=w.new_state()
        with patch.object(w,"market_scan",return_value=([],{"entry_data_ok":False})):
            w.weekly(st,date(2026,12,26))
            self.assertEqual(st["start"],"2026-12-28")
            self.assertEqual(st["end"],"2027-03-28")
            self.assertEqual(st["plan"]["cutoff"],"2026-12-25")
            w.weekly(st,date(2026,12,27))
        with patch.object(w,"expected_sessions",return_value={"eu","us"}):
            with self.assertRaises(ValueError):w.weekly(st,date(2027,1,2))
    def test_gap_stop_loss_over_ten_percent_possible(self):
        st=w.new_state();plan(st,[row()])
        w.apply_session(st,MON,{"AAPL":quote(100.)},quote(100.),{"eu","us"})
        w.apply_session(st,TUE,{"AAPL":quote(80.)},quote(100.),{"eu","us"})
        self.assertNotIn("AAPL",st["positions"])
        self.assertEqual(st["trades"][-1]["price"],80.)

if __name__=="__main__":unittest.main()

