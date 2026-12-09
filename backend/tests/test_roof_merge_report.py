"""屋顶重叠合并与效益测算的回归测试。

运行：backend/.venv/bin/python -m unittest discover -s backend/tests -v
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from shapely.geometry import box  # noqa: E402

from app import analysis, roofs  # noqa: E402


def square(offset=0.0, size=0.001):
    return box(120.0 + offset, 30.0, 120.0 + offset + size, 30.0 + size)


def stats(count=1, sum_area=1000.0, shapes=None, classes=None, height_known=0):
    return {
        "count": count,
        "sum_area": sum_area,
        "height_known": height_known,
        "shapes": shapes or {},
        "classes": classes or {},
    }


class MergeOverlapsTest(unittest.TestCase):
    def test_heavy_overlap_merges_into_one(self):
        a = square(0.0)
        b = square(0.0006)  # 40% overlap of each
        merged = roofs.merge_overlaps([(a, roofs.area_m2(a), 0.9),
                                       (b, roofs.area_m2(b), 0.6)])
        self.assertEqual(len(merged), 1)
        geometry, area, score = merged[0]
        # 并集宽度 = 边长 + 偏移 = 0.0016，约为单个方块的 1.6 倍
        self.assertAlmostEqual(area, 1.6 * roofs.area_m2(a), delta=roofs.area_m2(a) * 0.02)
        self.assertEqual(score, 0.9)
        self.assertLess(area, roofs.area_m2(a) + roofs.area_m2(b))

    def test_disjoint_roofs_stay_separate(self):
        a = square(0.0)
        b = square(0.002)
        merged = roofs.merge_overlaps([(a, roofs.area_m2(a), 0.9),
                                       (b, roofs.area_m2(b), 0.8)])
        self.assertEqual(len(merged), 2)

    def test_any_real_overlap_merges(self):
        a = square(0.0)
        b = square(0.00095)  # 5% overlap of each
        merged = roofs.merge_overlaps([(a, roofs.area_m2(a), 0.9),
                                       (b, roofs.area_m2(b), 0.8)])
        self.assertEqual(len(merged), 1)

    def test_touching_roofs_stay_separate(self):
        a = square(0.0)
        b = square(0.001)  # 共边，无交叠面积
        merged = roofs.merge_overlaps([(a, roofs.area_m2(a), 0.9),
                                       (b, roofs.area_m2(b), 0.8)])
        self.assertEqual(len(merged), 2)

    def test_three_way_chain_merges(self):
        entries = [(square(0.0), 0.0, 0.9),
                   (square(0.0006), 0.0, 0.7),
                   (square(0.0012), 0.0, 0.8)]
        merged = roofs.merge_overlaps(entries)
        self.assertEqual(len(merged), 1)


class ReportTest(unittest.TestCase):
    def test_energy_carbon_and_payback(self):
        result = analysis.assess(10000.0, stats(count=5, sum_area=6000.0,
                                                shapes={"flat": 6000.0}))
        solar = result["solar"]
        # 平顶 70% 可用，组件 0.2 kWp/m2，1050 h
        self.assertAlmostEqual(solar["usable_roof_m2"], 4200.0, places=1)
        self.assertAlmostEqual(solar["capacity_kwp"], 840.0, places=1)
        self.assertAlmostEqual(solar["annual_kwh"], 840.0 * 1050, delta=1)

        report = result["report"]
        self.assertEqual(report["lifetime_years"], 25)
        self.assertGreater(report["lifetime_kwh"], solar["annual_kwh"] * 20)
        self.assertLess(report["lifetime_kwh"], solar["annual_kwh"] * 25)
        self.assertAlmostEqual(report["lifetime_co2_t"],
                               report["lifetime_kwh"] * 0.5703 / 1000, delta=1)
        self.assertGreater(report["coal_saved_t"], 0)
        self.assertGreater(report["trees_equiv"], 0)

        econ = report["economics"]
        self.assertAlmostEqual(econ["invest_wan"], 840 * 1000 * 3.2 / 10000, delta=0.1)
        self.assertAlmostEqual(econ["payback_years"],
                               econ["invest_wan"] / econ["annual_saving_wan"], delta=0.2)

        build = report["construction"]
        self.assertEqual(build["prep_weeks"], 4)
        self.assertGreaterEqual(build["build_weeks"], 2)
        self.assertGreater(build["total_weeks"], build["build_weeks"])
        self.assertGreater(report["construction"]["total_months"], 0)

        self.assertIn("吨", report["summary"])
        self.assertIn("年", report["summary"])

    def test_params_and_resource_change_yield(self):
        result = analysis.assess(
            10000.0, stats(count=2, sum_area=4000.0),
            {"usable_ratio": 0.5},
            {"yield_kwh_per_kwp": 1200, "tilt": 22, "aspect": 0, "pr": 0.8, "source": "test"})
        self.assertAlmostEqual(result["solar"]["usable_roof_m2"], 2000.0, places=1)
        self.assertAlmostEqual(result["solar"]["capacity_kwp"], 400.0, places=1)
        self.assertAlmostEqual(result["solar"]["annual_kwh"], 400.0 * 1200, delta=1)
        self.assertEqual(result["resource"]["source"], "test")

    def test_cashflow_series_matches_totals(self):
        result = analysis.assess(10000.0, stats(count=5, sum_area=6000.0,
                                                shapes={"flat": 6000.0}))
        econ = result["report"]["economics"]
        flow = econ["cashflow"]
        self.assertEqual(len(flow), result["report"]["lifetime_years"] + 1)
        self.assertEqual(flow[0]["year"], 0)
        self.assertAlmostEqual(flow[0]["cum_wan"], -econ["invest_wan"], delta=0.2)
        self.assertAlmostEqual(flow[-1]["cum_wan"], econ["lifetime_net_wan"], delta=0.5)
        # 回本:累计值由负转正的那一年应等于回本年限
        crossed = next(point["year"] for point in flow if point["cum_wan"] >= 0)
        self.assertAlmostEqual(crossed, econ["payback_years"], delta=1.0)

    def test_empty_site_is_safe(self):
        result = analysis.assess(0.0, stats(count=0, sum_area=0.0))
        self.assertEqual(result["solar"]["capacity_kwp"], 0)
        self.assertEqual(result["report"]["lifetime_kwh"], 0)
        self.assertIsNone(result["totals"]["payback_years"])
        self.assertTrue(result["report"]["summary"])


if __name__ == "__main__":
    unittest.main()
