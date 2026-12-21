import unittest
from datetime import date
import numpy as np
import pandas as pd
import portfolio as pf, indicators, config, weekend_run as wr
from test_portfolio import pick, order

class TargetTests(unittest.TestCase):
    def test_strict_filter_and_gap_revalidation(self):
        self.assertFalse(pf.target_pass(100,120))
        self.assertTrue(pf.target_pass(100,125))
        row=pick("A");row["f"]["target"]["target_local"]=120
        self.assertEqual(pf.plan_orders(pf.new_state(),[row],{"A":100}),[])
        row["f"]["target"]["target_local"]=125
        planned=pf.plan_orders(pf.new_state(),[row],{"A":100})
        self.assertTrue(planned)
        self.assertEqual(pf.execute(pf.new_state(),planned,{"A":105}),[])
        self.assertEqual(pf.execute(pf.new_state(),[order("A",1)],{"A":100}),[])
    def test_confirmed_nearest_resistance(self):
        h=np.full(60,102.);l=np.full(60,95.);c=np.full(60,100.)
        h[20]=150;h[35]=125
        target=indicators.chart_target(pd.DataFrame({"High":h,"Low":l,"Close":c}))
        self.assertAlmostEqual(target["target_local"],125)
        self.assertAlmostEqual(target["upside"],.25)
        h[45]=110
        t=indicators.chart_target(pd.DataFrame({"High":h,"Low":l,"Close":c}))
        self.assertAlmostEqual(t["target_local"],110)
        self.assertFalse(pf.target_pass(100,t["target_local"]))
    def test_measured_move_requires_consolidation(self):
        h=np.full(60,95.);l=np.full(60,75.);c=np.full(60,85.)
        h[40:59]=100;l[40:59]=70
        h[-1]=102;l[-1]=99;c[-1]=101
        t=indicators.chart_target(pd.DataFrame({"High":h,"Low":l,"Close":c}))
        self.assertAlmostEqual(t["target_local"],130)
        self.assertIn("Cassure",t["method"])
    def test_alternative_base_requires_contacts_and_nearest_projection(self):
        h=np.full(60,130.);l=np.full(60,95.);c=np.full(60,110.)
        # 13 semaines de consolidation bien formée ; 20 semaines incluent
        # une résistance plus haute, qui plafonne la projection.
        h[46:59]=100;l[46:59]=70;c[46:59]=85
        h[-1]=102;l[-1]=99;c[-1]=101
        frame=pd.DataFrame({"High":h,"Low":l,"Close":c})
        baseline=indicators.chart_target(frame)
        alt=indicators.chart_target(frame,(13,20,26))
        self.assertIn("13 semaines",alt["method"])
        self.assertLessEqual(alt["target_local"],130)
        self.assertEqual(baseline["method"],"Retour vers la prochaine résistance historique")

    def test_half_cost_and_runner_stop(self):
        st=pf.new_state();pf.execute(st,[order("A",8)],{"A":100},"2026-01-05")
        cost=st["positions"]["A"]["cost"];cash=st["cash"]
        # La hausse de 20 % net intègre les frais simulés.
        threshold=pf.planned_take_profit(st["positions"]["A"],1)
        self.assertGreater(threshold,120)
        trades=pf.session_exits(st,{"A":{"open":110,"high":125,"low":108,"fx":1}},"2026-01-06")
        self.assertEqual(len(trades),1);self.assertEqual(trades[0]["qty"],4);self.assertTrue(trades[0]["partial"])
        p=st["positions"]["A"];self.assertEqual(p["qty"],4)
        self.assertAlmostEqual(p["cost"],cost/2)
        self.assertAlmostEqual(trades[0]["pnl"],cost/2*.20)
        self.assertGreater(p["stop"],100)
        self.assertAlmostEqual(st["cash"],cash+4*threshold*(1-pf.FEE))
        self.assertEqual(pf.stats(st)["trades_clos"],0)
        self.assertEqual(pf.stats(st)["partial_exits"],1)
        self.assertFalse(pf.session_exits(st,{"A":{"open":130,"high":140,"low":125,"fx":1}},"2026-01-07"))
        pf.trail_stops(st,{"A":3},{"A":130});self.assertEqual(p["stop"],124)
        # Après prise de bénéfices, une note faible ne solde pas le runner.
        self.assertEqual(pf.plan_orders(st,[],{"A":130},ranked=[{**pick("A"),"score":1}]),[])
        pf.session_exits(st,{"A":{"open":122,"high":125,"low":120,"fx":1}},"2026-01-08")
        self.assertFalse(st["positions"]);self.assertEqual(pf.stats(st)["trades_clos"],1)
    def test_optional_trailing_only_after_partial(self):
        st=pf.new_state();pf.execute(st,[order("A",8)],{"A":100},"2026-01-05")
        original=st["positions"]["A"]["stop"]
        pf.trail_stops(st,{"A":2},{"A":115},after_partial_only=True)
        self.assertEqual(st["positions"]["A"]["stop"],original)
        pf.session_exits(st,{"A":{"open":110,"high":125,"low":108,"fx":1}},"2026-01-06")
        pf.trail_stops(st,{"A":3},{"A":130},after_partial_only=True)
        self.assertEqual(st["positions"]["A"]["stop"],124)

    def test_same_bar_stop_priority_and_open_gap(self):
        st=pf.new_state();pf.execute(st,[order("A",8)],{"A":100},"2026-01-05")
        t=pf.session_exits(st,{"A":{"open":105,"high":130,"low":95,"fx":1}},"2026-01-06")
        self.assertEqual(len(t),1);self.assertFalse(t[0]["partial"]);self.assertEqual(t[0]["price"],96)
        st=pf.new_state();pf.execute(st,[order("A",8)],{"A":100},"2026-01-05")
        t=pf.session_exits(st,{"A":{"open":130,"high":135,"low":99,"fx":1}},"2026-01-06")
        self.assertEqual(len(t),2);self.assertTrue(t[0]["partial"]);self.assertEqual(t[0]["price"],130);self.assertFalse(st["positions"])
    def test_currency_technical_objective_first(self):
        st=pf.new_state();o=order("A",8);o["target_local"]=130;o["target_eur"]=130
        pf.execute(st,[o],{"A":100},"2026-01-05")
        # FX défavorable : l'objectif local équivaut désormais à 117 euros.
        t=pf.session_exits(st,{"A":{"open":110,"high":118,"low":105,"fx":.9}},"2026-01-06")
        self.assertEqual(len(t),1);self.assertAlmostEqual(t[0]["price"],117)
    def test_quarter_bonus_only_realized_profits(self):
        st=pf.new_state();st["cash"]=23000
        st["equity"]=[{"date":"2026-01-02","value":20000},{"date":"2026-04-03","value":23000}]
        self.assertEqual(pf.position_limit(st,{},"2026-04-03")["limit"],config.MAX_POSITIONS)
        st["trades"]=[{"side":"SELL","date":"2026-03-20","pnl":2100}]
        self.assertEqual(pf.position_limit(st,{},"2026-04-03")["limit"],config.MAX_POSITIONS+min(2,config.MAX_BONUS_POSITIONS))
        self.assertEqual(pf.position_limit(st,{},"2026-02-01")["limit"],config.MAX_POSITIONS)
        st["cash"]=20500
        self.assertEqual(pf.position_limit(st,{},"2026-04-03")["limit"],config.MAX_POSITIONS)
    def test_duplicate_share_class(self):
        st=pf.new_state();pf.execute(st,[order("IWDA.AS",8)],{"IWDA.AS":100})
        self.assertFalse(pf.execute(st,[order("EUNL.DE")],{"IWDA.AS":100,"EUNL.DE":100}))

if __name__=="__main__":unittest.main()
