"""Scan cached zoom-18 tile neighborhoods and export diverse roof previews."""

import json
import math
from pathlib import Path

import cv2
import numpy as np

from loft_trial import load_model


TILE_ROOT = Path(__file__).resolve().parents[1] / "backend/data/cache/tiles/18"
CHECKPOINT = Path(__file__).with_name("BONAI-LOFT-ROA-F1Score-64.31.pth")
OUTPUT = Path(__file__).with_name("park-previews")
ZOOM = 18
THRESHOLD = 0.4


def gcj_to_wgs(lng, lat):
    a, ee = 6378245.0, 0.00669342162296594323

    def transform_lat(x, y):
        r = -100 + 2*x + 3*y + 0.2*y*y + 0.1*x*y + 0.2*math.sqrt(abs(x))
        r += (20*math.sin(6*x*math.pi) + 20*math.sin(2*x*math.pi))*2/3
        r += (20*math.sin(y*math.pi) + 40*math.sin(y/3*math.pi))*2/3
        r += (160*math.sin(y/12*math.pi) + 320*math.sin(y*math.pi/30))*2/3
        return r

    def transform_lng(x, y):
        r = 300 + x + 2*y + 0.1*x*x + 0.1*x*y + 0.1*math.sqrt(abs(x))
        r += (20*math.sin(6*x*math.pi) + 20*math.sin(2*x*math.pi))*2/3
        r += (20*math.sin(x*math.pi) + 40*math.sin(x/3*math.pi))*2/3
        r += (150*math.sin(x/12*math.pi) + 300*math.sin(x/30*math.pi))*2/3
        return r

    def forward(lon, la):
        if not (72.004 <= lon <= 137.8347 and 0.8293 <= la <= 55.8271):
            return lon, la
        dl, dg = transform_lat(lon-105, la-35), transform_lng(lon-105, la-35)
        rad = la / 180 * math.pi
        magic = 1 - ee * math.sin(rad)**2
        root = math.sqrt(magic)
        dl = dl*180 / ((a*(1-ee)/(magic*root))*math.pi)
        dg = dg*180 / ((a/root*math.cos(rad))*math.pi)
        return lon+dg, la+dl

    wlng, wlat = lng, lat
    for _ in range(3):
        glng, glat = forward(wlng, wlat)
        wlng += lng - glng
        wlat += lat - glat
    return [wlng, wlat]


def connected_coverage(tiles):
    unseen, components = set(tiles), []
    while unseen:
        start = unseen.pop()
        queue, component = [start], [start]
        while queue:
            x, y = queue.pop()
            for neighbor in ((x+1, y), (x-1, y), (x, y+1), (x, y-1)):
                if neighbor in unseen:
                    unseen.remove(neighbor)
                    queue.append(neighbor)
                    component.append(neighbor)
        if len(component) >= 16:
            components.append(component)
    return components


