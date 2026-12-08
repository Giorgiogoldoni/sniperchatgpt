import unittest
import numpy as np
import pandas as pd
from ha_t3_early_reversal import enrich, summarize, evaluate, BANDS

class EarlyReversalTests(unittest.TestCase):
    def setUp(self):
        n=360
        x=np.arange(n,dtype=float)
        close=100+0.025*x+2*np.sin(x/11)
        self.frame=pd.DataFrame({"Open":close-0.15,"High":close+0.5,"Low":close-0.5,"Close":close},
                                index=pd.date_range("2020-01-01",periods=n,freq="B"))

    def test_features_are_finite_after_warmup(self):
        d=enrich(self.frame)
        self.assertTrue(d["ATR"].dropna().gt(0).all())
        self.assertTrue(np.isfinite(d["DIST_ATR"].dropna()).all())
        self.assertIn("EARLY_ACCEL",d)

    def test_distance_bands_are_fixed_and_ordered(self):
        self.assertLess(BANDS["early_near_t3"]["low"],BANDS["early_near_t3"]["high"])
        self.assertEqual(BANDS["early_near_t3"],{"low":-1.25,"high":0.35})

    def test_no_signal_returns_empty_metrics(self):
        d=enrich(self.frame).dropna(subset=["T3","T3_ACCEL","ATR","DIST_ATR"])
        m=summarize(pd.Series(False,index=d.index),d,5,30)
        self.assertEqual(m["events"],0)
        self.assertIsNone(m["net_avg_pct"])

    def test_regime_diagnostics_are_reported(self):
        result=evaluate(self.frame)
        self.assertIn("regimes",result["variants"])
        self.assertEqual(set(result["variants"]["regimes"]),{"bull","bear","sideways"})
        self.assertIn("walk_forward",result["variants"])
        self.assertTrue(result["variants"]["walk_forward"])

if __name__=="__main__":unittest.main()
