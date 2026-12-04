"""碳减排 H5 后端：区域分析、建筑轮廓、卫星影像与视觉理解。"""
import json
import os
import re

import httpx
import shapely
from shapely.geometry import mapping, shape
from shapely.validation import make_valid

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import analysis, imagery, vision
from .config import AMAP_SECURITY_CODE, AMAP_TILE_URL, AMAP_WEB_KEY, BUILDINGS_TABLE, STATIC_DIR
from .db import get_conn, init_pool
from .geo import polygon_ring, ring_area_m2

app = FastAPI(title="碳减排规划 H5", version="0.1")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.add_middleware(GZipMiddleware, minimum_size=1024)

GEO_DIR = STATIC_DIR.parent / "data" / "geo"

MAX_AREA_M2 = 100_000_000      # 100 km²，超过则提示缩小范围
MAX_FEATURES = 4000

STATS_SQL = f"""
WITH site AS (SELECT ST_SetSRID(ST_GeomFromGeoJSON(%(geojson)s), 4326) AS g),
b AS (
  SELECT roof_shape, "class", height,
         ST_Area(geom::geography) AS a
  FROM {BUILDINGS_TABLE}, site
  WHERE geom && site.g AND ST_Intersects(geom, site.g)
)
SELECT count(*) AS n, coalesce(sum(a), 0) AS sum_area,
       avg(height) AS avg_h, count(height) AS h_n
FROM b
"""

DIST_SQL = f"""
WITH site AS (SELECT ST_SetSRID(ST_GeomFromGeoJSON(%(geojson)s), 4326) AS g),
b AS (
  SELECT roof_shape, "class", ST_Area(geom::geography) AS a
  FROM {BUILDINGS_TABLE}, site
  WHERE geom && site.g AND ST_Intersects(geom, site.g)
)
SELECT coalesce(roof_shape, '') AS shape, coalesce("class", '') AS klass,
       sum(a) AS area, count(*) AS n
FROM b GROUP BY 1, 2 ORDER BY area DESC
"""

FEATURES_SQL = f"""
WITH site AS (SELECT ST_SetSRID(ST_GeomFromGeoJSON(%(geojson)s), 4326) AS g)
SELECT id, height,
       round(ST_Area(geom::geography)::numeric, 1) AS area,
       ST_AsGeoJSON(ST_SimplifyPreserveTopology(geom, 0.00003)) AS gj
FROM {BUILDINGS_TABLE}, site
WHERE geom && site.g AND ST_Intersects(geom, site.g)
ORDER BY area DESC
LIMIT %(limit)s
"""


def _geometry(polygon):
    ring = polygon_ring(polygon)
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    return {"type": "Polygon", "coordinates": [ring]}, ring


@app.on_event("startup")
def _startup():
    init_pool()


@app.get("/api/health")
def health():
    return {"ok": True, "table": BUILDINGS_TABLE}


@app.get("/api/config")
def config():
    return {
        "amapTileUrl": AMAP_TILE_URL,
        "visionAvailable": bool(vision.DASHSCOPE_API_KEY),
        "amapWebKey": AMAP_WEB_KEY if AMAP_SECURITY_CODE else "",
        "chinaView": {"center": [35.5, 104.0], "zoom": 4},
        "cityView": {"center": [30.2741, 120.1551], "zoom": 15},
    }


def _stats(geojson):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(STATS_SQL, {"geojson": json.dumps(geojson)})
        n, sum_area, avg_h, h_n = cur.fetchone()
        cur.execute(DIST_SQL, {"geojson": json.dumps(geojson)})
        rows = cur.fetchall()
    shapes, classes = {}, {}
    for shape, klass, area, _n in rows:
        area = float(area or 0)
        if shape:
            shapes[shape] = shapes.get(shape, 0) + area
        elif klass:
            classes[klass] = classes.get(klass, 0) + area
    return {
        "count": n,
        "sum_area": float(sum_area or 0),
        "avg_h": float(avg_h) if avg_h else None,
        "height_known": int(h_n or 0),
        "shapes": shapes,
        "classes": classes,
    }


@app.post("/api/site/analyze")
def analyze(body: dict):
    polygon = body.get("polygon")
    if not polygon:
        raise HTTPException(400, "缺少 polygon")
    try:
        geojson, ring = _geometry(polygon)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    area = ring_area_m2(ring)
    if area <= 0:
        raise HTTPException(400, "多边形无效")
    if area > MAX_AREA_M2:
        raise HTTPException(400, f"范围过大（{area / 1e6:.1f} km²），请缩小到 100 km² 以内")

    st = _stats(geojson)
    result = analysis.assess(area, st)

    feature_count = min(st["count"], MAX_FEATURES)
    if body.get("with_features", True):
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute(FEATURES_SQL, {
                "geojson": json.dumps(geojson), "limit": feature_count})
            feats = [{
                "type": "Feature",
                "geometry": json.loads(gj),
                "properties": {"id": bid, "height": h, "area": a},
            } for bid, h, a, gj in cur.fetchall()]
        result["features"] = {"type": "FeatureCollection", "features": feats}
        result["features_truncated"] = st["count"] > MAX_FEATURES

    return result


@app.get("/api/site/buildings")
def buildings(polygon: str = Query(...), limit: int = 2000):
    geojson, _ = _geometry(json.loads(polygon))
    limit = max(1, min(limit, MAX_FEATURES))
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(FEATURES_SQL, {"geojson": json.dumps(geojson), "limit": limit})
        feats = [{
            "type": "Feature",
            "geometry": json.loads(gj),
            "properties": {"id": bid, "height": h, "area": a},
        } for bid, h, a, gj in cur.fetchall()]
    return {"type": "FeatureCollection", "features": feats}


