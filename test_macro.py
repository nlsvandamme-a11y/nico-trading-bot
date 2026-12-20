import unittest
from datetime import date
import macro
from unittest.mock import patch

DAY=date(2026,12,19)
def fixture(key,day):
    if key=="us_inflation":
        return {"2025-08":100,"2025-11":100,"2026-08":102.4,"2026-11":102.1}
    if key=="us_growth":
        return {"2025-Q2":100,"2025-Q3":100,"2026-Q2":102,"2026-Q3":102.5}
    if key.endswith("unemployment"):
        return {"2026-08":4.2,"2026-11":4.1}
    if key=="eu_inflation":return {"2026-08":2.4,"2026-11":2.1}
    if key=="eu_growth":return {"2026-Q2":1.5,"2026-Q3":1.2}
    if key.endswith("rate"):return {"2026-09-16":4,"2026-12-17":3.75}
    raise KeyError(key)

class MacroTests(unittest.TestCase):
    def test_complete_favourable(self):
        c=macro.context(DAY,fixture)
        self.assertEqual(c["available_count"],8)
        self.assertEqual(c["status"],"favorable")
        self.assertAlmostEqual(c["indicators"][0]["value"],2.1)
    def test_adverse_two_flags(self):
        def risk(key,day):
            if key=="eu_unemployment":return {"2026-08":4,"2026-11":4.6}
            if key=="eu_growth":return {"2026-Q2":.1,"2026-Q3":-.5}
            return fixture(key,day)
        c=macro.context(DAY,risk)
        self.assertEqual(c["status"],"défavorable")
        self.assertEqual(c["regions"]["eu"]["status"],"défavorable")
    def test_unavailable_never_favourable(self):
        def missing(key,day):
            if key=="us_rate":raise OSError()
            return fixture(key,day)
        c=macro.context(DAY,missing)
        self.assertEqual(c["available_count"],7)
        self.assertEqual(c["status"],"neutre")
    def test_future_and_stale_refused(self):
        r=macro.measure("eu_inflation",{"2026-08":2.4,"2026-11":2.1,"2027-01":100},DAY)
        self.assertEqual(r["period"],"2026-11")
        self.assertFalse(macro.measure("eu_inflation",{"2026-01":2,"2026-04":2},DAY)["available"])
        self.assertFalse(macro.measure("eu_inflation",{"2026-10":2,"2026-11":2},DAY)["available"])
    def test_eurostat_single_series_parser_and_attribution(self):
        import json
        payload={"id":["geo","time"],"size":[1,2],"dimension":{
            "geo":{"category":{"index":{"EA21":0}}},"time":{"category":{"index":{"2026-08":0,"2026-11":1}}}},
            "value":{"0":2.4,"1":2.1}}
        with patch("macro.request",return_value=json.dumps(payload)):
            raw=macro.eurostat_series("test",{"geo":"EA21"},DAY)
            self.assertEqual(raw,{"2026-08":2.4,"2026-11":2.1})
        r=macro.measure("eu_inflation",(raw,"Eurostat","https://ec.europa.eu"),DAY)
        self.assertEqual(r["source"],"Eurostat")
        payload["size"][0]=2
        with patch("macro.request",return_value=json.dumps(payload)),self.assertRaises(ValueError):
            macro.eurostat_series("test",{"geo":"EA21"},DAY)

    def test_historical_current_api_not_used(self):
        self.assertEqual(macro.context(date(2000,1,1))["status"],"non renseigné")

if __name__=="__main__":unittest.main()
