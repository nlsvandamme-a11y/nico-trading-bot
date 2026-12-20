"""Contrôles des fiches d'instruments et des graphiques, sans réseau."""
import json
import unittest
from pathlib import Path
import pandas as pd
import config, data, indicators, weekend_run as wr, export_data, universe

class DetailTests(unittest.TestCase):
    def test_isin_metadata_coverage(self):
        meta=json.loads(Path("site/data/instruments.json").read_text())
        self.assertEqual(set(meta),set(config.LEGACY_WATCHLIST))
        self.assertEqual(set(universe.members()),set(config.WATCHLIST))
        for ticker,v in meta.items():
            code=v["isin"]
            self.assertRegex(code,r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")
            digits="".join(str(ord(c)-55) if c.isalpha() else c for c in code)
            checksum=sum(sum(map(int,str(int(n)*(2 if i%2 else 1)))) for i,n in enumerate(reversed(digits)))
            self.assertEqual(checksum%10,0,ticker)
            for k in ("name","description","market","currency","source"):
                self.assertTrue(v[k],ticker)
            self.assertTrue(v["source"].startswith("https://"))

    def test_chart_is_frozen_and_moving_averages_correct(self):
        hist=data.synthetic_history(3)
        cutoff=wr.DEMO_FRIDAY
        chart=indicators.weekly_chart(hist,cutoff)
        self.assertEqual(len(chart),36)
        self.assertEqual(chart[-1]["date"],cutoff.isoformat())
        self.assertEqual(chart[0]["close"],100.0)
        features=indicators.technical_features(hist,cutoff)
        self.assertAlmostEqual(chart[-1]["mm20"]/chart[-1]["close"],features["sma20"]/features["price"],places=5)
        self.assertAlmostEqual(chart[-1]["mm40"]/chart[-1]["close"],features["sma40"]/features["price"],places=5)
        extension=hist.iloc[-1:].copy()
        extension.index=[pd.Timestamp(cutoff)+pd.Timedelta(days=3)]
        extension[["Open","High","Low","Close"]]*=10
        self.assertEqual(chart,indicators.weekly_chart(pd.concat([hist,extension]),cutoff))

    def test_chart_publication_opt_in(self):
        r=wr.analyse("GOOGL",True,3)
        self.assertTrue(r["chart"])
        d=export_data.details(r,False)
        self.assertEqual(d["chart"],[])
        self.assertEqual(d["chart_status"],"not_published")
        self.assertEqual(export_data.details(r,True)["chart"],r["chart"])
        self.assertEqual(d["sma20"],r["f"]["sma20"])

if __name__=="__main__":unittest.main()
