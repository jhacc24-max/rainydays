from datetime import datetime, timedelta, timezone
import unittest

import pandas as pd

from analytics.rain_summary import (
    build_daily_summary,
    build_enhanced_alerts,
    build_horizons_summary,
    build_zone_summaries,
    detect_rain_windows,
    merge_hourly_series,
)

LIMA_TZ = timezone(timedelta(hours=-5))


def _make_hourly_rows(start_dt: datetime, count: int, rain_hours: dict[int, tuple[float, float, int]]):
    rows = []
    for i in range(count):
        dt = start_dt + timedelta(hours=i)
        mm_mean, mm_p90, prob = rain_hours.get(i, (0.0, 0.0, 0))
        rows.append(
            {
                "time": dt.strftime("%Y-%m-%dT%H:%M-05:00"),
                "tempMean": 21.0 + (i % 5) * 0.5,
                "tempP10": 20.5,
                "tempP90": 23.0,
                "precipMean": mm_mean,
                "precipP10": round(mm_mean * 0.3, 3),
                "precipP50": mm_mean,
                "precipP90": mm_p90,
                "precipProb": prob,
                "windMean": 15.0,
                "windP90": 20.0,
                "ecmwfIfsPrecip": mm_mean,
                "ecmwfAifsPrecip": mm_mean * 1.1,
                "gfsPrecip": mm_mean * 0.9,
                "iconPrecip": mm_mean,
                "source": "open_meteo_multimodel",
            }
        )
    return rows


class RainSummaryTests(unittest.TestCase):
    def test_detect_rain_windows_merges_single_hour_gap(self):
        start = datetime(2026, 11, 30, 18, 0, tzinfo=LIMA_TZ)
        # Rain at 19:00, dry gap at 20:00, rain at 21:00 -> 1 merged window 19:00-22:00
        rows = _make_hourly_rows(
            start,
            6,
            {
                1: (0.8, 1.5, 55),
                2: (0.0, 0.0, 10),
                3: (1.2, 2.4, 70),
            },
        )
        windows = detect_rain_windows(rows)
        self.assertEqual(len(windows), 1)
        self.assertEqual(windows[0]["start"], "2026-11-30T19:00-05:00")
        self.assertEqual(windows[0]["end"], "2026-11-30T21:00-05:00")
        self.assertAlmostEqual(windows[0]["mmMean"], 2.0, places=2)
        self.assertEqual(windows[0]["maxProb"], 70)

    def test_build_horizons_summary_covers_today_tonight_1d_3d_5d_7d(self):
        now_lima = datetime(2026, 11, 30, 14, 15, tzinfo=LIMA_TZ)
        start = datetime(2026, 11, 30, 14, 0, tzinfo=LIMA_TZ)
        # 168h total. Put rain tonight (idx 6 -> 20:00), tomorrow (idx 18 -> Dec 1 08:00),
        # day 3 (idx 60 -> Dec 3), day 5 (idx 108 -> Dec 5), day 7 (idx 156 -> Dec 7).
        series = _make_hourly_rows(
            start,
            168,
            {
                6: (1.5, 3.0, 65),    # Today 20:00 (tonight)
                18: (2.0, 4.0, 75),   # Tomorrow 08:00 (1d)
                60: (3.0, 5.0, 80),   # Within 3d
                108: (4.0, 6.0, 85),  # Within 5d
                156: (2.5, 4.5, 60),  # Within 7d
            },
        )

        horizons = build_horizons_summary(series, now_lima)

        self.assertEqual(set(horizons.keys()), {"today", "1d", "3d", "5d", "7d"})
        self.assertAlmostEqual(horizons["today"]["totalMmMean"], 1.5, places=2)
        self.assertAlmostEqual(horizons["today"]["tonight"]["totalMmMean"], 1.5, places=2)
        self.assertEqual(horizons["today"]["tonight"]["maxProb"], 65)
        self.assertAlmostEqual(horizons["1d"]["totalMmMean"], 2.0, places=2)
        self.assertAlmostEqual(horizons["3d"]["totalMmMean"], 6.5, places=2)
        self.assertAlmostEqual(horizons["5d"]["totalMmMean"], 10.5, places=2)
        self.assertAlmostEqual(horizons["7d"]["totalMmMean"], 13.0, places=2)
        self.assertIn(horizons["7d"]["consensus"], {"alto", "medio", "bajo"})

    def test_merge_hourly_series_blends_multimodel_and_ensemble(self):
        multi_df = pd.DataFrame(
            [
                {
                    "time": "2026-11-30T15:00-05:00",
                    "tempMean": 22.0,
                    "precipMean": 1.0,
                    "precipProbModel": 40,
                    "windMean": 16.0,
                    "ecmwfIfsPrecip": 1.2,
                    "ecmwfAifsPrecip": 0.8,
                    "gfsPrecip": 1.0,
                    "iconPrecip": 1.0,
                }
            ]
        )
        ens_df = pd.DataFrame(
            [
                {
                    "time": "2026-11-30T15:00-05:00",
                    "precipMean": 1.4,
                    "precipP10": 0.2,
                    "precipP50": 1.1,
                    "precipP90": 3.0,
                    "precipProb": 72,
                    "ensembleMembers": 51,
                }
            ]
        )
        merged = merge_hourly_series(multi_df, ens_df)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["precipProb"], 72)
        self.assertAlmostEqual(merged[0]["precipP90"], 3.0, places=2)
        self.assertAlmostEqual(merged[0]["precipMean"], 1.2, places=2)

    def test_build_daily_and_zone_summaries_and_basin_alerts(self):
        now_lima = datetime(2026, 11, 30, 14, 0, tzinfo=LIMA_TZ)
        series = _make_hourly_rows(now_lima, 72, {6: (1.0, 2.0, 50)})
        daily = build_daily_summary(series, now_lima)
        self.assertGreaterEqual(len(daily), 3)

        zones = build_zone_summaries(
            [
                {
                    "id": "simbal",
                    "name": "Simbal · Cuenca Alta Moche",
                    "lat": -7.975,
                    "lon": -78.815,
                    "zoneType": "cuenca_alta",
                    "hourly": [
                        {"time": "2026-11-30T20:00-05:00", "precipMm": 8.5, "precipProb": 80}
                    ],
                }
            ],
            now_lima,
        )
        self.assertEqual(len(zones), 1)
        self.assertAlmostEqual(zones[0]["horizons"]["today"]["totalMm"], 8.5, places=2)

        horizons = build_horizons_summary(series, now_lima)
        alerts = build_enhanced_alerts(horizons, zones, now_lima=now_lima)
        ids = {a["id"] for a in alerts}
        self.assertIn("basin-quebrada-watch", ids)


if __name__ == "__main__":
    unittest.main()
