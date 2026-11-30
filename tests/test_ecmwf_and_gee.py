import unittest

from sources.ecmwf_ifs import build_ecmwf_steps, compute_incremental_precip_mm_hr
from sources.gee_sources import fetch_gee_bundle, normalize_goes_brightness_k


class EcmwfAndGeeTests(unittest.TestCase):
    def test_build_ecmwf_steps_covers_7_days(self):
        steps = build_ecmwf_steps(168)
        self.assertEqual(steps[0], 0)
        self.assertEqual(steps[-1], 168)
        self.assertIn(72, steps)
        self.assertIn(120, steps)
        self.assertIn(144, steps)
        self.assertIn(150, steps)

    def test_compute_incremental_precip_mm_hr_converts_cumulative_meters(self):
        steps = [0, 3, 6, 9]
        # Cumulative meters: 0 -> 3mm -> 3mm -> 9mm
        cumulative_m = [0.0, 0.003, 0.0029999, 0.009]
        rates = compute_incremental_precip_mm_hr(steps, cumulative_m)
        self.assertEqual(len(rates), 4)
        self.assertEqual(rates[0], 0.0)
        self.assertAlmostEqual(rates[1], 1.0, places=3)  # 3mm / 3h = 1.0 mm/h
        self.assertEqual(rates[2], 0.0)  # tiny float dip clamped to 0
        self.assertAlmostEqual(rates[3], 2.0, places=2)  # 6mm / 3h = 2.0 mm/h

    def test_normalize_goes_brightness_k_handles_raw_and_kelvin_values(self):
        self.assertAlmostEqual(normalize_goes_brightness_k(235.4), 235.4, places=1)
        self.assertAlmostEqual(
            normalize_goes_brightness_k(2955, scale=0.06145332, offset=89.62),
            271.21,
            places=2,
        )
        # Fallback scaling when metadata missing but DN > 500
        scaled_fallback = normalize_goes_brightness_k(2955)
        self.assertIsNotNone(scaled_fallback)
        self.assertTrue(170.0 <= scaled_fallback <= 340.0)
        self.assertIsNone(normalize_goes_brightness_k(None))

    def test_fetch_gee_bundle_without_project_skips_cleanly(self):
        bundle = fetch_gee_bundle(None, -8.1116, -79.0288, hours=168)
        self.assertFalse(bundle["weathernextAvailable"])
        self.assertEqual(bundle["sourcesStatus"]["weathernext3"]["status"], "skipped")
        self.assertEqual(bundle["sourcesStatus"]["imerg"]["status"], "skipped")
        self.assertEqual(bundle["sourcesStatus"]["goes19"]["status"], "skipped")


if __name__ == "__main__":
    unittest.main()
