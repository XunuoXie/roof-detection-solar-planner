"""碳减排测算模型。

所有系数都是可解释的工程近似值，集中放在这里便于调整：
- 组件功率密度 0.20 kWp/m²，杭州等效满发小时 1050 h/kWp·年
- 屋顶可利用率：平顶 0.70，坡顶 0.40，未知 0.55
- 华东电网排放因子 0.5703 kgCO2/kWh（生态环境部 2022 年全国电网平均）
"""

SOLAR = {
    "kwp_per_m2": 0.20,
    "full_load_hours": 1050,
}
CO2_PER_KWH = 0.5703

COST = {
    "pv_per_w": 3.2,               # 元/Wp，含支架逆变器
    "price_per_kwh": 0.55,         # 元/kWh，浙江居民/一般工商业均价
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


def assess(site_area_m2, building_stats):
    """building_stats: count/sum_area/height_sum/height_known/shapes/classes"""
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
        usable = footprint * 0.55

    capacity_kwp = usable * SOLAR["kwp_per_m2"]
    annual_kwh = capacity_kwp * SOLAR["full_load_hours"]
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
        "plans": plans,
        "assumptions": {
            "pv_yield_kwh_per_kwp": SOLAR["full_load_hours"],
            "co2_factor": CO2_PER_KWH,
            "note": "屋面可利用率为工程经验值，实际需结合结构荷载与遮挡复核",
        },
    }
