/* 三维城市（MapLibre GL JS）
 *
 * 建筑数据按 0.05° 切成瓦片放在 /data/hz-tiles/，只按视野取用。
 * 瓦片坐标是 WGS-84，卫星底图是 GCJ-02，所以：
 *   取瓦片时把视野框 GCJ → WGS，载入后再把每栋楼 WGS → GCJ。
 */

const TILE_DIR = "/data/hz/";
const STEP = 0.02;
const MAX_TILES_LOW = 140;
const MAX_TILES_FULL = 60;
const FULL_LOD_ZOOM = 14;
const tileRange = { tx: [5978, 6034], ty: [1490, 1526] };
const HOME = { center: [120.1671, 30.2726], zoom: 14.6, pitch: 55, bearing: -22 };
// 限制在主城范围：低缩放时少加载一多半瓦片，帧率更稳
const BOUNDS = [[120.05, 30.10], [120.38, 30.42]];

/* ---------- 坐标转换 ---------- */
const A_ = 6378245.0, EE = 0.00669342162296594323;
const outOfChina = (lng, lat) => !(lng > 72.004 && lng < 137.8347 && lat > 0.8293 && lat < 55.8271);
function tLat(x, y) {
  let r = -100 + 2 * x + 3 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * Math.sqrt(Math.abs(x));
  r += (20 * Math.sin(6 * x * Math.PI) + 20 * Math.sin(2 * x * Math.PI)) * 2 / 3;
  r += (20 * Math.sin(y * Math.PI) + 40 * Math.sin(y / 3 * Math.PI)) * 2 / 3;
  r += (160 * Math.sin(y / 12 * Math.PI) + 320 * Math.sin(y * Math.PI / 30)) * 2 / 3;
  return r;
}
function tLng(x, y) {
  let r = 300 + x + 2 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * Math.sqrt(Math.abs(x));
  r += (20 * Math.sin(6 * x * Math.PI) + 20 * Math.sin(2 * x * Math.PI)) * 2 / 3;
  r += (20 * Math.sin(x * Math.PI) + 40 * Math.sin(x / 3 * Math.PI)) * 2 / 3;
  r += (150 * Math.sin(x / 12 * Math.PI) + 300 * Math.sin(x / 30 * Math.PI)) * 2 / 3;
  return r;
}
function toGcj(lng, lat) {
  if (outOfChina(lng, lat)) return [lng, lat];
  let dLat = tLat(lng - 105, lat - 35), dLng = tLng(lng - 105, lat - 35);
  const rad = lat / 180 * Math.PI;
  let magic = Math.sin(rad); magic = 1 - EE * magic * magic;
  const sq = Math.sqrt(magic);
  dLat = dLat * 180 / ((A_ * (1 - EE)) / (magic * sq) * Math.PI);
  dLng = dLng * 180 / (A_ / sq * Math.cos(rad) * Math.PI);
  return [lng + dLng, lat + dLat];
}
function toWgs(lng, lat) {
  let w = [lng, lat];
  for (let i = 0; i < 3; i++) {
    const g = toGcj(w[0], w[1]);
    w = [w[0] + (lng - g[0]), w[1] + (lat - g[1])];
  }
  return w;
}

/* ---------- 地图 ---------- */
const map = new maplibregl.Map({
  container: "map",
  center: HOME.center,
  zoom: HOME.zoom,
  pitch: HOME.pitch,
  bearing: HOME.bearing,
  minZoom: 12,
  maxZoom: 18,
  maxPitch: 72,
  maxBounds: BOUNDS,
  attributionControl: false,
  dragPan: false,       // 左键交给自定义环绕，右键自己实现平移
  dragRotate: false,
  style: {
    version: 8,
    sources: {
      sat: {
        type: "raster",
        tiles: ["/api/tiles/{z}/{x}/{y}.png"],
        tileSize: 256,
        maxzoom: 18,
      },
    },
    layers: [
      { id: "bg", type: "background", paint: { "background-color": "#0d1512" } },
      { id: "sat", type: "raster", source: "sat", paint: { "raster-opacity": 0.9 } },
    ],
    light: {
      anchor: "viewport",
      color: "#ffffff",
      intensity: 0.45,
      position: [1.2, 210, 35],
    },
  },
});

