import unittest
import pandas as pd
import numpy as np
from fast_rotation import add_fast_indicators

class FastRotationTests(unittest.TestCase):
    def setUp(self):
        idx=pd.date_range("2024-01-01",periods=180,freq="D")
        close=pd.Series(100*np.exp(np.linspace(0,0.35,180)+0.02*np.sin(np.arange(180)/3)),index=idx)
        self.frame=pd.DataFrame({"Open":close.shift(1).fillna(close.iloc[0]),"High":close*1.01,
            "Low":close*0.99,"Close":close,"Volume":100000},index=idx)

    def test_indicators_exist_and_are_numeric(self):
        out=add_fast_indicators(self.frame)
        for col in ("CMO5","MACD_HIST","WILLR5","QQE_TREND","ATR14","FAST_SCORE","COMBO_ENTRY"):
            self.assertIn(col,out.columns)
        self.assertTrue(out["FAST_SCORE"].dropna().between(0,4).all())

    def test_cmo_and_williams_bounds(self):
        out=add_fast_indicators(self.frame)
        self.assertTrue(out["CMO5"].dropna().between(-100,100).all())
        self.assertTrue(out["WILLR5"].dropna().between(-100,0).all())

    def test_missing_ohlc_rejected(self):
        with self.assertRaises(ValueError):
            add_fast_indicators(self.frame.drop(columns=["High"]))

if __name__=="__main__":
    unittest.main()
