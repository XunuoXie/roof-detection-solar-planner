"""太阳能资源换算测试。"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import resources  # noqa: E402

GHI = [2.1, 2.5, 3.5, 4.2, 4.5, 4.0, 5.1, 4.8, 3.8, 3.3, 2.4, 2.2]


class PlaneOfArrayTest(unittest.TestCase):
    def test_horizontal_equals_ghi(self):
        poa = resources.plane_of_array(GHI, 30.27, 0)
        annual = sum(GHI) * 30.4
        self.assertAlmostEqual(poa, annual, delta=annual * 0.02)

    def test_tilted_south_beats_horizontal(self):
        flat = resources.plane_of_array(GHI, 30.27, 0)
        tilt = resources.best_tilt(GHI, 30.27)
        tilted = resources.plane_of_array(GHI, 30.27, tilt, 0)
        self.assertGreater(tilted, flat * 1.03)

    def test_south_beats_east(self):
        south = resources.plane_of_array(GHI, 30.27, 25, 0)
        east = resources.plane_of_array(GHI, 30.27, 25, -90)
        self.assertGreater(south, east)

    def test_best_tilt_in_range(self):
        tilt = resources.best_tilt(GHI, 30.27)
        self.assertTrue(10 <= tilt <= 40, tilt)

    def test_site_resource_uses_climatology(self):
        original = resources.climatology
        resources.climatology = lambda lat, lon: {
            "ghi": GHI, "temperature": [16.0] * 12, "source": "test"}
        try:
            result = resources.site_resource(30.27, 120.15, tilt=None, pr=0.78)
        finally:
            resources.climatology = original
        self.assertEqual(result["source"], "test")
        self.assertAlmostEqual(result["yield_kwh_per_kwp"],
                               result["poa_annual"] * 0.78, delta=2)
        self.assertGreater(result["poa_annual"], 1200)
        self.assertLess(result["poa_annual"], 1800)


if __name__ == "__main__":
    unittest.main()