const EMPTY = { type: "FeatureCollection", features: [] };
const tiles = {
  cache: new Map(),      // key -> {features, fetched}
  visible: new Set(),    // 当前需要显示的 key
  loading: false,
  lod: "low",
};

/* ---------- 瓦片装载 ---------- */
function tileKey(lod, tx, ty) { return `${lod}|${tx}_${ty}`; }

async function fetchTile(lod, tx, ty) {
  const key = tileKey(lod, tx, ty);
  if (tiles.cache.has(key)) return tiles.cache.get(key);
  const url = `${TILE_DIR}${tx}_${ty}${lod === "low" ? ".low" : ""}.json`;
  let features = [];
  try {
    const res = await fetch(url);
    if (res.ok) {
      const data = await res.json();
      features = data.features || [];
      // WGS-84 -> GCJ-02，与卫星底图对齐
      for (const f of features) {
        for (const ring of f.geometry.coordinates) {
          for (const p of ring) {
            const [lng, lat] = toGcj(p[0], p[1]);
            p[0] = lng; p[1] = lat;
          }
        }
      }
    }
  } catch (e) {
    features = [];
  }
  const entry = { features };
  tiles.cache.set(key, entry);
  if (tiles.cache.size > 220) {
    const first = tiles.cache.keys().next().value;
    tiles.cache.delete(first);
  }
  return entry;
}

function wantedTiles(cap) {
  const b = map.getBounds();
  const sw = toWgs(b.getWest(), b.getSouth());
  const ne = toWgs(b.getEast(), b.getNorth());
  const span = Math.max(4, Math.floor(Math.sqrt(cap)) + 2);
  let tx0 = Math.floor(sw[0] / STEP) - 1, tx1 = Math.floor(ne[0] / STEP) + 1;
  let ty0 = Math.floor(sw[1] / STEP) - 1, ty1 = Math.floor(ne[1] / STEP) + 1;
  if (tx1 - tx0 > span) { const c = Math.round((tx0 + tx1) / 2); tx0 = c - (span >> 1); tx1 = c + (span >> 1); }
  if (ty1 - ty0 > span) { const c = Math.round((ty0 + ty1) / 2); ty0 = c - (span >> 1); ty1 = c + (span >> 1); }

  // 收进城市实际有数据的范围
  tx0 = Math.max(tx0, tileRange.tx[0]); tx1 = Math.min(tx1, tileRange.tx[1]);
  ty0 = Math.max(ty0, tileRange.ty[0]); ty1 = Math.min(ty1, tileRange.ty[1]);

  const list = [];
  for (let tx = tx0; tx <= tx1; tx++) {
    for (let ty = ty0; ty <= ty1; ty++) list.push([tx, ty]);
  }
  return list;
}

function rebuildSource() {
  const feats = [];
  for (const key of tiles.visible) {
    const entry = tiles.cache.get(key);
    if (entry) for (const f of entry.features) feats.push(f);
  }
  const src = map.getSource("bld");
  if (src) src.setData({ type: "FeatureCollection", features: feats });
  document.getElementById("subtitle").textContent =
    `杭州 · 当前视野 ${feats.length.toLocaleString("zh-CN")} 栋 · 演示数据`;
  return feats.length;
}

let syncing = false;
let syncPending = false;

async function syncTiles() {
  if (!map.getSource("bld")) return;
  if (syncing) { syncPending = true; return; }
  syncing = true;
  try {
    const lod = map.getZoom() >= FULL_LOD_ZOOM ? "full" : "low";
    if (lod !== tiles.lod) { tiles.lod = lod; tiles.visible.clear(); }

    const cap = lod === "low" ? MAX_TILES_LOW : MAX_TILES_FULL;
    const list = wantedTiles(cap);
    const keys = list.map(([tx, ty]) => tileKey(lod, tx, ty));
    const same = keys.length === tiles.visible.size &&
      keys.every((k) => tiles.visible.has(k));
    if (same) return;

    tiles.visible = new Set(keys);
    rebuildSource();                       // 先把缓存里有的画出来

    const pending = list.filter(([tx, ty]) => !tiles.cache.has(tileKey(lod, tx, ty)));
    const step = Math.max(6, Math.ceil(pending.length / 8));
    for (let i = 0; i < pending.length; i += step) {
      await Promise.all(pending.slice(i, i + step).map(([tx, ty]) => fetchTile(lod, tx, ty)));
      rebuildSource();
    }
  } finally {
    syncing = false;
    if (syncPending) { syncPending = false; syncTiles(); }
  }
}

