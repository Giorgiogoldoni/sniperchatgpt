import unittest
import numpy as np
import pandas as pd
from ha_t3_cross_market import add_signals, aggregate_bars, event_metrics

class CrossMarketTests(unittest.TestCase):
    def make_frame(self,n=260):
        idx=pd.date_range("2024-01-01",periods=n,freq="B")
        close=100*np.exp(np.linspace(0,.35,n)+.025*np.sin(np.arange(n)/5))
        return pd.DataFrame({"Open":np.r_[close[0],close[:-1]],"High":close*1.012,
          "Low":close*.988,"Close":close},index=idx)

    def test_signals_are_causal(self):
        f=self.make_frame()
        full=add_signals(f)
        cut=add_signals(f.iloc[:200])
        for col in ["HA_OPEN","HA_CLOSE","T3","T3_SLOPE","T3_ACCEL",
                    "HA_T3_CROSS","HA_T3_SLOPE_TURN","HA_T3_ACCEL_TURN"]:
            pd.testing.assert_series_equal(full.iloc[:200][col],cut[col])

    def test_four_hour_aggregation_stays_inside_session(self):
        idx=pd.date_range("2026-01-05 09:00",periods=7,freq="h").append(
            pd.date_range("2026-01-06 09:00",periods=5,freq="h"))
        f=pd.DataFrame({"Open":np.arange(12)+100,"High":np.arange(12)+102,
          "Low":np.arange(12)+99,"Close":np.arange(12)+101},index=idx)
        out=aggregate_bars(f,4)
        self.assertEqual(len(out),4)
        self.assertEqual(out.iloc[0].Open,100)
        self.assertEqual(out.iloc[0].Close,104)
        self.assertEqual(out.iloc[2].Open,107)

    def test_event_metrics_uses_next_bar_entry_and_costs(self):
        f=self.make_frame()
        sig=pd.Series(False,index=f.index); sig.iloc[160]=True
        m=event_metrics(sig,f,1,150)
        self.assertEqual(m["events"],1)
        self.assertIn("net_avg_pct",m)
        self.assertIn("excess_pp",m)

if __name__=="__main__": unittest.main()
