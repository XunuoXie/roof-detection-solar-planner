"""End-to-end roof-area check against published landmark dimensions.

Usage:
    python accuracy_check.py NAME W S E N

Runs the exact backend pipeline (tile mosaic -> gcj->wgs -> LOFT -> clip ->
spherical area) and also prints pixel-space extents so the result can be
compared with published building dimensions.
"""

import math
import sys
from pathlib import Path

from shapely.geometry import Polygon

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app import roofs  # noqa: E402
from app.geo import gcj02_to_wgs84, wgs84_to_gcj02  # noqa: E402


def rings(geom):
    coords = geom["coordinates"]
    if geom["type"] == "Polygon":
        return coords
    return [ring for part in coords for ring in part]


def gsd(lat):
    """Web-mercator ground sampling distance, metres per pixel, zoom 18."""
    return 156543.03392 * math.cos(math.radians(lat)) / 2 ** roofs.ZOOM


def main():
    name = sys.argv[1]
    w, s, e, n = map(float, sys.argv[2:6])
    selection = Polygon([[w, s], [e, s], [e, n], [w, n], [w, s]])

    x0, y0, x1, y1 = roofs._tile_bounds(selection)
    width_px, height_px = (x1 - x0) * 256, (y1 - y0) * 256
    mid_lat = (s + n) / 2
    print(f"[{name}] tiles x{x0}..{x1} y{y0}..{y1}  mosaic {width_px}x{height_px}px")
    print(f"[{name}] GSD {gsd(mid_lat):.4f} m/px at lat {mid_lat:.4f}")
    print(f"[{name}] mosaic ground size {width_px * gsd(mid_lat):.1f} x "
          f"{height_px * gsd(mid_lat):.1f} m")

    image = roofs._mosaic((x0, y0, x1, y1))
    out = ROOT / "models" / "accuracy"
    out.mkdir(exist_ok=True)
    image.save(out / f"{name}-mosaic.png")
    print(f"[{name}] mosaic saved -> {out / (name + '-mosaic.png')}")

    features, total = roofs.detect(selection)
    overlay = image.copy()
    from PIL import ImageDraw
    draw = ImageDraw.Draw(overlay)
    world = 256 * 2 ** roofs.ZOOM
    for f in features:
        for ring in rings(f["geometry"]):
            pts = []
            for lng, lat in ring:
                gx, gy = wgs84_to_gcj02(lng, lat)
                px = (gx + 180.0) / 360.0 * world - x0 * 256
                py = (1 - math.log(math.tan(math.radians(gy)) + 1 / math.cos(math.radians(gy)))
                      / math.pi) / 2 * world - y0 * 256
                pts.append((px, py))
            if len(pts) >= 2:
                draw.line(pts + [pts[0]], fill=(255, 40, 40), width=3)
    overlay.save(out / f"{name}-detect.png")
    print(f"[{name}] features {len(features)}  total roof area {total:.1f} m2")
    g = gsd(mid_lat)
    for f in features:
        geom = f["geometry"]
        xs = [p[0] for ring in rings(geom) for p in ring]
        ys = [p[1] for ring in rings(geom) for p in ring]
        dx = (max(xs) - min(xs)) * 111320 * math.cos(math.radians(mid_lat))
        dy = (max(ys) - min(ys)) * 110574
        print(f"  id={f['properties']['id']:>2} area={f['properties']['area']:>8.1f} m2 "
              f"score={f['properties']['score']:.2f} extent={dx:.1f}x{dy:.1f} m")
    print(f"[{name}] selection area {roofs.area_m2(selection):.1f} m2")


if __name__ == "__main__":
    main()
