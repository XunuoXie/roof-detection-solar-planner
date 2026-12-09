"""碳减排测算模型。

所有系数都是可解释的工程近似值，集中放在这里便于调整：
- 组件功率密度 0.20 kWp/m²，杭州等效满发小时 1050 h/kWp·年
- 屋顶可利用率：平顶 0.70，坡顶 0.40，未知 0.55
- 华东电网排放因子 0.5703 kgCO2/kWh（生态环境部 2022 年全国电网平均）
"""

import math

SOLAR = {
    "kwp_per_m2": 0.20,
    "full_load_hours": 1050,
}
CO2_PER_KWH = 0.5703

COST = {
    "pv_per_w": 3.2,               # 元/Wp，含支架逆变器
    "price_per_kwh": 0.55,         # 元/kWh，浙江居民/一般工商业均价
}

REPORT = {
    "lifetime_years": 25,          # 组件设计寿命
    "degradation_per_year": 0.005,  # 年衰减 0.5%
    "coal_kg_per_kwh": 0.30,       # 每发 1 kWh 替代煤电的标准煤
    "tree_kg_co2_per_year": 18.3,  # 单棵树年固碳量
    "prep_weeks": 4,               # 勘测、备案、设计
    "weeks_per_mwp": 4,            # 施工速度：约 1 MWp / 4 周
    "grid_weeks": 2,               # 并网验收
}


def _roof_usable(roof_shape, klass):
    """返回 (可利用率, 类型标签)。"""
    shape = (roof_shape or "").lower()
    if shape in ("flat", "flat_roof"):
        return 0.70, "平顶"
    if shape in ("gable", "hip", "pitched", "skillion", "gabled"):
        return 0.40, "坡顶"
    k = (klass or "").lower()
    if any(t in k for t in ("industrial", "commercial", "retail", "warehouse")):
        return 0.70, "工商业（默认平顶）"
    if any(t in k for t in ("residential", "house", "apartment")):
        return 0.55, "居住（混合屋面）"
    return 0.55, "未知（按混合屋面）"