@app.get("/api/geo/china")
def china_admin():
    """省界 + 国界轮廓 + 省名标注点（已简化，压缩后约 150 KB）。"""
    path = GEO_DIR / "china_admin.geojson"
    if not path.exists():
        raise HTTPException(404, "行政区数据未生成，先跑 scripts/build_admin_geo.py")
    return FileResponse(path, media_type="application/json",
                        headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/geo/children/{adcode}")
def geo_children(adcode: str):
    """按需取某一级的下一级行政区边界（省->市，市->区县），结果落盘缓存。"""
    if not adcode.isdigit() or len(adcode) != 6:
        raise HTTPException(400, "adcode 应为 6 位数字")
    cache = GEO_DIR / "children"
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / f"{adcode}.geojson"
    if not path.exists():
        url = f"https://geo.datav.aliyun.com/areas_v3/bound/{adcode}_full.json"
        try:
            r = httpx.get(url, timeout=30)
            r.raise_for_status()
            raw = r.json()
        except Exception as e:  # noqa: BLE001
            raise HTTPException(503, f"行政区数据获取失败：{e}") from e
        feats = []
        for f in raw.get("features", []):
            if not f.get("geometry"):
                continue
            try:
                g = make_valid(shape(f["geometry"])).simplify(0.004, True)
            except Exception:  # noqa: BLE001
                continue
            if g.is_empty:
                continue
            pt = g.representative_point()
            p = f.get("properties", {})
            feats.append({
                "type": "Feature",
                "geometry": mapping(g),
                "properties": {
                    "name": p.get("name", ""),
                    "adcode": str(p.get("adcode", "")),
                    "label": [round(pt.x, 4), round(pt.y, 4)],
                },
            })
        path.write_text(json.dumps(
            {"type": "FeatureCollection", "features": feats},
            ensure_ascii=False, separators=(",", ":")))
    return FileResponse(path, media_type="application/json",
                        headers={"Cache-Control": "public, max-age=86400"})


@app.get("/AMapService/{service:path}")
def amap_service(service: str, request: Request):
    if service not in {"v3/place/text", "v3/config/district"}:
        raise HTTPException(404)
    if not AMAP_WEB_KEY or not AMAP_SECURITY_CODE:
        raise HTTPException(503, "高德搜索未配置")

    callback = request.query_params.get("callback")
    if callback and not re.fullmatch(r"[a-zA-Z_$][\w$]{0,100}", callback, re.ASCII):
        raise HTTPException(400, "无效回调")
    params = dict(request.query_params)
    params.pop("callback", None)
    params.update(key=AMAP_WEB_KEY, jscode=AMAP_SECURITY_CODE, output="JSON")
    try:
        response = httpx.get(f"https://restapi.amap.com/{service}", params=params, timeout=8)
        response.raise_for_status()
        data = response.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "高德查询暂时不可用") from None
    if callback:
        return Response(f"{callback}({json.dumps(data, ensure_ascii=True)});",
                        media_type="application/javascript")
    return JSONResponse(data)


@app.get("/api/tiles/{z}/{x}/{y}.png")
def tile(z: int, x: int, y: int):
    """地图底图瓦片代理（高德卫星，GCJ-02）。前端把所有坐标转成 GCJ 再绘制。"""
    if not 0 <= z <= 22 or not (0 <= x < 2**z and 0 <= y < 2**z):
        raise HTTPException(404, "tile unavailable")
    with httpx.Client() as client:
        data, fresh = imagery.get_tile(client, z, x, y)
    if not data:
        raise HTTPException(502, "tile unavailable")
    media_type = "image/jpeg" if data.startswith(b"\xff\xd8") else "image/png"
    return Response(data, media_type=media_type,
                    headers={"Cache-Control": "public, max-age=300" if fresh else "no-store"})


@app.get("/api/imagery")
def get_imagery(bbox: str = Query(..., description="w,s,e,n（WGS-84）")):
    try:
        w, s, e, n = [float(x) for x in bbox.split(",")]
    except ValueError:
        raise HTTPException(400, "bbox 格式应为 w,s,e,n") from None
    try:
        data = imagery.get_image((w, s, e, n))
    except RuntimeError as e:
        raise HTTPException(502, str(e)) from e
    return Response(data, media_type="image/jpeg")


@app.post("/api/site/vision")
def site_vision(body: dict):
    polygon = body.get("polygon")
    if polygon:
        geojson, ring = _geometry(polygon)
        lngs = [p[0] for p in ring]
        lats = [p[1] for p in ring]
        pad_x = (max(lngs) - min(lngs)) * 0.08
        pad_y = (max(lats) - min(lats)) * 0.08
        bbox = (min(lngs) - pad_x, min(lats) - pad_y,
                max(lngs) + pad_x, max(lats) + pad_y)
        area_ha = ring_area_m2(ring) / 10000
    elif body.get("bbox"):
        bbox = tuple(float(x) for x in body["bbox"])
        area_ha = 0.0
    else:
        raise HTTPException(400, "需要 polygon 或 bbox")

    try:
        image = imagery.get_image(bbox)
    except RuntimeError as e:
        raise HTTPException(502, f"影像获取失败：{e}") from e

    result = vision.analyze(image, area_ha)
    result["image_url"] = f"/api/imagery?bbox={','.join(str(round(x, 5)) for x in bbox)}"
    return result


# 静态 H5（放在 API 之后注册，避免遮挡 /api）
app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8090,
                reload=os.getenv("RELOAD") == "1")
