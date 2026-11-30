import json
import os
import tempfile
import unittest

from analytics.history import update_and_compare_history


class HistoryComparisonTests(unittest.TestCase):
    def test_compares_yesterday_for_today_and_previous_same_day_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            hist_path = os.path.join(tmp, "forecast_history.json")
            # Seed yesterday's run predicting 2.0 mm / 55% for today (2026-11-30)
            seed = {
                "runsByDate": {
                    "2026-11-29": [
                        {
                            "generatedAt": "2026-11-29T18:00:00-05:00",
                            "targets": {
                                "2026-11-30": {
                                    "totalMmMean": 2.0,
                                    "totalMmP90": 4.5,
                                    "maxProb": 55,
                                    "windows": [{"label": "30 nov 19:00–22:00"}],
                                }
                            },
                        }
                    ]
                }
            }
            with open(hist_path, "w", encoding="utf-8") as f:
                json.dump(seed, f)

            # First run today says 0.4 mm / 25% -> decrease vs yesterday
            comp1 = update_and_compare_history(
                hist_path,
                today_str="2026-11-30",
                daily_targets={
                    "2026-11-30": {
                        "totalMmMean": 0.4,
                        "totalMmP90": 1.2,
                        "maxProb": 25,
                        "windows": [],
                    },
                    "2026-12-01": {
                        "totalMmMean": 3.0,
                        "totalMmP90": 6.0,
                        "maxProb": 65,
                        "windows": [],
                    },
                },
                generated_at="2026-11-30T08:00:00-05:00",
            )
            self.assertEqual(comp1["yesterdayForToday"]["totalMmMean"], 2.0)
            self.assertAlmostEqual(comp1["deltaMmVsYesterday"], -1.6, places=2)
            self.assertEqual(comp1["trend"], "disminucion")
            self.assertIsNone(comp1["previousRunForToday"])

            # Second run today updates tonight to 3.2 mm / 75% -> compares both
            comp2 = update_and_compare_history(
                hist_path,
                today_str="2026-11-30",
                daily_targets={
                    "2026-11-30": {
                        "totalMmMean": 3.2,
                        "totalMmP90": 6.5,
                        "maxProb": 75,
                        "windows": [{"label": "Hoy 20:00–23:00"}],
                    }
                },
                generated_at="2026-11-30T14:00:00-05:00",
            )
            self.assertEqual(comp2["previousRunForToday"]["totalMmMean"], 0.4)
            self.assertAlmostEqual(comp2["deltaMmVsPrevRun"], 2.8, places=2)
            self.assertEqual(comp2["trend"], "aumento")


if __name__ == "__main__":
    unittest.main()
