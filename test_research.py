import unittest
from datetime import date

import backtest
import config
import research


def fake(label, cal_ann, cal_dd, reglages=None):
    p = {"annualized_return": cal_ann, "max_drawdown": cal_dd}
    return {"variante": label, "reglages": reglages or {"MIN_SCORE": 70}, "periodes": {"calibrage": p}}


class ResearchTests(unittest.TestCase):
    def test_overrides_are_restored(self):
        before = config.MIN_SCORE
        with research.overrides({"MIN_SCORE": 1}):
            self.assertEqual(config.MIN_SCORE, 1)
        self.assertEqual(config.MIN_SCORE, before)
        with self.assertRaises(KeyError):
            with research.overrides({"REGLAGE_INEXISTANT": 1}):
                pass

    def test_overrides_restored_after_error(self):
        before = config.MIN_SCORE
        with self.assertRaises(RuntimeError):
            with research.overrides({"MIN_SCORE": 1}):
                raise RuntimeError
        self.assertEqual(config.MIN_SCORE, before)

    def test_choice_rule(self):
        base = fake("ref", 0.02, -0.05, {})
        self.assertEqual(research.choose([base, fake("a", 0.025, -0.05)]), "ref")      # gain < 1 point
        self.assertEqual(research.choose([base, fake("a", 0.05, -0.20)]), "ref")       # recul trop fort
        self.assertEqual(research.choose([base, fake("a", 0.05, -0.10), fake("b", 0.07, -0.12)]), "b")
        self.assertEqual(research.choose([base, fake("a", 0.07, -0.10, {"MIN_SCORE": 70, "MIN_TECH_UPSIDE": .1}),
                                          fake("b", 0.07, -0.10, {"MIN_SCORE": 70})]), "b")  # à égalité, le plus simple

    def test_small_synthetic_run(self):
        periods = [("calibrage", date(2023, 1, 2), date(2023, 6, 30)), ("validation", date(2023, 7, 3), date(2023, 12, 29))]
        universe = config.BASE_WATCHLIST
        hist = backtest.synthetic_data(universe, periods[0][1], periods[-1][2])
        variants = [("Référence", {}), ("Score 60", {"MIN_SCORE": 60})]
        before = (config.MIN_SCORE, config.MIN_TECH_UPSIDE)
        rows = research.run_variants(hist, universe, periods, variants, synthetic=True)
        self.assertEqual((config.MIN_SCORE, config.MIN_TECH_UPSIDE), before)
        self.assertEqual([r["variante"] for r in rows], ["Référence", "Score 60"])
        for r in rows:
            self.assertEqual(set(r["periodes"]), {"calibrage", "validation"})
            self.assertIn("annualized_return", r["periodes"]["calibrage"])
        text = research.markdown(rows, "Référence", {"universe_size": len(universe), "requested": len(universe), "synthetic": True})
        self.assertIn("DONNÉES FICTIVES", text)
        self.assertIn("Score 60", text)


if __name__ == "__main__":
    unittest.main()
