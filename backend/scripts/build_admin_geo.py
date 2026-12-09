#!/usr/bin/env python3
"""把 DataV 全国/省级边界处理成前端用的轻量 GeoJSON（含省名标注点）。

用法: python scripts/build_admin_geo.py
输出: data/geo/china_admin.geojson
"""
import json

import shapely
from shapely.geometry import mapping, shape
from shapely.validation import make_valid

SRC_PROV = "data/geo/cn_provinces_raw.json"
SRC_CN = "data/geo/cn_100000.json"
OUT = "data/geo/china_admin.geojson"

SIMPLIFY = 0.002  # 度，约 220 m；再往下源数据本身也没有更多细节


def simplify(geom):
    g = make_valid(geom)
    if g.is_empty:
        return None
    g = g.simplify(SIMPLIFY, preserve_topology=True)
    if g.geom_type == "MultiPolygon":
        g = shapely.MultiPolygon([p for p in g.geoms
                                  if p.area > 0.001])
    return g if not g.is_empty else None


def main():
    prov = json.load(open(SRC_PROV))
    feats = []
    for f in prov["features"]:
        p = f["properties"]
        name = p.get("name") or ""
        if not name:
            continue
        g = simplify(shape(f["geometry"]))
        if g is None:
            continue
        pt = g.representative_point()
        feats.append({
            "type": "Feature",
            "geometry": mapping(g),
            "properties": {
                "name": name,
                "adcode": str(p.get("adcode", "")),
                "label": [round(pt.x, 3), round(pt.y, 3)],
            },
        })

    cn = json.load(open(SRC_CN))
    outline = shapely.union_all([
        make_valid(shape(f["geometry"])) for f in cn["features"]
        if f["geometry"]], axis=None)
    outline = outline.simplify(0.01, preserve_topology=True)

    out = {
        "type": "FeatureCollection",
        "features": feats,
        "outline": mapping(outline),
    }
    json.dump(out, open(OUT, "w"), ensure_ascii=False, separators=(",", ":"))
    print(f"{len(feats)} 个省/直辖市，文件 "
          f"{round(len(open(OUT,'rb').read())/1024)} KB")
    print("bounds", [round(x, 3) for x in outline.bounds])


if __name__ == "__main__":
    main()
