"""TDD tests for weathernext_pipeline.run_pipeline() schema and atomic write behavior."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from datetime import datetime, timezone, timedelta

import pandas as pd

LIMA_TZ = timezone(timedelta(hours=-5))


# ---------------------------------------------------------------------------
# Stub factories — always use "now" so daily filter doesn't discard rows
# ---------------------------------------------------------------------------

def _make_stub_series(hours: int = 168) -> list[dict]:
    base = datetime.now(LIMA_TZ).replace(minute=0, second=0, microsecond=0)
    rows = []
    for h in range(hours):
        t = base + timedelta(hours=h)
        rows.append({
            "time": t.isoformat(),
            "precipMean": 0.1 if h in (8, 9, 10) else 0.0,
            "precipP10": 0.0,
            "precipP50": 0.1 if h in (8, 9, 10) else 0.0,
            "precipP90": 0.3 if h in (8, 9, 10) else 0.0,
            "precipProb": 45 if h in (8, 9, 10) else 5,
            "tempMean": 20.0,
            "windMean": 5.0,
            "source": "open_meteo_multimodel",
        })
    return rows


def _make_stub_grid() -> list[dict]:
    from sources.open_meteo import TRUJILLO_ZONES
    zones = []
    base = datetime.now(LIMA_TZ).replace(minute=0, second=0, microsecond=0)
    for z in TRUJILLO_ZONES:
        hourly = []
        for h in range(168):
            t = base + timedelta(hours=h)
            hourly.append({
                "time": t.isoformat(),
                "precipMm": 0.05,
                "precipProb": 20,
            })
        zones.append({**z, "hourly": hourly})
    return zones


def _run_pipeline_with_mocks(out_path: str) -> None:
    """Patch all network sources and call run_pipeline()."""
    stub_series = _make_stub_series(168)
    stub_grid = _make_stub_grid()

    with (
        patch("weathernext_pipeline.fetch_open_meteo_multimodel",
              return_value=pd.DataFrame(stub_series)),
        patch("weathernext_pipeline.fetch_open_meteo_ensemble",
              return_value=pd.DataFrame(stub_series)),
        patch("weathernext_pipeline.fetch_trujillo_grid", return_value=stub_grid),
        patch("weathernext_pipeline.fetch_ecmwf_opendata", return_value=pd.DataFrame()),
        patch("weathernext_pipeline.fetch_gee_bundle", return_value={
            "status": "skipped", "wn3": None, "goes": None, "imerg": None,
        }),
    ):
        import weathernext_pipeline
        weathernext_pipeline.run_pipeline(
            lat=-8.1116,
            lon=-79.0288,
            hours=168,
            out_path=out_path,
            project=None,
            history_path=out_path.replace("forecast.json", "forecast_history.json"),
        )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class PipelineSchemaTests(unittest.TestCase):

    def test_top_level_keys_present(self):
        """forecast.json must have all required top-level keys."""
        with tempfile.TemporaryDirectory() as d:
            out = str(Path(d) / "forecast.json")
            _run_pipeline_with_mocks(out)
            data = json.loads(Path(out).read_text(encoding="utf-8"))

        required = {
            "generatedAt", "location", "series", "alerts",
            "horizons", "dailySummary", "todayComparison",
            "zones", "sourcesStatus",
        }
        for key in required:
            self.assertIn(key, data, f"Missing top-level key: '{key}'")

    def test_horizons_has_all_periods(self):
        """horizons must include today, 1d, 3d, 5d, 7d keys."""
        with tempfile.TemporaryDirectory() as d:
            out = str(Path(d) / "forecast.json")
            _run_pipeline_with_mocks(out)
            data = json.loads(Path(out).read_text(encoding="utf-8"))

        for period in ("today", "1d", "3d", "5d", "7d"):
            self.assertIn(period, data["horizons"], f"Missing horizons key: '{period}'")

    def test_horizons_today_has_tonight_and_fullday(self):
        """horizons.today must include nested 'tonight' and 'fullDay' keys."""
        with tempfile.TemporaryDirectory() as d:
            out = str(Path(d) / "forecast.json")
            _run_pipeline_with_mocks(out)
            data = json.loads(Path(out).read_text(encoding="utf-8"))

        today = data["horizons"]["today"]
        self.assertIn("tonight", today)
        self.assertIn("fullDay", today)

    def test_zones_count_matches_trujillo_zones(self):
        """zones list must have exactly 9 Trujillo/Quebrada entries."""
        with tempfile.TemporaryDirectory() as d:
            out = str(Path(d) / "forecast.json")
            _run_pipeline_with_mocks(out)
            data = json.loads(Path(out).read_text(encoding="utf-8"))

        self.assertEqual(len(data["zones"]), 9)
        ids = {z["id"] for z in data["zones"]}
        self.assertIn("simbal", ids)
        self.assertIn("el_porvenir", ids)
        self.assertIn("la_esperanza", ids)

    def test_daily_summary_has_up_to_8_days(self):
        """dailySummary must have between 1 and 8 day entries."""
        with tempfile.TemporaryDirectory() as d:
            out = str(Path(d) / "forecast.json")
            _run_pipeline_with_mocks(out)
            data = json.loads(Path(out).read_text(encoding="utf-8"))

        n = len(data["dailySummary"])
        self.assertGreaterEqual(n, 1, f"Expected ≥1 days, got {n}")
        self.assertLessEqual(n, 8)

    def test_sources_status_reflects_outcomes(self):
        """sourcesStatus must be a dict containing openMeteo key."""
        with tempfile.TemporaryDirectory() as d:
            out = str(Path(d) / "forecast.json")
            _run_pipeline_with_mocks(out)
            data = json.loads(Path(out).read_text(encoding="utf-8"))

        ss = data["sourcesStatus"]
        self.assertIsInstance(ss, dict)
        self.assertIn("openMeteo", ss)

    def test_atomic_write_preserves_valid_json_on_failure(self):
        """If all sources fail, existing forecast.json stays valid (sentinel preserved or new valid JSON)."""
        with tempfile.TemporaryDirectory() as d:
            out = str(Path(d) / "forecast.json")
            Path(out).write_text(
                json.dumps({"sentinel": True, "series": [], "alerts": []}),
                encoding="utf-8",
            )
            with (
                patch("weathernext_pipeline.fetch_open_meteo_multimodel",
                      side_effect=Exception("network error")),
                patch("weathernext_pipeline.fetch_open_meteo_ensemble",
                      side_effect=Exception("network error")),
                patch("weathernext_pipeline.fetch_trujillo_grid",
                      side_effect=Exception("network error")),
                patch("weathernext_pipeline.fetch_ecmwf_opendata",
                      side_effect=Exception("network error")),
                patch("weathernext_pipeline.fetch_gee_bundle", return_value={
                    "status": "skipped", "wn3": None, "goes": None, "imerg": None,
                }),
            ):
                try:
                    import weathernext_pipeline
                    weathernext_pipeline.run_pipeline(
                        lat=-8.1116, lon=-79.0288, hours=168,
                        out_path=out, project=None,
                        history_path=str(Path(d) / "history.json"),
                    )
                except Exception:
                    pass

            parsed = json.loads(Path(out).read_text(encoding="utf-8"))
            self.assertTrue(
                parsed.get("sentinel") is True or "generatedAt" in parsed,
                "forecast.json must remain valid JSON after total failure",
            )


if __name__ == "__main__":
    unittest.main()