/* ---------- 交互：左键环绕 · 右键平移 · 滚轮缩放 ---------- */
// 手感对齐 three.js OrbitControls / Google Earth：
// 拖动改变视角而不改变相机中心，平移单独交给右键。
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const activePointers = new Set();
let drag = null;

function bindOrbit() {
  const el = map.getCanvas();
  el.style.cursor = "grab";
  el.addEventListener("contextmenu", (e) => e.preventDefault());

  el.addEventListener("pointerdown", (e) => {
    activePointers.add(e.pointerId);
    if (drag || (e.button !== 0 && e.button !== 2)) return;
    e.preventDefault();
    drag = { id: e.pointerId, button: e.button, x: e.clientX, y: e.clientY };
    try { el.setPointerCapture(e.pointerId); } catch (_) {}
    el.style.cursor = e.button === 2 ? "move" : "grabbing";
    setSpin(false);
  });

  el.addEventListener("pointermove", (e) => {
    if (!drag || drag.id !== e.pointerId) return;
    if (activePointers.size > 1) return;          // 双指交给原生捏合缩放
    const dx = e.clientX - drag.x;
    const dy = e.clientY - drag.y;
    if (!dx && !dy) return;
    drag.x = e.clientX;
    drag.y = e.clientY;

    if (drag.button === 0) {
      // 绕中心环绕：横向改方位角，纵向改俯仰
      map.jumpTo({
        bearing: map.getBearing() - dx * 0.28,
        pitch: clamp(map.getPitch() - dy * 0.26, 8, 70),
      });
    } else {
      map.panBy([-dx, -dy], { animate: false });
    }
  });

  const end = (e) => {
    activePointers.delete(e.pointerId);
    if (!drag || drag.id !== e.pointerId) return;
    drag = null;
    el.style.cursor = "grab";
  };
  el.addEventListener("pointerup", end);
  el.addEventListener("pointercancel", end);
}

/* ---------- 自动旋转（默认关闭） ---------- */
let spin = false;
let lastTs = 0;
function tick(ts) {
  const dt = lastTs ? Math.min(ts - lastTs, 64) : 16;
  lastTs = ts;
  if (spin && !drag) map.setBearing(map.getBearing() + dt * 0.006);
  requestAnimationFrame(tick);
}

function setSpin(on) {
  spin = on;
  const btn = document.getElementById("btn-spin");
  btn.classList.toggle("on", on);
  btn.setAttribute("aria-pressed", String(on));
}

/* ---------- 启动 ---------- */
map.on("load", async () => {
  map.addSource("bld", { type: "geojson", data: EMPTY });
  map.addLayer({
    id: "bld",
    type: "fill-extrusion",
    source: "bld",
    paint: {
      "fill-extrusion-color": ["step", ["get", "h"],
        "#e8f4ee", 6.5,
        "#b7dfd0", 12.5,
        "#86c9b2", 18.5,
        "#4fa98d", 36.5,
        "#2c856b", 72.5,
        "#f0a13c"],
      "fill-extrusion-height": ["get", "h"],
      "fill-extrusion-base": 0,
      "fill-extrusion-opacity": 1,
      "fill-extrusion-vertical-gradient": true,
    },
  });

  await syncTiles();
  bindOrbit();
  document.getElementById("loading").hidden = true;
  requestAnimationFrame(tick);
});

let syncTimer = 0;
map.on("moveend", () => {
  clearTimeout(syncTimer);
  syncTimer = setTimeout(syncTiles, 220);
});

document.getElementById("btn-spin").onclick = () => setSpin(!spin);
document.getElementById("btn-reset").onclick = () => {
  map.flyTo({
    center: HOME.center, zoom: HOME.zoom,
    pitch: HOME.pitch, bearing: HOME.bearing, duration: 1200,
  });
  setSpin(true);
};
