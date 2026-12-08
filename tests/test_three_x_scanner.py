import unittest
import pandas as pd
from three_x_scanner import score_instrument, build_report

class ThreeXScannerTests(unittest.TestCase):
    def test_uptrend_candidate(self):
        idx=pd.date_range("2026-01-01",periods=60,freq="B")
        close=pd.Series([100+i for i in range(60)],index=idx)
        frame=pd.DataFrame({"Open":close-.2,"High":close+.5,"Low":close-.5,"Close":close})
        row=score_instrument(frame,{"yahoo":"TEST.MI","name":"Test","short":False})
        self.assertEqual(row["status"],"BUY_CANDIDATE")
    def test_report_groups(self):
        a={"symbol":"A","direction":"LONG_ETP","score":1,"status":"BUY_CANDIDATE"}
        b={"symbol":"B","direction":"SHORT_ETP","score":2,"status":"WATCH"}
        r=build_report([a,b],"2026-12-08T00:00:00Z","2026-12-07","2026-12-07")
        self.assertEqual(r["universe_3x"],2)
        self.assertEqual(r["data_freshness"],"OK")
