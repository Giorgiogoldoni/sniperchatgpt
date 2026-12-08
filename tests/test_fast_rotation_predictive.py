import unittest
import numpy as np
import pandas as pd
from fast_rotation_predictive import build_features, _event_stats

class PredictiveResearchTests(unittest.TestCase):
    def setUp(self):
        idx = pd.date_range("2020-01-01", periods=320, freq="B")
        close = pd.Series(100*np.exp(np.linspace(0, .35, len(idx)) + .035*np.sin(np.arange(len(idx))/4)), index=idx)
        self.frame = pd.DataFrame({
            "Open": close.shift(1).fillna(close.iloc[0]),
            "High": close*1.012, "Low": close*.988, "Close": close,
            "Volume": np.full(len(idx), 100000)
        }, index=idx)

    def test_feature_columns_and_score_bounds(self):
        out = build_features(self.frame)
        for col in ("SQUEEZE_RELEASE", "RSI2_REBOUND", "WILLR_REBOUND",
                    "CMF_IMPROVING", "RSI_BULL_DIV", "PREDICTOR_SCORE", "ANTICIPATORY_2OF5"):
            self.assertIn(col, out.columns)
        self.assertTrue(out["PREDICTOR_SCORE"].between(0, 5).all())

    def test_no_future_data_in_features(self):
        full = build_features(self.frame)
        cut = build_features(self.frame.iloc[:250])
        pd.testing.assert_series_equal(full.iloc[:250]["PREDICTOR_SCORE"], cut["PREDICTOR_SCORE"])

    def test_event_study_reports_oos(self):
        signal = pd.Series([False]*30 + [True]*10 + [False]*60)
        forward = pd.Series(np.linspace(-.01, .02, 100))
        result = _event_stats(signal, forward, 60)
        self.assertEqual([x["sample"] for x in result["samples"]], ["all", "in_sample", "out_of_sample"])
        self.assertEqual(result["samples"][1]["events"], 10)
        self.assertEqual(result["samples"][2]["events"], 0)

if __name__ == "__main__":
    unittest.main()
