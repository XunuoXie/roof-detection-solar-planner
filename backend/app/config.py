import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DB_DSN = os.getenv(
    "DATABASE_URL",
    "postgresql://user:password@10.61.190.8:5433/landuse",
)
# SQLAlchemy 风格的 URL 也接受
if DB_DSN.startswith("postgresql+psycopg2://"):
    DB_DSN = DB_DSN.replace("postgresql+psycopg2://", "postgresql://", 1)

BUILDINGS_TABLE = os.getenv("BUILDINGS_TABLE", "buildings_hz")
DASHSCOPE_API_KEY = os.getenv("DASHSCOPE_API_KEY", "")
VISION_MODEL = os.getenv("VISION_MODEL", "qwen-vl-max-latest")
AMAP_TILE_URL = os.getenv(
    "AMAP_TILE_URL",
    "https://webst0{s}.is.autonavi.com/appmaptile?style=6&x={x}&y={y}&z={z}",
)
AMAP_WEB_KEY = os.getenv("AMAP_WEB_KEY", "")
AMAP_SECURITY_CODE = os.getenv("AMAP_SECURITY_CODE", "")
IMAGERY_CACHE_TTL = max(0, int(os.getenv("IMAGERY_CACHE_TTL_SECONDS", "86400")))
CACHE_DIR = BASE_DIR / "data" / "cache"
STATIC_DIR = BASE_DIR / "static"
