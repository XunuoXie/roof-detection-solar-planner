import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DASHSCOPE_API_KEY = os.getenv("DASHSCOPE_API_KEY", "")
VISION_MODEL = os.getenv("VISION_MODEL", "qwen-vl-max-latest")
AMAP_TILE_URL = os.getenv(
    "AMAP_TILE_URL",
    "https://webst0{s}.is.autonavi.com/appmaptile?style=6&x={x}&y={y}&z={z}",
)
AMAP_WEB_KEY = os.getenv("AMAP_WEB_KEY", "")
AMAP_SECURITY_CODE = os.getenv("AMAP_SECURITY_CODE", "")
IMAGERY_CACHE_TTL = max(0, int(os.getenv("IMAGERY_CACHE_TTL_SECONDS", "86400")))
ROOF_MODEL_PYTHON = os.getenv("ROOF_MODEL_PYTHON", "")
ROOF_MODEL_DEVICE = os.getenv("ROOF_MODEL_DEVICE", "cuda:0")
ROOF_MODEL_CHECKPOINT = os.getenv("ROOF_MODEL_CHECKPOINT", str(
    BASE_DIR.parent / "models" / "BONAI-LOFT-ROA-F1Score-64.31.pth"))
CACHE_DIR = BASE_DIR / "data" / "cache"
STATIC_DIR = BASE_DIR / "static"
# 行政区划线简化容差（度），约 55 m；市县一级首次请求时按此落盘
GEO_SIMPLIFY = float(os.getenv("GEO_SIMPLIFY", "0.0005"))
