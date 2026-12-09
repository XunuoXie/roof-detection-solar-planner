#!/usr/bin/env python3
"""按当前容差重建已缓存的下级行政区边界（省->市、市->区县）。

用法: python scripts/refresh_children_geo.py [--dry-run]
只处理 data/geo/children 下已存在的 adcode，不新增。
"""

import json
import sys
from pathlib import Path

import httpx
from shapely.geometry import mapping, shape
from shapely.validation import make_valid

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.config import GEO_SIMPLIFY  # noqa: E402

CHILDREN = BACKEND / "data" / "geo" / "children"


def rebuild(adcode):
    url = f"https://geo.datav.aliyun.com/areas_v3/bound/{adcode}_full.json"
    raw = httpx.get(url, timeout=30)
    raw.raise_for_status()
    features = []
    for feature in raw.json().get("features", []):
        if not feature.get("geometry"):
            continue
        try:
            geom = make_valid(shape(feature["geometry"])).simplify(
                GEO_SIMPLIFY, preserve_topology=True)
        except Exception:  # noqa: BLE001
            continue
        if geom.is_empty:
            continue
        point = geom.representative_point()
        props = feature.get("properties", {})
        features.append({
            "type": "Feature",
            "geometry": mapping(geom),
            "properties": {
                "name": props.get("name", ""),
                "adcode": str(props.get("adcode", "")),
                "label": [round(point.x, 4), round(point.y, 4)],
            },
        })
    return {"type": "FeatureCollection", "features": features}


def main():
    dry = "--dry-run" in sys.argv
    files = sorted(CHILDREN.glob("*.geojson"))
    if not files:
        print("没有已缓存的下级边界")
        return
    total_before = total_after = 0
    for path in files:
        adcode = path.stem
        try:
            data = rebuild(adcode)
        except Exception as error:  # noqa: BLE001
            print(f"{adcode} 跳过：{error}")
            continue
        blob = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        before = path.stat().st_size
        total_before += before
        total_after += len(blob.encode())
        print(f"{adcode}: {before / 1024:.0f} KB -> {len(blob.encode()) / 1024:.0f} KB "
              f"({len(data['features'])} 个单元)")
        if not dry:
            path.write_text(blob, encoding="utf-8")
    print(f"合计 {total_before / 1024:.0f} KB -> {total_after / 1024:.0f} KB"
          f"（容差 {GEO_SIMPLIFY}°）")


if __name__ == "__main__":
    main()
