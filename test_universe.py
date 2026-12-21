"""Contrôles sans réseau du périmètre et du préfiltre V5."""
import unittest
from datetime import date
from unittest.mock import patch
import universe, config, weekend_run as wr, data, indicators, portfolio as pf

class UniverseTests(unittest.TestCase):
    def test_composition_and_effective_changes(self):
        before=universe.members("2026-12-18")
        after=universe.members("2026-12-21")
        for d,rows in [("2026-12-18",before),("2026-12-21",after)]:
            s=universe.summary(rows,d)
            self.assertEqual(s["counts"],{"S&P 500":503,"Nasdaq-100":101,"CAC 40":40})
            self.assertEqual((s["stock_count"],s["etf_count"],s["overlaps"]),(558,3,86))
            self.assertEqual(len(rows),561)
        self.assertIn("ARE",before);self.assertNotIn("ARE",after)
        self.assertNotIn("LNG",before);self.assertIn("LNG",after)
        self.assertIn("ALNY",before);self.assertNotIn("ALNY",after)
        self.assertIn("DXCM",after)
        self.assertNotIn("Nasdaq-100",after["DXCM"]["indices"])
        self.assertIn("Nasdaq-100",after["GM"]["indices"])
        self.assertEqual(pf.share_id("GOOG"),pf.share_id("GOOGL"))
        self.assertEqual(pf.share_id("FOX"),pf.share_id("FOXA"))
        self.assertEqual(pf.share_id("NWS"),pf.share_id("NWSA"))
        self.assertFalse(universe.fresh("2026-12-17"))
        self.assertFalse(universe.fresh("2027-02-15"))
        self.assertTrue(universe.fresh("2026-12-21"))

    def test_references(self):
        self.assertEqual(wr.benchmark_ticker("AAPL"),"QQQ")
        self.assertEqual(wr.benchmark_ticker("JNJ"),"SPY")
        self.assertEqual(wr.benchmark_ticker("AIR.PA"),"^FCHI")
        self.assertEqual(wr.benchmark_ticker("PUST.PA"),"CNDX.AS")

    def test_insufficient_coverage_and_no_full_queries_for_rejected(self):
        names=("AAPL","JNJ","AIR.PA")
        rows={t:universe.members()[t] for t in names}
        # AAPL has two memberships; the only CAC constituent is missing.
        h=data.synthetic_history(3)
        def prices(tickers):
            return {t:h for t in tickers if t!="AIR.PA"}
        with patch.object(universe,"members",return_value=rows),patch.object(data,"fx_rate",return_value=1),patch.object(wr,"potentially_eligible",return_value=False):
            ranked,s=wr.scan_with_summary(False,wr.DEMO_FRIDAY,price_loader=prices,info_loader=lambda t:None)
        self.assertFalse(s["entry_data_ok"])
        self.assertEqual(s["missing"],["AIR.PA"])
        self.assertEqual(s["full_requested"],2)
        self.assertTrue(all(r["score"] is None for r in ranked))

    def test_prepared_indicators_match_causal_values(self):
        h=data.synthetic_history(5)
        cutoff=wr.DEMO_FRIDAY
        f=indicators.technical_features(h,cutoff)
        g=indicators.prepared_at(indicators.prepare_weekly(h,cutoff),cutoff)
        for k in f:
            if k=="bollinger":self.assertEqual(f[k],g[k])
            elif k!="target":self.assertAlmostEqual(f[k],g[k],places=8)
        if f["price"]>f["sma20"]>f["sma40"] and 50<=f["rsi"]<=70 and f["macd_hist"]>0:
            self.assertEqual(f["target"],g["target"])

    def test_filter_audit_exclusive_and_strict(self):
        from copy import deepcopy
        from test_portfolio import pick
        good={**pick("A"),"regime":"favorable","tech":100,"momentum":90,"etf":False}
        no_index={**good,"regime":"défavorable"}
        no_trend={**good,"trend_ok":False}
        no_target=deepcopy(good);no_target["f"]["target"]=None
        small=deepcopy(good);small["f"]["target"]={"target_local":120,"upside":.2}
        missing={**good,"score":None}
        low={**good,"score":79}
        expensive={**good,"f":{**good["f"],"price_eur":config.MAX_LINE_EUR}}
        rows=[good,no_index,no_trend,no_target,small,missing,low,expensive]
        self.assertEqual(wr.filter_audit(rows),dict.fromkeys(wr.FILTER_REASONS,1))
        self.assertTrue(wr.potentially_eligible(missing))
        self.assertFalse(wr.potentially_eligible(small))
        self.assertFalse(wr.potentially_eligible(expensive))
