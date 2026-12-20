"""Contrôles du moteur historique, sans réseau ni portefeuille opérationnel."""
import tempfile
import unittest
from datetime import date
from pathlib import Path
import pandas as pd
import backtest as bt
import config

START=date(2023,1,1)
END=date(2023,6,30)

class BacktestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.universe=["AAPL","ASML.AS"]
        cls.hist=bt.synthetic_data(cls.universe,START,END)

    def test_future_candles_cannot_change_score(self):
        cutoff=date(2023,2,17)
        rows=bt.rank_at(self.hist,self.universe,cutoff,None)
        self.assertEqual(len(rows),2)
        altered={t:f.copy() for t,f in self.hist.items()}
        for f in altered.values():
            f.loc[f.index>pd.Timestamp(cutoff),["Open","High","Low","Close"]]*=10
        self.assertEqual(rows,bt.rank_at(altered,self.universe,cutoff,None))
        self.assertEqual(bt.rank_at(self.hist,self.universe,cutoff,None,base_lengths=(13,20,26),research_pullback=True),
                         bt.rank_at(altered,self.universe,cutoff,None,base_lengths=(13,20,26),research_pullback=True))

    def test_archives_strictly_point_in_time(self):
        c=date(2023,2,17)
        a={"AAPL":[(date(2023,2,12),60,70),(date(2023,2,18),100,100)],
           "ASML.AS":[(date(2022,12,1),90,90)]}
        self.assertEqual(bt.archived_at(a,"AAPL",c),(60,70))
        self.assertEqual(bt.archived_at(a,"ASML.AS",c),(None,None))
        rows=bt.rank_at(self.hist,self.universe,c,a)
        missing=next(r for r in rows if r["ticker"]=="ASML.AS")
        self.assertIsNone(missing["score"])

    def test_missing_quote_fails_and_fx_no_lookahead(self):
        d=date(2023,2,13)
        before=bt.quote_at(self.hist,"AAPL",d)
        f={t:x.copy() for t,x in self.hist.items()}
        f[bt.FX].loc[pd.Timestamp(d):,["Open","High","Low","Close"]]*=2
        after=bt.quote_at(f,"AAPL",d)
        self.assertEqual(before["open"],after["open"])
        self.assertNotEqual(before["close"],after["close"])
        f.pop("AAPL")
        with self.assertRaises(bt.DataError):bt.replay(f,self.universe,START,END)

    def test_aggregate_metrics_repeat_and_label_demo(self):
        first=bt.replay(self.hist,self.universe,START,END,synthetic=True)
        second=bt.replay(self.hist,self.universe,START,END,synthetic=True)
        self.assertEqual(first,second)
        self.assertIn("SYNTHETIQUE",first["data"])
        self.assertEqual(first["model"],"TECHNIQUE_MOMENTUM_SEULEMENT")
        self.assertAlmostEqual(first["net_return"],first["final_eur"]/config.CAPITAL-1)
        self.assertLessEqual(first["open_positions"],config.MAX_POSITIONS)
        self.assertGreaterEqual(first["end_cash_eur"],0)
        self.assertEqual(set(first["benchmarks_total_return_eur"]),{"S&P 500","Nasdaq-100","CAC 40"})

    def test_fx_uses_only_valid_reference_closes(self):
        f=self.hist[bt.FX].copy()
        f["High"]=0; f["Volume"]=-1
        self.assertEqual(list(bt.normalize_fx(f).columns),["Close"])
        f.iloc[0,f.columns.get_loc("Close")]=0
        with self.assertRaises(bt.DataError):bt.normalize_fx(f)

    def test_partial_diagnostic_rejects_bad_series_explicitly(self):
        universe=["AAPL","MSFT","AMZN","ASML.AS"]
        hist=bt.synthetic_data(universe,START,END)
        hist["AAPL"].iloc[1,hist["AAPL"].columns.get_loc("Low")]=1e6
        with self.assertRaises(bt.DataError):
            bt.download_history(universe,START,END,False,lambda t:hist[t])
        _, selected, rejected=bt.download_history(universe,START,END,True,lambda t:hist[t])
        self.assertEqual(selected,["MSFT","AMZN","ASML.AS"])
        self.assertIn("AAPL",rejected)
        hist["MSFT"]=hist["AAPL"]
        with self.assertRaises(bt.DataError):
            bt.download_history(universe,START,END,True,lambda t:hist[t])

    def test_size_comparison_isolated_and_risk_constant(self):
        old=(config.MAX_LINE_EUR,config.MAX_POSITIONS,config.MAX_WEIGHT)
        rows=bt.compare_sizes(self.hist,self.universe,START,END,synthetic=True)
        self.assertEqual([(r["line_budget_eur"],r["position_cap"],r["trailing_after_partial_only"]) for r in rows],
                         [(1000,20,False),(2000,10,False),(2500,8,False),(4000,5,False),(2000,10,True)])
        self.assertEqual((config.MAX_LINE_EUR,config.MAX_POSITIONS,config.MAX_WEIGHT),old)
        self.assertTrue(all(r["risk_per_line_eur"]==100 and r["risk_total_eur"]==400 for r in rows))
        self.assertTrue(all(r["full_calendar_years"]==0 for r in rows))
        self.assertEqual(rows[0],bt.replay(self.hist,self.universe,START,END,synthetic=True))
        self.assertEqual(sum(rows[0]["filter_audit_title_weeks"].values()),rows[0]["weeks_analyzed"]*len(self.universe))

    def test_research_variants_do_not_change_live_risk(self):
        old=(config.MAX_LINE_EUR,config.MAX_POSITIONS,config.MAX_RISK_EUR,config.MAX_TOTAL_RISK_EUR)
        rows=bt.compare_sizes(self.hist,self.universe,START,END,synthetic=True,research=True)
        self.assertEqual(len(rows),11)
        self.assertEqual((config.MAX_LINE_EUR,config.MAX_POSITIONS,config.MAX_RISK_EUR,config.MAX_TOTAL_RISK_EUR),old)
        self.assertEqual([(r["risk_per_line_eur"],r["risk_total_eur"],r["hypothetical_two_entry_cadence"]) for r in rows[5:]],
                         [(150,800,False),(200,1000,False),(150,800,True),(150,800,True),(150,800,True),(150,800,True)])
        self.assertEqual(rows[-1]["chart_base_weeks"],[13,20,26])
        self.assertTrue(rows[-1]["research_pullback_setup"])
        self.assertFalse(any(r["research_pullback_setup"] for r in rows[:-1]))
        self.assertTrue(all(0<=r["avg_exposure"]<=1 and r["peak_exposure"]>=r["avg_exposure"]-1e-10 for r in rows))

    def test_invalid_archive_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/"archive.json"
            p.write_text('[{"ticker":"AAPL","available_date":"2023-02-01","fundamental":101,"consensus":95,"source":"test"}]')
            with self.assertRaises(bt.DataError):bt.load_archives(p)

if __name__=="__main__":unittest.main()