def assess(site_area_m2, building_stats, params=None, resource=None):
    """building_stats: count/sum_area/height_sum/height_known/shapes/classes"""
    params = params or {}
    usable_ratio = max(0.2, min(0.95, float(params.get("usable_ratio", 0.55))))
    count = building_stats["count"]
    footprint = building_stats["sum_area"] or 0.0
    avg_h = building_stats.get("avg_h")

    # 屋顶可用面积
    usable = 0.0
    roof_mix = {"平顶": 0.0, "坡顶": 0.0}
    for shape, area in building_stats["shapes"].items():
        ratio, label = _roof_usable(shape, None)
        usable += area * ratio
        if label in roof_mix:
            roof_mix[label] += area
    for klass, area in building_stats["classes"].items():
        if area and not building_stats["shapes"]:
            ratio, label = _roof_usable(None, klass)
            usable += area * ratio
    if usable <= 0 and footprint > 0:
        usable = footprint * usable_ratio

    yield_per_kwp = (resource or {}).get("yield_kwh_per_kwp") or SOLAR["full_load_hours"]
    capacity_kwp = usable * SOLAR["kwp_per_m2"]
    annual_kwh = capacity_kwp * yield_per_kwp
    co2_solar_t = annual_kwh * CO2_PER_KWH / 1000
    pv_cost = capacity_kwp * 1000 * COST["pv_per_w"]
    annual_saving = annual_kwh * COST["price_per_kwh"]
    payback = pv_cost / annual_saving if annual_saving else None

    plans = [
        {
            "id": "solar",
            "title": "屋顶光伏",
            "action": f"在 {usable:,.0f} m² 可用屋面铺设 {capacity_kwp:,.0f} kWp 光伏",
            "metric": f"年发电 {annual_kwh:,.0f} kWh",
            "co2_t": round(co2_solar_t, 1),
            "cost_wan": round(pv_cost / 10000, 1),
            "payback": round(payback, 1) if payback else None,
            "detail": (f"组件 {capacity_kwp * 1000 / 550:,.0f} 块（550W/块）"
                       if capacity_kwp else "无可用屋面"),
        },
    ]

    lifetime_years = REPORT["lifetime_years"]
    degradation = REPORT["degradation_per_year"]
    lifetime_factor = sum((1 - degradation) ** year for year in range(lifetime_years))
    lifetime_kwh = annual_kwh * lifetime_factor
    lifetime_co2_t = lifetime_kwh * CO2_PER_KWH / 1000
    coal_saved_t = annual_kwh * REPORT["coal_kg_per_kwh"] / 1000
    trees_equiv = co2_solar_t * 1000 / REPORT["tree_kg_co2_per_year"]
    build_weeks = max(2, math.ceil(capacity_kwp / 250)) if capacity_kwp else 0
    total_weeks = (REPORT["prep_weeks"] + build_weeks + REPORT["grid_weeks"]
                   if capacity_kwp else 0)
    total_months = total_weeks / 4.345
    lifetime_revenue_wan = lifetime_kwh * COST["price_per_kwh"] / 10000
    lifetime_net_wan = lifetime_revenue_wan - pv_cost / 10000

    # 25 年累计净收益（含首年投资），用于现金流曲线与回本点标注
    cashflow = [{"year": 0, "cum_wan": round(-pv_cost / 10000, 1)}]
    running = -pv_cost / 10000
    for year in range(lifetime_years):
        running += (annual_kwh * (1 - degradation) ** year
                    * COST["price_per_kwh"] / 10000)
        cashflow.append({"year": year + 1, "cum_wan": round(running, 1)})

    if capacity_kwp <= 0:
        summary = ("该区域暂未识别到可铺设光伏的屋面，"
                   "建议调整圈选范围或人工补画屋顶后重新测算。")
    else:
        summary = (
            f"该区域约 {site_area_m2 / 10000:.2f} 公顷，识别建筑 {count} 栋、"
            f"屋面投影 {footprint / 10000:.2f} 公顷，其中约 {usable:,.0f} m² 可布置光伏，"
            f"装机约 {capacity_kwp:,.0f} kWp。按 {SOLAR['full_load_hours']} h/年等效满发测算，"
            f"年发电约 {annual_kwh / 10000:,.1f} 万 kWh，可供约 {annual_kwh / 2400:,.0f} 户家庭使用；"
            f"年减碳约 {co2_solar_t:,.1f} 吨，{lifetime_years} 年累计约 {lifetime_co2_t:,.0f} 吨，"
            f"相当于约 {trees_equiv:,.0f} 棵树的年固碳量。"
            f"总投资约 {pv_cost / 10000:,.1f} 万元，年收益约 {annual_saving / 10000:,.1f} 万元，"
            f"预计 {payback:,.1f} 年回本；从勘测备案、施工到并网，整体周期约 {total_months:,.1f} 个月。"
        )

    return {
        "site": {"area_m2": round(site_area_m2, 1),
                 "area_ha": round(site_area_m2 / 10000, 2)},
        "buildings": {
            "count": count,
            "footprint_m2": round(footprint, 1),
            "coverage_pct": round(footprint / site_area_m2 * 100, 1) if site_area_m2 else 0,
            "avg_height_m": round(avg_h, 1) if avg_h else None,
            "height_known_pct": round(building_stats["height_known"] / count * 100, 1) if count else 0,
            "roof_mix": {k: round(v, 1) for k, v in roof_mix.items() if v},
        },
        "solar": {
            "usable_roof_m2": round(usable, 1),
            "capacity_kwp": round(capacity_kwp, 1),
            "annual_kwh": round(annual_kwh, 0),
            "co2_t": round(co2_solar_t, 1),
            "homes_equiv": round(annual_kwh / 2400, 0),   # 户均年用电约 2400 kWh
        },
        "totals": {
            "co2_t_year": round(co2_solar_t, 1),
            "co2_t_20y": round(co2_solar_t * 20, 0),
            "invest_wan": round(pv_cost / 10000, 1),
            "annual_saving_wan": round(annual_saving / 10000, 1),
            "payback_years": round(payback, 1) if payback else None,
        },
        "report": {
            "lifetime_years": lifetime_years,
            "lifetime_kwh": round(lifetime_kwh, 0),
            "lifetime_co2_t": round(lifetime_co2_t, 1),
            "coal_saved_t": round(coal_saved_t, 1),
            "trees_equiv": round(trees_equiv, 0),
            "construction": {
                "prep_weeks": REPORT["prep_weeks"],
                "build_weeks": build_weeks,
                "grid_weeks": REPORT["grid_weeks"],
                "total_weeks": total_weeks,
                "total_months": round(total_months, 1),
            },
            "economics": {
                "invest_wan": round(pv_cost / 10000, 1),
                "annual_saving_wan": round(annual_saving / 10000, 1),
                "payback_years": round(payback, 1) if payback else None,
                "lifetime_revenue_wan": round(lifetime_revenue_wan, 1),
                "lifetime_net_wan": round(lifetime_net_wan, 1),
                "cashflow": cashflow,
            },
            "summary": summary,
        },
        "plans": plans,
        "resource": resource or {"yield_kwh_per_kwp": SOLAR["full_load_hours"],
                                 "source": "default"},
        "params": {"usable_ratio": usable_ratio},
        "assumptions": {
            "pv_yield_kwh_per_kwp": yield_per_kwp,
            "co2_factor": CO2_PER_KWH,
            "note": "屋面可利用率为工程经验值，实际需结合结构荷载与遮挡复核",
        },
    }
