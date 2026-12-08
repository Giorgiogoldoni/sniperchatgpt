import unittest

from send_report import build_report


class OperationalEmailReportTests(unittest.TestCase):
    def test_report_uses_only_paper_state_and_has_three_sections(self):
        state = {
            "paper_only": True,
            "positions": {
                "ABC.MI": {
                    "name": "Example ETP",
                    "entry_date": "2026-12-01",
                    "entry_price": 10.0,
                    "latest_close": 11.0,
                    "latest_price_date": "2026-12-04",
                    "unrealized_return_pct": 10.0,
                    "stop_price": 9.0,
                    "stop_distance_pct": 22.22,
                    "stop_alert": "OK",
                    "holding_sessions": 3,
                }
            },
            "pending_entries": {"XYZ.MI": {"signal_date": "2026-12-04", "atr": 0.5}},
            "pending_exits": {"OLD.MI": "WALKING_FALSE_2_CLOSES"},
            "signals": [{
                "symbol": "XYZ.MI",
                "name": "Another ETP",
                "signal_date": "2026-12-04",
                "close": 20.0,
                "reason": "Donchian breakout + Walking",
            }],
        }
        scan = {
            "expected_last_market_date": "2026-12-07",
            "observed_last_market_date": "2026-12-04",
            "market_data_freshness": "STALE_OR_HOLIDAY",
            "universe_total": 311,
            "status_counts": {"OK": 284, "SKIPPED": 27, "ERROR": 0},
        }
        subject, body, html_body = build_report(state, scan)
        self.assertIn("1 acquisti", subject)
        self.assertIn("1 mantenimenti", subject)
        self.assertIn("1 vendite", subject)
        self.assertIn("ACQUISTA", body)
        self.assertIn("MANTIENI", body)
        self.assertIn("VENDI", body)
        self.assertIn("DATI OBSOLETI", body)
        self.assertIn("ABC.MI", body)
        self.assertIn("XYZ.MI", body)
        self.assertIn("OLD.MI", body)
        self.assertIn("DATI OBSOLETI", html_body)


if __name__ == "__main__":
    unittest.main()
