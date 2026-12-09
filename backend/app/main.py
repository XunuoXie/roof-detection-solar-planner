"""碳减排 H5 后端：区域分析、建筑轮廓、卫星影像与视觉理解。"""
import json
import math
import os
import re

import httpx
import shapely
from shapely.geometry import mapping, shape
from shapely.ops import unary_union
from shapely.validation import make_valid

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import analysis, imagery, resources, roofs, vision
from .config import (AMAP_SECURITY_CODE, AMAP_TILE_URL, AMAP_WEB_KEY, GEO_SIMPLIFY,
                     STATIC_DIR)
from .geo import polygon_ring, ring_area_m2

app = FastAPI(title="碳减排规划 H5", version="0.1")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.add_middleware(GZipMiddleware, minimum_size=1024)

GEO_DIR = STATIC_DIR.parent / "data" / "geo"

MAX_FEATURES = 4000


def _geometry(polygon):
    ring = polygon_ring(polygon)
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    return {"type": "Polygon", "coordinates": [ring]}, ring


@app.get("/api/health")
def health():
    return {"ok": True, "roofSource": "bonai-loft", "roofModelConfigured": roofs.ready()}


@app.get("/api/config")
def config():
    return {
        "amapTileUrl": AMAP_TILE_URL,
        "visionAvailable": bool(vision.DASHSCOPE_API_KEY),
        "amapWebKey": AMAP_WEB_KEY if AMAP_SECURITY_CODE else "",
        "chinaView": {"center": [35.5, 104.0], "zoom": 4},
        "cityView": {"center": [30.2741, 120.1551], "zoom": 15},
    }


def _detect_roofs(polygon):
    selection = _site_shape(polygon)
    try:
        features, roof_area = roofs.detect(selection)
    except roofs.InvalidSelection as error:
        raise HTTPException(400, str(error)) from error
    except roofs.RoofServiceError as error:
        raise HTTPException(503, str(error)) from error
    return selection, roofs.area_m2(selection), features, roof_area


def _solar_params(body):
    """可用率、倾角、朝向、系统效率，缺省走常用值。"""
    raw = body.get("params") or {}
    if not isinstance(raw, dict):
        raise HTTPException(400, "测算参数格式无效")
    try:
        usable = float(raw.get("usable_ratio", 0.55))
        pr = float(raw.get("pr", 0.78))
        aspect = float(raw.get("aspect", 0.0))
        tilt = raw.get("tilt")
        tilt = None if tilt in (None, "", "auto") else int(float(tilt))
    except (TypeError, ValueError):
        raise HTTPException(400, "测算参数无效") from None
    if not (0.2 <= usable <= 0.95) or not (0.5 <= pr <= 0.95) or not (-90 <= aspect <= 90):
        raise HTTPException(400, "测算参数超出范围")
    if tilt is not None and not (0 <= tilt <= 60):
        raise HTTPException(400, "倾角超出范围")
    return {"usable_ratio": usable, "pr": pr, "aspect": aspect, "tilt": tilt}


def _resource_for(selection, params):
    point = selection.centroid
    return resources.site_resource(point.y, point.x, params["tilt"],
                                   params["aspect"], params["pr"])


def _site_shape(polygon):
    try:
        geojson, _ = _geometry(polygon)
        selection = shape(geojson)
        if not selection.is_valid or selection.is_empty:
            raise ValueError("Invalid selection")
    except (ValueError, TypeError, IndexError, shapely.errors.GEOSException):
        raise HTTPException(400, "圈选边界无效，请检查顶点") from None
    return selection


def _roof_result(area, features, roof_area, params=None, resource=None, with_features=True):
    result = analysis.assess(area, {"count": len(features), "sum_area": roof_area,
                                    "height_known": 0, "shapes": {}, "classes": {}},
                             params, resource)
    result["roof_detection"] = {"model": "BONAI / LOFT", "imagery_zoom": roofs.ZOOM,
                                "min_area_m2": roofs.MIN_ROOF_M2}
    if with_features:
        result["features"] = {"type": "FeatureCollection", "features": features[:MAX_FEATURES]}
        result["features_truncated"] = len(features) > MAX_FEATURES
    return result


