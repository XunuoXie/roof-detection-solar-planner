"""Compare model roof polygons with OpenStreetMap building footprints.

Usage:
    python osm_accuracy.py NAME W S E N

Fetches OSM building ways for the bbox, runs the backend roof pipeline on the
same area, and reports per-building and aggregate area agreement.
"""

import json
import math
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import httpx
from shapely.geometry import Polygon, box
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app import roofs  # noqa: E402
from app.geo import ring_area_m2  # noqa: E402

OVERPASS = "https://overpass-api.de/api/interpreter"


def osm_buildings(w, s, e, n):
    query = f'[out:json][timeout:60];way["building"]({s},{w},{n},{e});out geom;'
    data = urllib.parse.urlencode({"data": query}).encode()
    request = urllib.request.Request(
        OVERPASS, data=data,
        headers={"User-Agent": "guotu-roof-check/0.1", "Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(request, timeout=90) as response:
        payload = json.load(response)
    buildings = []
    for way in payload.get("elements", []):
        geometry = way.get("geometry") or []
        if len(geometry) < 4:
            continue
        ring = [[p["lon"], p["lat"]] for p in geometry]
        area = ring_area_m2(ring)
        if area < 30:
            continue
        tags = way.get("tags", {})
        buildings.append({
            "id": way["id"], "ring": ring, "area": area,
            "kind": tags.get("building", "yes"),
            "name": tags.get("name", ""),
        })
    return buildings


def main():
    name = sys.argv[1]
    w, s, e, n = map(float, sys.argv[2:6])
    selection = box(w, s, e, n)

    buildings = osm_buildings(w, s, e, n)
    osm_total = sum(b["area"] for b in buildings)
    print(f"[{name}] OSM buildings: {len(buildings)}  total {osm_total:.0f} m2")

    features, model_total = roofs.detect(selection)
    print(f"[{name}] model roofs: {len(features)}  total {model_total:.0f} m2")
    print(f"[{name}] aggregate model/OSM = {model_total / osm_total:.3f}")

    model_geoms = []
    from shapely.geometry import shape as to_shape
    for f in features:
        try:
            model_geoms.append(to_shape(f["geometry"]))
        except Exception:
            pass
    union = unary_union(model_geoms) if model_geoms else Polygon()

    rows = []
    for b in buildings:
        poly = Polygon(b["ring"])
        if not poly.is_valid:
            poly = poly.buffer(0)
        if poly.is_empty:
            continue
        inter = poly.intersection(union).area / poly.area  # degree-space ratio
        rows.append((b["area"], inter, b["kind"], b["name"]))
    rows.sort()

    ratios = [r for a, r, _, _ in rows if a >= 200]
    ratios.sort()
    if ratios:
        def pct(p):
            return ratios[min(len(ratios) - 1, int(p * len(ratios)))]
        print(f"[{name}] per-building coverage (model area / OSM area), n={len(ratios)} "
              f"area>=200m2")
        print(f"  p10 {pct(.1):.2f}  p25 {pct(.25):.2f}  median {pct(.5):.2f}  "
              f"p75 {pct(.75):.2f}  p90 {pct(.9):.2f}")
        inside = sum(1 for r in ratios if 0.8 <= r <= 1.2) / len(ratios)
        print(f"  within +/-20%: {inside * 100:.0f}%   over-covered >1.2: "
              f"{sum(1 for r in ratios if r > 1.2) / len(ratios) * 100:.0f}%"
              f"   missed <0.2: {sum(1 for r in ratios if r < 0.2) / len(ratios) * 100:.0f}%")

    out = ROOT / "models" / "accuracy" / f"{name}-osm.json"
    out.write_text(json.dumps({
        "bbox": [w, s, e, n], "osm_total": osm_total, "model_total": model_total,
        "rows": [{"osm_area": round(a, 1), "coverage": round(r, 3), "kind": k, "name": nm}
                 for a, r, k, nm in rows],
    }, ensure_ascii=False, indent=1))
    print(f"[{name}] detail -> {out}")

    big = [(a, r, k, nm) for a, r, k, nm in rows if a >= 1000]
    print(f"[{name}] largest {min(6, len(big))} buildings:")
    for a, r, k, nm in big[-6:]:
        print(f"  {a:8.0f} m2  coverage {r:.2f}  {k} {nm}")


if __name__ == "__main__":
    main()
