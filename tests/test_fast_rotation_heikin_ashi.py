import unittest
import numpy as np
import pandas as pd
from fast_rotation_heikin_ashi import heikin_ashi_t3, five_hour_bars

class HeikinAshiTests(unittest.TestCase):
    def test_ha_t3_columns_and_no_future_dependency(self):
        idx=pd.date_range("2024-01-01",periods=180,freq="B")
        c=pd.Series(100*np.exp(np.linspace(0,.2,180)+.02*np.sin(np.arange(180)/4)),index=idx)
        f=pd.DataFrame({"Open":c.shift(1).fillna(c.iloc[0]),"High":c*1.01,"Low":c*.99,"Close":c},index=idx)
        full=heikin_ashi_t3(f)
        cut=heikin_ashi_t3(f.iloc[:150])
        for col in ("HA_OPEN","HA_CLOSE","T3","HA_COLOR_FLIP","HA_T3_CROSS"):
            self.assertIn(col,full.columns)
            pd.testing.assert_series_equal(full.iloc[:150][col],cut[col])
    def test_five_hour_groups_within_session(self):
        idx=pd.date_range("2026-01-05 09:00",periods=8,freq="h").append(pd.date_range("2026-01-06 09:00",periods=6,freq="h"))
        f=pd.DataFrame({"Open":np.arange(14)+100,"High":np.arange(14)+102,"Low":np.arange(14)+99,"Close":np.arange(14)+101},index=idx)
        out=five_hour_bars(f)
        self.assertEqual(len(out),4)
        self.assertEqual(out.iloc[0].Open,100)
        self.assertEqual(out.iloc[0].Close,105)
        self.assertEqual(out.iloc[1].Close,108)
        self.assertEqual(out.iloc[2].Open,108)

if __name__=="__main__":
    unittest.main()