@app.post("/api/site/analyze")
def analyze(body: dict):
    polygon = body.get("polygon")
    if not polygon:
        raise HTTPException(400, "缺少 polygon")
    params = _solar_params(body)
    selection, area, features, roof_area = _detect_roofs(polygon)
    resource = _resource_for(selection, params)
    return _roof_result(area, features, roof_area, params, resource,
                        body.get("with_features", True))


@app.post("/api/site/roof-edits")
def roof_edits(body: dict):
    selection = _site_shape(body.get("polygon"))
    items = body.get("features")
    if not isinstance(items, list) or len(items) > MAX_FEATURES:
        raise HTTPException(400, "屋顶列表无效或数量超限")
    features, geometries, ids = [], [], set()
    for index, item in enumerate(items, 1):
        try:
            geometry = shape(item["geometry"])
            props = item["properties"]
            roof_id = props["id"]
            if (geometry.geom_type not in {"Polygon", "MultiPolygon"} or not geometry.is_valid
                    or geometry.is_empty or geometry.has_z or type(roof_id) is not int
                    or roof_id in ids or not isinstance(props, dict)):
                raise ValueError
            clipped = unary_union(list(roofs.polygons(geometry.intersection(selection))))
            area = roofs.area_m2(clipped)
            if not math.isfinite(area) or area < 0.1:
                raise ValueError
        except (KeyError, ValueError, TypeError, AttributeError, IndexError, shapely.errors.GEOSException):
            raise HTTPException(400, f"第 {index} 个屋顶边界无效，请检查顶点交叉或是否在圈选范围内") from None
        ids.add(roof_id)
        source = props.get("source")
        if source not in ("manual", "edited"):
            source = "model"
        score = props.get("score")
        score = score if source == "model" and type(score) in (float, int) and 0 <= score <= 1 else None
        features.append({"type": "Feature", "geometry": mapping(clipped), "properties": {
            "id": roof_id, "area": round(area, 1), "height": None, "score": score, "source": source,
        }})
        geometries.append(clipped)
    params = _solar_params(body)
    resource = _resource_for(selection, params)
    result = _roof_result(roofs.area_m2(selection), features,
                          roofs.area_m2(unary_union(geometries)), params, resource)
    result["roof_detection"]["manually_reviewed"] = True
    return result


@app.post("/api/site/roof-merge")
def roof_merge(body: dict):
    """把选中的两个屋顶合并成一个轮廓（取并集），前端再按新的屋顶列表重算。"""
    selection = _site_shape(body.get("polygon"))
    items = body.get("features")
    if not isinstance(items, list) or len(items) != 2:
        raise HTTPException(400, "合并需要恰好两个屋顶")
    geometries = []
    for item in items:
        try:
            geometry = shape(item["geometry"])
            if (geometry.geom_type not in {"Polygon", "MultiPolygon"}
                    or not geometry.is_valid or geometry.is_empty or geometry.has_z):
                raise ValueError
        except (KeyError, ValueError, TypeError, AttributeError, shapely.errors.GEOSException):
            raise HTTPException(400, "屋顶边界无效，无法合并") from None
        geometries.append(geometry)
    merged = unary_union([make_valid(geometry) for geometry in geometries])
    clipped = unary_union(list(roofs.polygons(merged.intersection(selection))))
    area = roofs.area_m2(clipped)
    if not math.isfinite(area) or area < 0.1:
        raise HTTPException(400, "合并后的屋顶无效")
    ids = [item.get("properties", {}).get("id") for item in items]
    roof_id = min([value for value in ids if type(value) is int], default=0)
    return {"feature": {"type": "Feature", "geometry": mapping(clipped), "properties": {
        "id": roof_id, "area": round(area, 1), "height": None, "score": None, "source": "edited",
    }}}


@app.get("/api/site/buildings")
def buildings(polygon: str = Query(...), limit: int = 2000):
    try:
        selection = json.loads(polygon)
    except ValueError as error:
        raise HTTPException(400, "圈选边界格式无效") from error
    limit = max(1, min(limit, MAX_FEATURES))
    _, _, features, _ = _detect_roofs(selection)
    return {"type": "FeatureCollection", "features": features[:limit]}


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
                g = make_valid(shape(f["geometry"])).simplify(GEO_SIMPLIFY, preserve_topology=True)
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
