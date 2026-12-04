"""卫星影像：从高德栅格瓦片拼接（GCJ-02），不依赖 key。"""
import hashlib
import io
import math
import os
import tempfile
import time
from pathlib import Path

import httpx
from PIL import Image

from .config import AMAP_TILE_URL, CACHE_DIR, IMAGERY_CACHE_TTL
from .geo import wgs84_to_gcj02

TILE_DIR = CACHE_DIR / "tiles"
IMG_DIR = CACHE_DIR / "img"
TILE_DIR.mkdir(parents=True, exist_ok=True)
IMG_DIR.mkdir(parents=True, exist_ok=True)
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def _tile_xy(lng, lat, z):
    n = 2 ** z
    x = (lng + 180.0) / 360.0 * n
    rad = math.radians(lat)
    y = (1 - math.log(math.tan(rad) + 1 / math.cos(rad)) / math.pi) / 2 * n
    return x, y


def _read_cache(path):
    try:
        with path.open("rb") as cached:
            fresh = time.time() - os.fstat(cached.fileno()).st_mtime < IMAGERY_CACHE_TTL
            return cached.read(), fresh
    except FileNotFoundError:
        return None, False


def _write_cache(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temporary = Path(tmp.name)
        try:
            tmp.write(data)
            tmp.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def get_tile(client, z, x, y):
    path = TILE_DIR / str(z) / str(x) / f"{y}.png"
    cached, fresh = _read_cache(path)
    if cached and fresh:
        return cached, True
    for sub in (1, 2, 3, 4):
        url = AMAP_TILE_URL.format(s=sub, x=x, y=y, z=z)
        try:
            r = client.get(url, timeout=5,
                           headers={"User-Agent": UA, "Referer": "https://www.amap.com/"})
            if r.status_code == 200 and len(r.content) > 500:
                with Image.open(io.BytesIO(r.content)) as tile:
                    tile.load()
                _write_cache(path, r.content)
                return r.content, True
        except (httpx.HTTPError, OSError):
            continue
    return cached, False


def stitch(bbox, max_tiles=30):
    """Return JPEG bytes and whether the entire mosaic used fresh tiles."""
    w, s, e, n = bbox
    # 转 GCJ-02 再取瓦片，保证与高德底图对齐
    gw, gs = wgs84_to_gcj02(w, s)
    ge, gn = wgs84_to_gcj02(e, n)

    zoom = 18
    while zoom > 12:
        x0, y0 = _tile_xy(gw, gn, zoom)
        x1, y1 = _tile_xy(ge, gs, zoom)
        if (int(x1) - int(x0) + 1) * (int(y1) - int(y0) + 1) <= max_tiles:
            break
        zoom -= 1

    x0, y0 = int(_tile_xy(gw, gn, zoom)[0]), int(_tile_xy(gw, gn, zoom)[1])
    x1, y1 = int(_tile_xy(ge, gs, zoom)[0]), int(_tile_xy(ge, gs, zoom)[1])
    cols, rows = x1 - x0 + 1, y1 - y0 + 1

    canvas = Image.new("RGB", (cols * 256, rows * 256), (20, 24, 28))
    ok = 0
    fresh = True
    with httpx.Client(limits=httpx.Limits(max_connections=8)) as client:
        for j, ty in enumerate(range(y0, y1 + 1)):
            for i, tx in enumerate(range(x0, x1 + 1)):
                data, tile_fresh = get_tile(client, zoom, tx, ty)
                fresh = fresh and tile_fresh
                if not data:
                    continue
                try:
                    tile = Image.open(io.BytesIO(data)).convert("RGB")
                except Exception:
                    continue
                canvas.paste(tile, (i * 256, j * 256))
                ok += 1
    if ok == 0:
        raise RuntimeError("瓦片获取失败")

    buf = io.BytesIO()
    canvas.save(buf, "JPEG", quality=88)
    return buf.getvalue(), fresh and ok == cols * rows


def get_image(bbox):
    coords = ",".join(f"{x:.5f}" for x in bbox)
    path = IMG_DIR / (hashlib.md5(coords.encode()).hexdigest() + ".jpg")
    cached, fresh = _read_cache(path)
    if cached and fresh:
        return cached
    if not cached:
        legacy_key = hashlib.md5(("v" + coords).encode()).hexdigest()
        cached, _ = _read_cache(IMG_DIR / f"{legacy_key}.jpg")
    try:
        data, fresh = stitch(bbox)
    except RuntimeError:
        if cached:
            return cached
        raise
    if fresh:
        _write_cache(path, data)
        return data
    return cached or data
