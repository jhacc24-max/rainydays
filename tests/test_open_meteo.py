import unittest
from unittest.mock import MagicMock

from sources.open_meteo import (
    TRUJILLO_ZONES,
    fetch_open_meteo_ensemble,
    fetch_open_meteo_multimodel,
    fetch_trujillo_grid,
)


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


class OpenMeteoSourceTests(unittest.TestCase):
    def test_trujillo_zones_includes_city_coast_and_quebradas(self):
        ids = {z["id"] for z in TRUJILLO_ZONES}
        self.assertEqual(len(TRUJILLO_ZONES), 9)
        for required in (
            "trujillo_centro",
            "huanchaco",
            "el_porvenir",
            "la_esperanza",
            "simbal",
            "viru",
        ):
            self.assertIn(required, ids)

    def test_fetch_open_meteo_multimodel_merges_models_and_lima_offset(self):
        payload = {
            "hourly": {
                "time": ["2026-11-30T14:00", "2026-11-30T15:00"],
                "temperature_2m_ecmwf_ifs": [22.0, 21.5],
                "precipitation_ecmwf_ifs": [0.4, 1.2],
                "precipitation_probability_ecmwf_ifs": [40, 80],
                "wind_speed_10m_ecmwf_ifs": [15.0, 18.0],
                "temperature_2m_ecmwf_aifs025_single": [22.4, None],
                "precipitation_ecmwf_aifs025_single": [0.8, None],
                "precipitation_probability_ecmwf_aifs025_single": [50, None],
                "wind_speed_10m_ecmwf_aifs025_single": [14.0, None],
                "temperature_2m_gfs_seamless": [21.6, 21.1],
                "precipitation_gfs_seamless": [0.0, 0.6],
                "precipitation_probability_gfs_seamless": [10, 60],
                "wind_speed_10m_gfs_seamless": [16.0, 20.0],
                "temperature_2m_icon_seamless": [22.0, 21.4],
                "precipitation_icon_seamless": [0.4, 0.9],
                "precipitation_probability_icon_seamless": [30, 70],
                "wind_speed_10m_icon_seamless": [15.0, 18.0],
            }
        }
        session = MagicMock()
        session.get.return_value = FakeResponse(payload)

        df, meta = fetch_open_meteo_multimodel(-8.1116, -79.0288, hours=48, session=session)

        self.assertEqual(len(df), 2)
        self.assertEqual(df.iloc[0]["time"], "2026-11-30T14:00-05:00")
        self.assertAlmostEqual(df.iloc[0]["tempMean"], 22.0, places=2)
        self.assertAlmostEqual(df.iloc[0]["precipMean"], 0.4, places=2)
        self.assertAlmostEqual(df.iloc[1]["precipMean"], 0.9, places=2)  # (1.2 + 0.6 + 0.9)/3
        self.assertAlmostEqual(df.iloc[0]["ecmwfIfsPrecip"], 0.4, places=2)
        self.assertAlmostEqual(df.iloc[0]["ecmwfAifsPrecip"], 0.8, places=2)
        self.assertAlmostEqual(df.iloc[0]["gfsPrecip"], 0.0, places=2)
        self.assertAlmostEqual(df.iloc[0]["iconPrecip"], 0.4, places=2)
        self.assertEqual(meta["status"], "ok")

    def test_independent_optional_feeds_join_by_timestamp(self):
        session = MagicMock()
        t1, t2 = "2026-11-30T06:00", "2026-11-30T07:00"
        session.get.side_effect = [
            FakeResponse({"hourly": {"time": [t1, t2], "precipitation_ecmwf_ifs": [0.1, 0.2]}}),
            FakeResponse({"hourly": {"time": [t2], "precipitation": [0.4]}}),
            FakeResponse({"hourly": {"time": [t1], "precipitation": [0.3], "cloud_cover_low": [90]}}),
        ]
        frame, meta = fetch_open_meteo_multimodel(-8.11, -79.05, session=session)
        self.assertEqual(frame.iloc[1]["cmaPrecip"], 0.4)
        self.assertEqual(frame.iloc[0]["wn3PrecipMean"], 0.3)
        self.assertEqual(frame.iloc[0]["cloudCoverLow"], 90)
        self.assertEqual(len(meta["models"]), 3)

    def test_fetch_open_meteo_ensemble_computes_percentiles_and_probability(self):
        # 5 members at t0: [0.0, 0.0, 0.2, 1.0, 2.0] -> mean=0.64, prob=60%, p50=0.2, p90=1.6
        payload = {
            "hourly": {
                "time": ["2026-11-30T20:00"],
                "precipitation": [0.0],
                "precipitation_member01": [0.0],
                "precipitation_member02": [0.2],
                "precipitation_member03": [1.0],
                "precipitation_member04": [2.0],
            }
        }
        session = MagicMock()
        session.get.return_value = FakeResponse(payload)

        df = fetch_open_meteo_ensemble(-8.1116, -79.0288, hours=48, session=session)

        self.assertEqual(len(df), 1)
        row = df.iloc[0]
        self.assertEqual(row["time"], "2026-11-30T20:00-05:00")
        self.assertEqual(row["precipProb"], 60)
        self.assertAlmostEqual(row["precipMean"], 0.64, places=2)
        self.assertAlmostEqual(row["precipP10"], 0.0, places=2)
        self.assertAlmostEqual(row["precipP50"], 0.2, places=2)
        self.assertAlmostEqual(row["precipP90"], 1.6, places=2)

    def test_fetch_trujillo_grid_handles_batch_response(self):
        batch_payload = [
            {
                "hourly": {
                    "time": ["2026-11-30T18:00"],
                    "precipitation_ecmwf_ifs025": [0.5 * (i + 1)],
                    "precipitation_gfs_seamless": [0.3 * (i + 1)],
                    "precipitation_probability_ecmwf_ifs025": [40],
                    "precipitation_probability_gfs_seamless": [30],
                }
            }
            for i in range(len(TRUJILLO_ZONES))
        ]
        session = MagicMock()
        session.get.return_value = FakeResponse(batch_payload)

        zones = fetch_trujillo_grid(hours=48, session=session)

        self.assertEqual(len(zones), len(TRUJILLO_ZONES))
        self.assertEqual(zones[0]["id"], TRUJILLO_ZONES[0]["id"])
        self.assertEqual(len(zones[0]["hourly"]), 1)
        self.assertAlmostEqual(zones[0]["hourly"][0]["precipMm"], 0.4, places=2)
        self.assertEqual(zones[0]["hourly"][0]["precipProb"], 35)


if __name__ == "__main__":
    unittest.main()
