"""太阳能资源：NASA POWER 气候平均 + 倾斜面辐照换算。

方法对应 Duffie & Beckman《Solar Engineering of Thermal Processes》的月均法：
月均水平面辐照 -> Erbs 漫射比例 -> 倾斜面（含朝向）波束分量换算 -> 地面反射。
结果按 0.5° 网格落盘缓存，避免重复请求；离线时退回保守默认值。
"""

import json
import logging
import math
import time
from pathlib import Path

import httpx

from .config import CACHE_DIR

LOGGER = logging.getLogger(__name__)
SOLAR_DIR = CACHE_DIR / "solar"
SOLAR_DIR.mkdir(parents=True, exist_ok=True)

NASA_URL = "https://power.larc.nasa.gov/api/temporal/climatology/point"
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN",
          "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
DAYS = (31.0, 28.25, 31.0, 30.0, 31.0, 30.0, 31.0, 31.0, 30.0, 31.0, 30.0, 31.0)
REP_DAY = (17, 16, 16, 15, 15, 11, 17, 16, 15, 15, 14, 10)
GSC = 1367.0          # 太阳常数 W/m²
ALBEDO = 0.2          # 地面反射率
CACHE_TTL = 180 * 86400
DEFAULT_GHI = 3.4     # kWh/m²/day，离线兜底
DEFAULT_PR = 0.78


def _declination(n):
    return math.radians(23.45) * math.sin(math.radians(360.0 * (284 + n) / 365.0))


def _sunset_angle(lat, decl):
    value = -math.tan(math.radians(lat)) * math.tan(decl)
    return math.acos(max(-1.0, min(1.0, value)))


def _extraterrestrial(lat, decl, ws, n):
    phi = math.radians(lat)
    return (24 * 3600 / math.pi) * GSC * (1 + 0.033 * math.cos(math.radians(360 * n / 365))) * (
        math.cos(phi) * math.cos(decl) * math.sin(ws)
        + ws * math.sin(phi) * math.sin(decl)) / 1e6


def _diffuse_fraction(kt, ws_deg):
    """Erbs et al. (1982) 月均漫射比例。"""
    if kt <= 0.22:
        return 1.0 - 0.09 * kt
    if kt <= 0.80:
        if ws_deg <= 81.4:
            return 1.391 - 3.560 * kt + 4.189 * kt ** 2 - 2.137 * kt ** 3
        return 1.311 - 3.022 * kt + 3.427 * kt ** 2 - 1.821 * kt ** 3
    return 0.165


def _beam_ratio(lat, decl, tilt, aspect):
    """倾斜面/水平面波束分量比（按日积分）。

    aspect：0 正南，负值偏东，正值偏西（度）。
    """
    phi = math.radians(lat)
    beta = math.radians(tilt)
    gamma = math.radians(aspect)
    ws = _sunset_angle(lat, decl)
    numerator = denominator = 0.0
    step = math.radians(1.0)
    hour_angle = -ws
    while hour_angle <= ws:
        cos_z = (math.sin(phi) * math.sin(decl)
                 + math.cos(phi) * math.cos(decl) * math.cos(hour_angle))
        if cos_z > 0:
            cos_t = (math.sin(decl) * math.sin(phi) * math.cos(beta)
                     - math.sin(decl) * math.cos(phi) * math.sin(beta) * math.cos(gamma)
                     + math.cos(decl) * math.cos(phi) * math.cos(beta) * math.cos(hour_angle)
                     + math.cos(decl) * math.sin(phi) * math.sin(beta) * math.cos(gamma) * math.cos(hour_angle)
                     + math.cos(decl) * math.sin(beta) * math.sin(gamma) * math.sin(hour_angle))
            numerator += max(0.0, cos_t)
            denominator += cos_z
        hour_angle += step
    return numerator / denominator if denominator else 0.0


def _day_of_year(index):
    """月份索引 -> 代表日的年积日。"""
    return sum(DAYS[:index]) + REP_DAY[index]


def plane_of_array(ghi_monthly, lat, tilt, aspect=0.0):
    """月均水平面辐照（kWh/m²/day）-> 年倾斜面辐照（kWh/m²）。"""
    total = 0.0
    for index, ghi in enumerate(ghi_monthly):
        if ghi <= 0:
            continue
        day = _day_of_year(index)
        decl = _declination(day)
        ws = _sunset_angle(lat, decl)
        h0 = _extraterrestrial(lat, decl, ws, day)
        kt = min(1.0, ghi * 3.6 / h0) if h0 > 0 else 0.0
        diffuse_ratio = _diffuse_fraction(kt, math.degrees(ws))
        diffuse = ghi * diffuse_ratio
        beam = max(0.0, ghi - diffuse)
        rb = _beam_ratio(lat, decl, tilt, aspect)
        beta = math.radians(tilt)
        poa = (beam * rb
               + diffuse * (1 + math.cos(beta)) / 2
               + ghi * ALBEDO * (1 - math.cos(beta)) / 2)
        total += poa * DAYS[index]
    return total


def best_tilt(ghi_monthly, lat, aspect=0.0):
    """在 0–45° 内找年辐照最大的固定倾角。"""
    best, best_poa = 0, -1.0
    for tilt in range(0, 46):
        poa = plane_of_array(ghi_monthly, lat, tilt, aspect)
        if poa > best_poa:
            best, best_poa = tilt, poa
    return best


def _cache_path(lat, lon):
    return SOLAR_DIR / f"{round(lat * 2) / 2:.1f}_{round(lon * 2) / 2:.1f}.json"


def climatology(lat, lon):
    """取月均 GHI（kWh/m²/day）与气温；按 0.5° 网格缓存。"""
    path = _cache_path(lat, lon)
    if path.exists() and time.time() - path.stat().st_mtime < CACHE_TTL:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    try:
        response = httpx.get(NASA_URL, timeout=20, params={
            "parameters": "ALLSKY_SFC_SW_DWN,T2M",
            "community": "RE", "latitude": round(lat, 2), "longitude": round(lon, 2),
            "format": "JSON",
        })
        response.raise_for_status()
        parameter = response.json()["properties"]["parameter"]
        data = {
            "ghi": [float(parameter["ALLSKY_SFC_SW_DWN"][m]) for m in MONTHS],
            "temperature": [float(parameter["T2M"][m]) for m in MONTHS],
            "source": "NASA POWER",
        }
        path.write_text(json.dumps(data), encoding="utf-8")
        return data
    except (httpx.HTTPError, KeyError, ValueError, OSError) as error:
        LOGGER.warning("NASA POWER 查询失败：%s", error)
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        return {"ghi": [DEFAULT_GHI] * 12, "temperature": [16.0] * 12, "source": "default"}


def site_resource(lat, lon, tilt=None, aspect=0.0, pr=DEFAULT_PR):
    """返回该坐标的光伏资源与每 kWp 年发电量。"""
    data = climatology(lat, lon)
    ghi_monthly = data["ghi"]
    if tilt is None:
        tilt = best_tilt(ghi_monthly, lat, aspect)
    tilt = max(0, min(60, int(tilt)))
    aspect = max(-90, min(90, float(aspect)))
    pr = max(0.5, min(0.95, float(pr)))
    poa = plane_of_array(ghi_monthly, lat, tilt, aspect)
    return {
        "ghi_annual": round(sum(ghi_monthly) * 30.4, 0),
        "poa_annual": round(poa, 0),
        "tilt": tilt,
        "aspect": aspect,
        "pr": pr,
        "yield_kwh_per_kwp": round(poa * pr, 0),
        "temperature": round(sum(data["temperature"]) / 12, 1),
        "source": data["source"],
    }
