"""把城市建筑 shapefile 切成 0.02° 的 GeoJSON 瓦片，输出两档细节。

每块瓦片同时生成：
  {tx}_{ty}.json       完整轮廓（缩放 >= 14 用）
  {tx}_{ty}.low.json   只留大屋面和高层、坐标 4 位（缩放 < 14 用）

用法: python tile_city.py <shp前缀> <输出目录> <城市名>
"""
import json
import math
import os
import sys
from collections import defaultdict

import shapefile
from pyproj import CRS, Transformer

pre, outdir, city = sys.argv[1], sys.argv[2], sys.argv[3]
STEP = 0.02

crs = CRS.from_wkt(open(pre + ".prj").read())
to_wgs = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)

os.makedirs(outdir, exist_ok=True)

full = defaultdict(list)
low = defaultdict(list)


def ring_area_m2(ring, lat0):
    mx = 111320 * math.cos(math.radians(lat0))
    my = 110540
    s = 0.0
    for i in range(len(ring) - 1):
        x1, y1 = ring[i][0] * mx, ring[i][1] * my
        x2, y2 = ring[i + 1][0] * mx, ring[i + 1][1] * my
        s += x1 * y2 - x2 * y1
    return abs(s) / 2


reader = shapefile.Reader(pre)
n = low_n = 0
for sh in reader.iterShapes():
    pts = sh.points
    if len(pts) < 3:
        continue
    z = getattr(sh, "z", None)
    h = round(min(z), 1) if z else None
    if not h or h <= 0:
        continue

    ends = list(sh.parts) + [len(pts)]
    rings = []
    for i in range(len(ends) - 1):
        seg = pts[ends[i]:ends[i + 1]]
        if len(seg) < 3:
            continue
        lngs, lats = to_wgs.transform([p[0] for p in seg], [p[1] for p in seg])
        r = [[round(a, 5), round(b, 5)] for a, b in zip(lngs, lats)]
        q = [r[0]]
        for p in r[1:]:
            if p != q[-1]:
                q.append(p)
        if q[0] != q[-1]:
            q.append(q[0])
        if len(q) >= 4:
            rings.append(q)
    if not rings:
        continue

    outer = rings[0]
    cx = sum(p[0] for p in outer) / len(outer)
    cy = sum(p[1] for p in outer) / len(outer)
    tx, ty = int(math.floor(cx / STEP)), int(math.floor(cy / STEP))

    full[(tx, ty)].append({"type": "Feature", "properties": {"h": h},
                           "geometry": {"type": "Polygon", "coordinates": rings}})
    n += 1

    if ring_area_m2(outer, cy) >= 500 or h >= 36:
        lr = [[[round(p[0], 4), round(p[1], 4)] for p in ring] for ring in rings]
        low[(tx, ty)].append({"type": "Feature", "properties": {"h": h},
                              "geometry": {"type": "Polygon", "coordinates": lr}})
        low_n += 1

total_full = total_low = 0
sizes_full = []
for (tx, ty), feats in full.items():
    doc = json.dumps({"type": "FeatureCollection", "features": feats},
                     separators=(",", ":"))
    open(os.path.join(outdir, f"{tx}_{ty}.json"), "w").write(doc)
    total_full += len(doc)
    sizes_full.append(len(doc))

    lf = low.get((tx, ty), [])
    if lf:
        ldoc = json.dumps({"type": "FeatureCollection", "features": lf},
                          separators=(",", ":"))
        open(os.path.join(outdir, f"{tx}_{ty}.low.json"), "w").write(ldoc)
        total_low += len(ldoc)

keys = list(full.keys())
meta = {
    "city": city, "step": STEP, "count": n, "low_count": low_n,
    "tiles": len(full),
    "tx": [min(k[0] for k in keys), max(k[0] for k in keys)],
    "ty": [min(k[1] for k in keys), max(k[1] for k in keys)],
}
json.dump(meta, open(os.path.join(outdir, "index.json"), "w"), ensure_ascii=False)

sizes_full.sort()
print(f"{city}: {n} 栋 -> {len(full)} 块；简化档 {low_n} 栋")
print(f"完整 {total_full/1e6:.1f} MB，简化 {total_low/1e6:.1f} MB")
print(f"单块中位 {sizes_full[len(sizes_full)//2]/1024:.0f} KB，最大 {sizes_full[-1]/1024:.0f} KB")
print("tile range:", meta["tx"], meta["ty"])
