"""Fetch georeferenced imagery and measure LOFT roof instances."""

import io
import json
import logging
import math
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore

import httpx
from PIL import Image
from shapely.geometry import GeometryCollection, MultiPolygon, Polygon, mapping
from shapely.ops import unary_union
from shapely.validation import make_valid

from . import imagery
from .config import ROOF_MODEL_CHECKPOINT, ROOF_MODEL_DEVICE, ROOF_MODEL_PYTHON
from .geo import gcj02_to_wgs84, ring_area_m2, wgs84_to_gcj02

LOGGER = logging.getLogger(__name__)
ZOOM = 18
MAX_TILES = 36
MAX_SIDE = 8
MIN_ROOF_M2 = 20
# 两栋识别结果只要有实际重叠就融合；1% 只是忽略贴边的一两个像素。
MERGE_OVERLAP = 0.01
RUNNER = Path(__file__).resolve().parents[2] / "models" / "roof_inference.py"
MODEL_SLOT = BoundedSemaphore()


class InvalidSelection(ValueError):
    pass


class RoofServiceError(RuntimeError):
    pass


def ready():
    return bool(ROOF_MODEL_PYTHON and Path(ROOF_MODEL_PYTHON).is_file()
                and Path(ROOF_MODEL_CHECKPOINT).is_file()
                and (RUNNER.parent / "BONAI" / "mmdet").is_dir())


def _tile_bounds(selection):
    if any(not (72 <= lng <= 138 and 0 <= lat <= 56) for lng, lat in selection.exterior.coords):
        raise InvalidSelection("圈选范围超出当前卫星影像覆盖")
    coords = [imagery._tile_xy(*wgs84_to_gcj02(lng, lat), ZOOM)
              for lng, lat in selection.exterior.coords]
    xs, ys = zip(*coords)
    x0, y0 = math.floor(min(xs)), math.floor(min(ys))
    x1, y1 = math.ceil(max(xs)), math.ceil(max(ys))
    width, height = x1 - x0, y1 - y0
    if max(width, height) > MAX_SIDE or width * height > MAX_TILES:
        raise InvalidSelection("圈选范围过大，请缩小到单个园区或街区后重试")
    return x0, y0, x1, y1


def _mosaic(bounds):
    x0, y0, x1, y1 = bounds
    positions = [(x, y) for y in range(y0, y1) for x in range(x0, x1)]
    canvas = Image.new("RGB", ((x1 - x0) * 256, (y1 - y0) * 256))
    with httpx.Client() as client, ThreadPoolExecutor(max_workers=8) as workers:
        def get(position):
            return imagery.get_tile(client, ZOOM, *position)[0]

        for (x, y), data in zip(positions, workers.map(get, positions)):
            if not data:
                raise RoofServiceError("卫星影像不完整，请稍后重试")
            try:
                with Image.open(io.BytesIO(data)) as tile:
                    if tile.size != (256, 256):
                        raise OSError("Unexpected tile dimensions")
                    canvas.paste(tile.convert("RGB"), ((x - x0) * 256, (y - y0) * 256))
            except OSError as error:
                raise RoofServiceError("卫星瓦片无法读取，请稍后重试") from error
    return canvas


def _pixel_to_wgs(x0, y0, px, py):
    world = 256 * 2**ZOOM
    lng = (x0 * 256 + px + 0.5) / world * 360 - 180
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y0 * 256 + py + 0.5) / world))))
    return gcj02_to_wgs84(lng, lat)


def polygons(geometry):
    if isinstance(geometry, Polygon) and not geometry.is_empty:
        yield geometry
    elif isinstance(geometry, (MultiPolygon, GeometryCollection)):
        for part in geometry.geoms:
            yield from polygons(part)


def area_m2(geometry):
    return sum(ring_area_m2(list(part.exterior.coords)) -
               sum(ring_area_m2(list(hole.coords)) for hole in part.interiors)
               for part in polygons(geometry))


def merge_overlaps(entries, threshold=MERGE_OVERLAP):
    """把交叠比例超过阈值的屋顶融合成一个。

    entries: [(geometry, area_m2, score), ...]，按 score 从高到低传入。
    返回同样结构的列表；交叠的两个合并为并集，面积按并集重算。
    """
    merged = []
    for geometry, area, score in entries:
        target = None
        for index, (other, other_area, other_score) in enumerate(merged):
            if not geometry.intersects(other):
                continue
            overlap = geometry.intersection(other).area
            smaller = min(geometry.area, other.area)
            if smaller > 0 and overlap > threshold * smaller:
                target = index
                break
        if target is None:
            merged.append((geometry, area, score))
        else:
            other, _, other_score = merged[target]
            combined = unary_union([other, geometry])
            merged[target] = (combined, area_m2(combined), max(score, other_score))
    return merged


def _features(instances, selection, origin):
    candidates = []
    for item in sorted(instances, key=lambda item: item["score"], reverse=True):
        parts = [make_valid(Polygon([_pixel_to_wgs(*origin, *point) for point in ring]))
                    for ring in item["rings"]]
        geometry = unary_union([part for polygon in parts for part in polygons(polygon)])
        clipped = unary_union(list(polygons(geometry.intersection(selection))))
        area = area_m2(clipped)
        if area < MIN_ROOF_M2:
            continue
        candidates.append((clipped, area, item["score"]))
    # 重叠的检测（同一屋顶跨推理块重复、或模型把一栋拆成几块）融合为一栋。
    accepted = merge_overlaps(candidates)
    features = [{"type": "Feature", "geometry": mapping(geometry), "properties": {
        "id": index, "area": round(area, 1), "height": None, "score": round(score, 3),
    }} for index, (geometry, area, score) in enumerate(accepted, 1)]
    return features, area_m2(unary_union([geometry for geometry, _, _ in accepted]))


def detect(selection):
    bounds = _tile_bounds(selection)
    if not ready():
        raise RoofServiceError("屋顶识别模型尚未配置")
    if not MODEL_SLOT.acquire(blocking=False):
        raise RoofServiceError("屋顶模型正在处理另一处区域，请稍后重试")
    try:
        image = _mosaic(bounds)
        with TemporaryDirectory(prefix="roof-inference-") as temp:
            source = Path(temp) / "image.png"
            result = Path(temp) / "roofs.json"
            image.save(source)
            try:
                subprocess.run([ROOF_MODEL_PYTHON, str(RUNNER), str(source), str(result),
                                ROOF_MODEL_CHECKPOINT, ROOF_MODEL_DEVICE],
                               check=True, capture_output=True, text=True, timeout=100)
                instances = json.loads(result.read_text(encoding="utf-8"))
            except (subprocess.SubprocessError, OSError, ValueError) as error:
                LOGGER.error("LOFT inference failed: %s", getattr(error, "stderr", None) or error)
                raise RoofServiceError("屋顶模型推理失败，请稍后重试") from error
        return _features(instances, selection, bounds[:2])
    finally:
        MODEL_SLOT.release()