def candidate_origins(tiles):
    origins = set()
    for component in connected_coverage(tiles):
        xs = [p[0] for p in component]
        ys = [p[1] for p in component]
        minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
        stepx = max(4, (maxx-minx-3)//2 or 4)
        stepy = max(4, (maxy-miny-3)//2 or 4)
        xx = sorted(set([minx, max(minx, maxx-3), *range(minx, maxx-2, stepx)]))
        yy = sorted(set([miny, max(miny, maxy-3), *range(miny, maxy-2, stepy)]))
        for x in xx:
            for y in yy:
                if all((x+i, y+j) in tiles for i in range(4) for j in range(4)):
                    origins.add((x, y))
    origins.add((218668, 107947))
    return sorted(p for p in origins if 107750 <= p[1] <= 108050)


def assemble(origin, tiles):
    x, y = origin
    image = np.zeros((1024, 1024, 3), np.uint8)
    for row in range(4):
        for col in range(4):
            tile = cv2.imread(str(tiles[x+col, y+row]))
            if tile is None:
                raise RuntimeError(f"Unreadable tile: {x+col}/{y+row}")
            image[row*256:(row+1)*256, col*256:(col+1)*256] = tile
    return image


def wgs_from_pixel(x, y, px, py):
    world = 256 * 2**ZOOM
    gx, gy = x*256 + int(px), y*256 + int(py)
    lng = gx/world*360 - 180
    lat = math.degrees(math.atan(math.sinh(math.pi*(1-2*gy/world))))
    return gcj_to_wgs(lng, lat)


def export_record(rank, record):
    number = rank + 1
    folder = OUTPUT / f"candidate-{number:02d}"
    folder.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(folder / "source.png"), record["image"])
    overlay = record["image"].copy()
    features = []
    for score, area, mask in record["instances"]:
        overlay[mask.astype(bool)] = (80, 210, 50)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        polys = []
        for contour in contours:
            pts = contour.reshape(-1, 2)
            if len(pts) < 3:
                continue
            ring = [wgs_from_pixel(record["x"], record["y"], px, py) for px, py in pts]
            ring.append(ring[0])
            polys.append([ring])
        if polys:
            geom = ({"type": "Polygon", "coordinates": polys[0]} if len(polys) == 1
                    else {"type": "MultiPolygon", "coordinates": polys})
            features.append({"type": "Feature", "properties": {"score": score,
                             "mask_area_px": area}, "geometry": geom})
    preview = cv2.addWeighted(record["image"], 0.62, overlay, 0.38, 0)
    for _, _, mask in record["instances"]:
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(preview, contours, -1, (40, 255, 80), 1)
    cv2.imwrite(str(folder / "overlay.png"), preview)
    (folder / "roof-polygons.geojson").write_text(json.dumps(
        {"type": "FeatureCollection", "features": features}, indent=2) + "\n")
    x, y = record["x"], record["y"]
    nw, se = wgs_from_pixel(x, y, 0, 0), wgs_from_pixel(x, y, 1024, 1024)
    metadata = {"candidate": number, "tile_origin": [x, y], "zoom": ZOOM,
                "wgs84_bbox": [nw[0], se[1], se[0], nw[1]], "threshold": THRESHOLD,
                "detections": len(record["instances"]), "large_roofs_ge_2500px": record["large_n"],
                "large_roof_mask_area_px": record["large_area"], "ranking_score": record["rank"]}
    (folder / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    return metadata


def main():
    tiles = {}
    for path in TILE_ROOT.glob("*/*.png"):
        try:
            tiles[int(path.parent.name), int(path.stem)] = path
        except ValueError:
            continue
    starts = candidate_origins(tiles)
    print(f"Scanning {len(starts)} candidate patches", flush=True)
    model = load_model(CHECKPOINT, "cuda:0")
    from mmdet.apis import inference_detector

    records = []
    for index, (x, y) in enumerate(starts, 1):
        image = assemble((x, y), tiles)
        bbox, masks = inference_detector(model, image)[:2]
        instances = [(float(box[4]), int(np.asarray(mask, dtype=np.uint8).sum()),
                      np.asarray(mask, dtype=np.uint8))
                     for box, mask in zip(bbox[0], masks[0]) if box[4] >= THRESHOLD]
        large = [(s, a, m) for s, a, m in instances if a >= 2500]
        records.append({"x": x, "y": y, "image": image, "instances": instances,
                        "large_n": len(large), "large_area": sum(a for _, a, _ in large),
                        "rank": sum(a for _, a, _ in large) + 2500*len(large)})
        if index % 5 == 0:
            print(f"{index}/{len(starts)} scanned", flush=True)

    records.sort(key=lambda r: (r["rank"], r["large_n"], len(r["instances"])), reverse=True)
    chosen = []
    for record in records:
        if record["large_n"] < 2:
            continue
        if any(abs(record["x"]-item["x"]) < 8 and abs(record["y"]-item["y"]) < 8
               for item in chosen):
            continue
        chosen.append(record)
        if len(chosen) == 6:
            break
    OUTPUT.mkdir(parents=True, exist_ok=True)
    index = [export_record(i, item) for i, item in enumerate(chosen)]
    (OUTPUT / "index.json").write_text(json.dumps(index, indent=2) + "\n")
    print(json.dumps(index, indent=2))


if __name__ == "__main__":
    main()
