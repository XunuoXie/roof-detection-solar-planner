/* 街区碳账本 —— 移动端 H5
 * 底图是高德卫星瓦片（GCJ-02），建筑轮廓是 WGS-84，
 * 因此：地图上一切都用 GCJ 坐标显示，发给后端前转回 WGS。
 */
const API = "";
const CENTER = [30.2741, 120.1551]; // 西湖，GCJ

/* ---------- 坐标转换 ---------- */
const A = 6378245.0, EE = 0.00669342162296594323;
function outOfChina(lng, lat) {
  return !(lng > 72.004 && lng < 137.8347 && lat > 0.8293 && lat < 55.8271);
}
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
  dLat = dLat * 180 / ((A * (1 - EE)) / (magic * sq) * Math.PI);
  dLng = dLng * 180 / (A / sq * Math.cos(rad) * Math.PI);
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
const CHINA_VIEW = { center: [35.5, 104.0], zoom: 4 };
const CITY_VIEW = { center: CENTER, zoom: 15 };
const GONGSHU_VIEW = { center: [30.3283, 120.1487], zoom: 14 };
const SATELLITE_TILE_ZOOM = 18;
const MAX_MAP_ZOOM = 21;

const map = L.map("map", { zoomControl: false, attributionControl: true })
  .setView(GONGSHU_VIEW.center, GONGSHU_VIEW.zoom);
L.control.zoom({ position: "topright" }).addTo(map);
L.tileLayer(API + "/api/tiles/{z}/{x}/{y}.png?v=2", {
  maxNativeZoom: SATELLITE_TILE_ZOOM,
  maxZoom: MAX_MAP_ZOOM,
  attribution: "© 高德地图",
}).addTo(map);

// 按输入能力（而非设备名）调整手势：触摸设备关掉双击缩放，避免与双指缩放争手势
if (window.matchMedia("(pointer: coarse)").matches) {
  map.doubleClickZoom.disable();
}

/* ---------- 行政区参考层（国/省/市/区县） ---------- */
const admin = {
  outline: null, provinces: null, labels: null, loaded: false,
  provFeatures: [],
  city: { adcode: null, lines: null, labels: null, features: [] },
  district: { adcode: null, lines: null, labels: null, features: [] },
};
const childCache = new Map();

async function loadAdmin() {
  if (admin.loaded) return;
  admin.loaded = true;
  try {
    const data = await (await fetch(API + "/api/geo/china")).json();
    admin.provFeatures = data.features;
    admin.outline = L.geoJSON(
      { type: "Feature", geometry: data.outline },
      { style: { color: "#ffffff", weight: 2, opacity: 0.9, fill: false },
        interactive: false });
    admin.provinces = L.geoJSON(
      { type: "FeatureCollection", features: data.features },
      { style: { color: "#ffffff", weight: 0.9, opacity: 0.5, fill: false },
        interactive: false });
    admin.labels = L.layerGroup(data.features.map((f) => {
      const [lng, lat] = f.properties.label;
      const isMuni = ["110000", "120000", "310000", "500000",
        "810000", "820000"].includes(f.properties.adcode);
      return L.marker([lat, lng], {
        icon: L.divIcon({
          className: "prov-label" + (isMuni ? " city" : ""),
          html: f.properties.name,
          iconSize: [64, 14],
        }),
        interactive: false,
        keyboard: false,
      });
    }));
    updateAdminVisibility();
    scheduleSub();
  } catch (e) {
    admin.loaded = false;
  }
}

function toggleLayer(layer, on) {
  if (!layer) return;
  const has = map.hasLayer(layer);
  if (on && !has) layer.addTo(map);
  if (!on && has) map.removeLayer(layer);
}

function updateAdminVisibility() {
  const z = map.getZoom();
  toggleLayer(admin.outline, z <= 10);
  toggleLayer(admin.provinces, z <= 8);
  toggleLayer(admin.labels, z >= 4 && z <= 8);
  admin.labels && declutter();
}

/* 点是否落在某个要素内（忽略洞，够用） */
function pointInFeature(feature, latlng) {
  const g = feature.geometry;
  if (!g) return false;
  const polys = [];
  (function collect(geom) {
    if (!geom) return;
    if (geom.type === "Polygon") polys.push(geom.coordinates);
    else if (geom.type === "MultiPolygon") polys.push(...geom.coordinates);
    else if (geom.type === "GeometryCollection") geom.geometries.forEach(collect);
  })(g);
  const x = latlng.lng, y = latlng.lat;
  for (const poly of polys) {
    const ring = poly[0];
    let inside = false;
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const xi = ring[i][0], yi = ring[i][1];
      const xj = ring[j][0], yj = ring[j][1];
      if ((yi > y) !== (yj > y) &&
          x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
    }
    if (inside) return true;
  }
  return false;
}

function findByPoint(features, latlng) {
  for (const f of features || []) if (pointInFeature(f, latlng)) return f;
  return null;
}

async function ensureChildren(adcode) {
  if (!adcode) return { features: [] };
  if (!childCache.has(adcode)) {
    childCache.set(adcode, fetch(API + "/api/geo/children/" + adcode)
      .then((r) => (r.ok ? r.json() : { features: [] }))
      .catch(() => ({ features: [] })));
  }
  return childCache.get(adcode);
}

function makeSubLayer(data, kind, adcode) {
  const css = kind === "city" ? "" : " district";
  const lines = L.geoJSON(data, {
    style: {
      color: "#ffffff",
      weight: kind === "city" ? 1.3 : 1,
      opacity: kind === "city" ? 0.55 : 0.42,
      fill: false,
    },
    interactive: false,
  });
  const labels = L.layerGroup(data.features.map((f) => {
    const [lng, lat] = f.properties.label;
    return L.marker([lat, lng], {
      icon: L.divIcon({
        className: "prov-label" + css,
        html: f.properties.name,
        iconSize: [72, 14],
      }),
      interactive: false,
      keyboard: false,
    });
  }));
  return { adcode, lines, labels, features: data.features };
}

function showSub(kind, adcode, data) {
  const slot = admin[kind];
  if (slot.adcode === adcode && slot.lines) {
    toggleLayer(slot.lines, true);
    toggleLayer(slot.labels, true);
    return;
  }
  clearSub(kind);
  const built = makeSubLayer(data, kind, adcode);
  Object.assign(slot, built);
  slot.lines.addTo(map);
  slot.labels.addTo(map);
}

function clearSub(kind) {
  const slot = admin[kind];
  if (slot.lines && map.hasLayer(slot.lines)) map.removeLayer(slot.lines);
  if (slot.labels && map.hasLayer(slot.labels)) map.removeLayer(slot.labels);
  slot.adcode = null;
  slot.lines = null;
  slot.labels = null;
  slot.features = [];
}

let subTimer = null;
function scheduleSub() {
  clearTimeout(subTimer);
  subTimer = setTimeout(updateSubLayers, 220);
}

/* 按缩放级别切换：省(<=8) / 市(8~12) / 区县(>=12) */
async function updateSubLayers() {
  const z = map.getZoom();
  const center = map.getCenter();
  if (z < 8) { clearSub("city"); clearSub("district"); return; }
  if (!admin.provFeatures.length) {          // 省级数据还没到，稍后再试
    clearTimeout(subTimer);
    subTimer = setTimeout(updateSubLayers, 600);
    return;
  }

  const prov = findByPoint(admin.provFeatures, center);
  if (!prov) { clearSub("city"); clearSub("district"); return; }
  const cities = await ensureChildren(prov.properties.adcode);

  if (z < 12) {
    showSub("city", prov.properties.adcode, cities);
    clearSub("district");
  } else {
    showSub("city", prov.properties.adcode, cities);
    const city = findByPoint(cities.features, center);
    if (!city) { clearSub("district"); return; }
    const districts = await ensureChildren(city.properties.adcode);
    showSub("district", city.properties.adcode, districts);
  }
  declutter();
}

/* 名称避让：按层级优先级贪心去重 */
function declutter() {
  const groups = [];
  if (admin.labels && map.hasLayer(admin.labels)) groups.push(admin.labels);
  if (admin.city.labels && map.hasLayer(admin.city.labels)) groups.push(admin.city.labels);
  if (admin.district.labels && map.hasLayer(admin.district.labels)) groups.push(admin.district.labels);

  const boxes = [];
  const marks = [];
  groups.forEach((g) => g.getLayers().forEach((m) => {
    const p = map.latLngToContainerPoint(m.getLatLng());
    const w = (m.options.icon.options.html || "").length * 12 + 8;
    marks.push({ m, x: p.x, y: p.y, w, h: 16 });
  }));

  marks.forEach((k) => {
    const box = { x1: k.x - k.w / 2, x2: k.x + k.w / 2, y1: k.y - k.h / 2, y2: k.y + k.h / 2 };
    const hit = boxes.some((b) => !(box.x2 < b.x1 || box.x1 > b.x2 ||
                                    box.y2 < b.y1 || box.y1 > b.y2));
    if (hit) k.m.setOpacity(0);
    else { k.m.setOpacity(1); boxes.push(box); }
  });
}

/* ---------- 比例尺提示 ---------- */
function metersPerPixel() {
  return 156543.03392 * Math.cos(map.getCenter().lat * Math.PI / 180)
    / Math.pow(2, map.getZoom());
}
function fmtDist(m) {
  if (m >= 10000) return fmt(m / 1000) + " 公里";
  if (m >= 1000) return fmt(m / 1000, 1) + " 公里";
  return fmt(m) + " 米";
}
function updateScaleHint() {
  const z = map.getZoom();
  const width = metersPerPixel() * map.getSize().x;
  const box = $("scale-hint");
  let text, cls = "";
  if (z <= 6) {
    text = `视野约 ${fmtDist(width)} · 全国视角，放大到街区级再框选`;
    cls = "warn";
  } else if (z <= 10) {
    text = `视野约 ${fmtDist(width)} · 继续放大到城市街区`;
    cls = "warn";
  } else if (z <= 13) {
    text = `视野约 ${fmtDist(width)} · 可以框选一个园区或片区`;
  } else if (z <= 17) {
    text = `视野约 ${fmtDist(width)} · 当前比例尺最适合框选（1~20 公顷）`;
    cls = "ok";
  } else {
    text = `视野约 ${fmtDist(width)} · 已很近，框选时注意盖住整栋建筑`;
    cls = "warn";
  }
  $("scale-text").textContent = text;
  box.className = "scale-hint" + (cls ? " " + cls : "");
}

/* ---------- 状态 ---------- */
const state = {
  drawing: false,
  points: [],
  polyline: null,
  ringLayer: null,
  vertexMarkers: [],
  buildingLayer: null,
  sitePolygonWgs: null,
  result: null,
  vision: null,
};

const $ = (id) => document.getElementById(id);
const SELECTION_STYLE = { color: "#fff", weight: 2, dashArray: "6 5", fill: false, interactive: false };
const fmt = (n, d = 0) => (n === null || n === undefined || isNaN(n))
  ? "—" : Number(n).toLocaleString("zh-CN", { maximumFractionDigits: d });

/* ---------- 绘制 ---------- */
function startDraw() {
  if (roofEdit) return;
  clearRoof();
  if (map.getZoom() < 13) {
    toast("先放大地图到街区级，圈得太大会算不准");
  }
  resetDraw();
  state.drawing = true;
  state.points = [];
  $("btn-draw").hidden = true;
  $("btn-demo").hidden = true;
  $("btn-add-roof").hidden = true;
  $("btn-finish").hidden = false;
  $("btn-cancel").hidden = false;
  $("draw-hint").hidden = false;
  $("hint-text").textContent = "点击地图添加顶点（至少 3 个）";
  $("sheet").classList.remove("expanded");
}
function cancelDraw() {
  resetDraw();
  $("btn-draw").hidden = false;
  $("btn-demo").hidden = false;
  $("btn-finish").hidden = true;
  $("btn-cancel").hidden = true;
  $("draw-hint").hidden = true;
}
function resetDraw() {
  state.drawing = false;
  if (state.polyline) { map.removeLayer(state.polyline); state.polyline = null; }
  state.vertexMarkers.forEach((m) => map.removeLayer(m));
  state.vertexMarkers = [];
  state.points = [];
  if (state.ringLayer) { map.removeLayer(state.ringLayer); state.ringLayer = null; }
  if (state.buildingLayer) { map.removeLayer(state.buildingLayer); state.buildingLayer = null; }
}
function addPoint(latlng) {
  state.points.push(latlng);
  const marker = L.marker(latlng, {
    icon: L.divIcon({ className: "", html: '<div class="vertex-dot"></div>', iconSize: [12, 12] }),
    interactive: false,
  }).addTo(map);
  state.vertexMarkers.push(marker);
  if (state.polyline) map.removeLayer(state.polyline);
  state.polyline = L.polyline(state.points, {
    color: "#0f7b5f", weight: 3, dashArray: "5 5",
  }).addTo(map);
  $("hint-text").textContent = state.points.length < 3
    ? `已选 ${state.points.length} 个点，至少 3 个`
    : `已选 ${state.points.length} 个点，点“完成分析”`;
}

map.on("click", (e) => {
  if (roofEdit) {
    if (!roofEdit.feature) {
      roofEdit.parts[0][0].push([e.latlng.lat, e.latlng.lng]);
      refreshRoofDraft();
    }
    return;
  }
  if (!state.drawing) {
    if (roof.poly) clearRoof();
    return;
  }
  addPoint(e.latlng);
});

/* ---------- 分析 ---------- */
async function finishDraw() {
  if (state.points.length < 3) {
    toast("至少需要 3 个顶点");
    return;
  }
  const gcj = state.points.map((p) => [p.lng, p.lat]);
  gcj.push(gcj[0]);
  const wgs = gcj.map(([lng, lat]) => toWgs(lng, lat));
  state.sitePolygonWgs = wgs;
  cancelDraw();
  if (state.ringLayer) map.removeLayer(state.ringLayer);
  state.ringLayer = L.polygon(gcj.map(([lng, lat]) => [lat, lng]), SELECTION_STYLE).addTo(map);
  map.fitBounds(state.ringLayer.getBounds(), { padding: [24, 24] });
  await runAnalyze();
}

async function runAnalyze() {
  state.vision = null;
  state.result = null;
  $("btn-add-roof").hidden = true;
  showLoading("正在识别卫星影像中的屋顶…");
  try {
    const body = {
      polygon: { type: "Polygon", coordinates: [state.sitePolygonWgs] },
      with_features: true,
    };
    const r = await fetch(API + "/api/site/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!r.ok) throw new Error((await r.json()).detail || `HTTP ${r.status}`);
    state.result = await r.json();
    displayRoofResult();
    pushHistory();
    showSheet();
    $("sheet").classList.add("expanded");
  } catch (e) {
    toast(e.message || "分析失败");
  } finally {
    hideLoading();
  }
}

/* ---------- 建筑渲染 ---------- */
function wgsRingToGcj(coords) {
  const line = coords.map(([lng, lat]) => {
    const g = toGcj(lng, lat);
    return [g[1], g[0]];
  });
  return line;
}
function drawBuildings(fc) {
  clearRoof();
  if (state.buildingLayer) map.removeLayer(state.buildingLayer);
  if (!fc || !fc.features.length) return;
  const layer = L.layerGroup();
  fc.features.forEach((f) => {
    const area = f.properties.area || 0;
    const parts = f.geometry.type === "Polygon" ? [f.geometry.coordinates] : f.geometry.coordinates;
    const color = area > 3000 ? "#c2410c" : area > 800 ? "#0f7b5f" : "#4d8f7b";
    const poly = L.polygon(parts.map((part) => part.map(wgsRingToGcj)), {
      color, weight: 2, fillColor: color, fillOpacity: 0.42,
    });
    poly.on("click", (e) => {
      if (roofEdit) return;
      L.DomEvent.stopPropagation(e);
      selectBuilding(poly, f);
    });
    layer.addLayer(poly);
  });
  layer.addTo(map);
  state.buildingLayer = layer;
}

/* ---------- 单栋屋顶锁定 + 光伏板阵示意 ---------- */
// 组件尺寸与 analysis.py 的 550W 假设保持一致
const PV = { w: 2.278, h: 1.134, rowGap: 0.02, margin: 0.6, watt: 550 };
const M_PER_DEG = 111320;
const roof = { poly: null, feature: null, panels: null, style: null };

/** 外环最长边的方向角（作为板阵主方向） */
function longestEdgeAngle(pts) {
  let ang = 0, best = 0;
  for (let i = 0; i < pts.length - 1; i++) {
    const dx = pts[i + 1][0] - pts[i][0];
    const dy = pts[i + 1][1] - pts[i][1];
    const len = dx * dx + dy * dy;
    if (len > best) { best = len; ang = Math.atan2(dy, dx); }
  }
  return ang;
}

function pointInRing(x, y, ring) {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const xi = ring[i][0], yi = ring[i][1];
    const xj = ring[j][0], yj = ring[j][1];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

/** 在屋顶多边形内排布光伏板，返回板阵多边形（[lat,lng]）与统计 */
function layoutPvPanels(ringGcj, holes = []) {
  const n = ringGcj.length;
  const oLat = ringGcj.reduce((s, p) => s + p[0], 0) / n;
  const oLng = ringGcj.reduce((s, p) => s + p[1], 0) / n;
  const mx = M_PER_DEG * Math.cos((oLat * Math.PI) / 180);

  // 以质心为原点的局部米制平面
  const ringM = ringGcj.map(([lat, lng]) => [(lng - oLng) * mx, (lat - oLat) * M_PER_DEG]);
  // 主方向对齐 x 轴（板长边沿建筑最长边）
  const ang = longestEdgeAngle(ringM);
  const c = Math.cos(ang), s = Math.sin(ang);
  const toRot = ([x, y]) => [x * c + y * s, -x * s + y * c];
  const toWorld = ([x, y]) => [x * c - y * s, x * s + y * c];
  const rotRing = ringM.map(toRot);
  const rotHoles = holes.map((hole) => hole.map(([lat, lng]) =>
    toRot([(lng - oLng) * mx, (lat - oLat) * M_PER_DEG])));
  const onRoof = (x, y) => pointInRing(x, y, rotRing) &&
    !rotHoles.some((hole) => pointInRing(x, y, hole));
  const xs = rotRing.map((p) => p[0]);
  const ys = rotRing.map((p) => p[1]);
  const minX = Math.min(...xs), maxX = Math.max(...xs);
  const minY = Math.min(...ys), maxY = Math.max(...ys);

  // 逐块测试四角是否都在屋顶内，同行连续通过的块合并为一条
  const segs = [];
  let count = 0;
  for (let y = minY + PV.margin; y + PV.h <= maxY - PV.margin; y += PV.h + PV.rowGap) {
    let start = null, end = null;
    for (let x = minX + PV.margin; x + PV.w <= maxX - PV.margin; x += PV.w) {
      const fit = onRoof(x + PV.w / 2, y + PV.h / 2) && onRoof(x, y)
        && onRoof(x + PV.w, y) && onRoof(x, y + PV.h) && onRoof(x + PV.w, y + PV.h)
        && !rotHoles.some((hole) => hole.some(([hx, hy]) =>
          hx >= x && hx <= x + PV.w && hy >= y && hy <= y + PV.h));
      if (fit) {
        if (start === null) start = x;
        end = x + PV.w;
        count++;
      } else if (start !== null) {
        segs.push([start, y, end, y + PV.h]);
        start = null;
      }
    }
    if (start !== null) segs.push([start, y, end, y + PV.h]);
  }

  const polys = segs.map(([x1, y1, x2, y2]) =>
    [[x1, y1], [x2, y1], [x2, y2], [x1, y2]].map(([px, py]) => {
      const [wx, wy] = toWorld([px, py]);
      return [oLat + wy / M_PER_DEG, oLng + wx / mx];
    })
  );

  return { polys, count };
}

function clearRoof() {
  if (roof.panels) { map.removeLayer(roof.panels); roof.panels = null; }
  if (roof.poly) { roof.poly.setStyle(roof.style); roof.poly = null; }
  roof.feature = null;
  $("roof-card").hidden = true;
}

function selectBuilding(poly, f) {
  if (roof.poly === poly) { clearRoof(); return; }
  clearRoof();
  if (!$("history").hidden) toggleHistory(false);

  roof.poly = poly;
  roof.feature = f;
  roof.style = {
    color: poly.options.color,
    weight: poly.options.weight,
    fillOpacity: poly.options.fillOpacity,
  };
  poly.setStyle({ color: "#1d4ed8", weight: 3, fillOpacity: 0.12 });
  poly.bringToFront();

  const parts = f.geometry.type === "Polygon" ? [f.geometry.coordinates] : f.geometry.coordinates;
  const layouts = parts.map(([outer, ...holes]) =>
    layoutPvPanels(wgsRingToGcj(outer), holes.map(wgsRingToGcj)));
  const count = layouts.reduce((sum, part) => sum + part.count, 0);

  roof.panels = L.layerGroup(layouts.flatMap((part) => part.polys).map((pts) => L.polygon(pts, {
    color: "#93c5fd", weight: 0.4, fillColor: "#2563eb", fillOpacity: 0.8,
    interactive: false,
  }))).addTo(map);

  const card = $("roof-card");
  card.hidden = false;
  card.innerHTML = `
    <div class="rc-head">
      <h3>屋顶锁定</h3>
      <button class="rc-close" id="rc-close" title="取消选中">×</button>
    </div>
    <div class="rc-row"><span>屋顶面积</span><b>${fmt(f.properties.area, 1)} m²</b></div>
    <div class="rc-row"><span>轮廓来源</span><b>${f.properties.source === "manual" ? "手动补画" :
      f.properties.source === "edited" ? "人工校正" : `模型 ${fmt(f.properties.score * 100, 1)}%`}</b></div>
    <div class="rc-row"><span>组件面积</span><b>${fmt(count * PV.w * PV.h, 1)} m²</b></div>
    <div class="rc-hero">几何排布估算 <b>${count}</b> 块 · 约 <b>${fmt(count * PV.watt / 1000, 1)}</b> kWp</div>
    <p class="rc-note">按 2.278 × 1.134 m 组件、0.6 m 边缘退让、2 cm 行距排布。未考虑检修通道、屋顶设备、女儿墙阴影与结构荷载，实际工程通常按 60–75% 折算。</p>
    <div class="roof-card-actions">
      <button class="mini-btn" id="rc-edit" type="button" ${state.result.features_truncated ? "disabled" : ""}>编辑轮廓</button>
      <button class="mini-btn danger" id="rc-remove" type="button" ${state.result.features_truncated ? "disabled" : ""}>移除屋顶</button>
    </div>
  `;
  $("rc-close").onclick = clearRoof;
  $("rc-edit").onclick = () => startRoofEdit(f, poly);
  $("rc-remove").onclick = () => {
    if (window.confirm("从本次光伏测算中移除这栋屋顶？")) {
      saveRoofFeatures(state.result.features.features.filter((item) => item !== f));
    }
  };
}

/* ---------- 屋顶校正 ---------- */
let roofEdit = null;

function displayRoofResult() {
  drawBuildings(state.result.features);
  renderResult();
  $("btn-add-roof").hidden = Boolean(state.result.features_truncated);
}

function startRoofEdit(feature = null, polygon = null) {
  if (roofEdit || !state.result?.features || state.result.features_truncated) return;
  const parts = feature ? (feature.geometry.type === "Polygon"
    ? [feature.geometry.coordinates] : feature.geometry.coordinates) : [[[]]];
  roofEdit = {
    feature, polygon, sheetOpen: !$("sheet").classList.contains("closed"),
    parts: parts.map((part) => part.map((ring) => wgsRingToGcj(ring.slice(0, -1)))),
    preview: L.polygon([], { color: "#ffd260", weight: 2, fillOpacity: 0.22, interactive: false }).addTo(map),
    handles: L.layerGroup().addTo(map),
  };
  clearRoof();
  if (polygon) state.buildingLayer.removeLayer(polygon);
  toggleHistory(false);
  toggleMapSearch(false);
  hideSheet();
  document.body.classList.add("roof-editing");
  $("roof-edit-bar").hidden = false;
  $("roof-edit-undo").hidden = Boolean(feature);
  if (polygon) map.fitBounds(polygon.getBounds(), {
    paddingTopLeft: [36, 110], paddingBottomRight: [36, 100], maxZoom: MAX_MAP_ZOOM,
  });
  refreshRoofDraft();
}

function refreshRoofDraft() {
  const edit = roofEdit;
  edit.preview.setLatLngs(edit.parts);
  edit.handles.clearLayers();
  const icon = L.divIcon({ className: "roof-edit-vertex", iconSize: [18, 18], iconAnchor: [9, 9] });
  for (const part of edit.parts) {
    for (const ring of part) {
      ring.forEach((point, index) => {
        const marker = L.marker(point, { icon, draggable: true, keyboard: false }).addTo(edit.handles);
        marker.on("drag", () => {
          const { lat, lng } = marker.getLatLng();
          ring[index] = [lat, lng];
          edit.preview.setLatLngs(edit.parts);
        });
      });
    }
  }
  const count = edit.parts[0][0].length;
  $("roof-edit-label").textContent = edit.feature ? "拖动顶点校正轮廓" : `补画屋顶 · ${count} 个顶点`;
  $("roof-edit-save").disabled = !edit.feature && count < 3;
  $("roof-edit-undo").disabled = count === 0;
}

function finishRoofEdit(restorePolygon = true) {
  const edit = roofEdit;
  if (!edit) return;
  map.removeLayer(edit.preview);
  map.removeLayer(edit.handles);
  if (restorePolygon && edit.polygon) state.buildingLayer.addLayer(edit.polygon);
  roofEdit = null;
  document.body.classList.remove("roof-editing");
  $("roof-edit-bar").hidden = true;
  if (edit.sheetOpen) showSheet();
}

async function saveRoofFeatures(features) {
  const result = state.result;
  if (!result || result.features_truncated || !$("loading").hidden) return;
  showLoading("正在重新测算光伏方案…");
  try {
    const response = await fetch(API + "/api/site/roof-edits", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ polygon: { type: "Polygon", coordinates: [state.sitePolygonWgs] }, features }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "保存失败");
    if (state.result !== result) return;
    finishRoofEdit(false);
    state.result = data;
    displayRoofResult();
    toast(pushHistory() ? "屋顶已保存，光伏方案已更新" : "测算已更新，浏览器未能保存历史");
  } catch (error) {
    toast(error.message || "保存屋顶失败");
  } finally {
    hideLoading();
  }
}

function saveRoofDraft() {
  if (!roofEdit || $("roof-edit-save").disabled) return;
  const feature = roofEdit.feature;
  const features = state.result.features.features;
  const parts = roofEdit.parts.map((part) => part.map((ring) => {
    const coords = ring.map(([lat, lng]) => toWgs(lng, lat));
    return [...coords, coords[0]];
  }));
  const newId = Math.min(0, ...features.map((item) => item.properties.id)) - 1;
  const updated = {
    type: "Feature",
    geometry: parts.length === 1 ? { type: "Polygon", coordinates: parts[0] }
      : { type: "MultiPolygon", coordinates: parts },
    properties: { id: feature?.properties.id ?? newId,
      source: !feature || feature.properties.source === "manual" ? "manual" : "edited" },
  };
  saveRoofFeatures(feature ? features.map((item) => item === feature ? updated : item) : [...features, updated]);
}

/* ---------- 结果面板 ---------- */
function renderResult() {
  const d = state.result;
  const b = d.buildings, s = d.solar, t = d.totals;
  const visionBtn = state.vision
    ? `<button class="pill" id="btn-vision" disabled>影像已校核</button>`
    : state.visionAvailable === false
      ? `<button class="pill" disabled title="需配置 DASHSCOPE_API_KEY">影像校核未配置</button>`
      : `<button class="pill" id="btn-vision">卫星影像校核</button>`;

  $("sheet-body").innerHTML = `
    <div class="site-head">
      <h2>测算结果</h2>
      <span>${d.roof_detection.manually_reviewed ? "人工校正" : "BONAI / LOFT"} · ${fmt(d.site.area_ha, 2)} 公顷</span>
    </div>

    <div class="stats">
      <div class="stat hero">
        <div class="k">年减碳量</div>
        <div class="v">${fmt(t.co2_t_year, 1)} <small>吨 CO₂ / 年（20 年 ${fmt(t.co2_t_20y)} 吨）</small></div>
      </div>
      <div class="stat">
        <div class="k">识别屋顶</div>
        <div class="v">${fmt(b.count)} <small>栋</small></div>
      </div>
      <div class="stat">
        <div class="k">屋顶投影面积</div>
        <div class="v">${fmt(b.footprint_m2 / 10000, 2)} <small>公顷</small></div>
      </div>
      <div class="stat">
        <div class="k">估算可用屋面</div>
        <div class="v">${fmt(s.usable_roof_m2)} <small>m²</small></div>
      </div>
      <div class="stat">
        <div class="k">屋顶光伏装机</div>
        <div class="v">${fmt(s.capacity_kwp)} <small>kWp</small></div>
      </div>
      <div class="stat">
        <div class="k">年发电量</div>
        <div class="v">${fmt(s.annual_kwh / 10000, 1)} <small>万 kWh</small></div>
      </div>
      <div class="stat">
        <div class="k">总投资</div>
        <div class="v">${fmt(t.invest_wan, 1)} <small>万元</small></div>
      </div>
      <div class="stat">
        <div class="k">年收益</div>
        <div class="v">${fmt(t.annual_saving_wan, 1)} <small>万元</small></div>
      </div>
    </div>

    <div class="section-title">光伏方案 <span>${t.payback_years ? "回收期 " + t.payback_years + " 年" : ""}</span></div>
    <div class="plan">
      ${d.plans.map((p) => `
        <div class="plan-card">
          <div class="tag">光</div>
          <div>
            <h3>${p.title}</h3>
            <p class="action">${p.action}</p>
            <div class="meta">
              <span><b>−${fmt(p.co2_t, 1)}</b> tCO₂/年</span>
              <span><i>${p.metric}</i></span>
              <span><i>${fmt(p.cost_wan, 1)} 万元</i></span>
            </div>
          </div>
        </div>`).join("")}
    </div>

    ${b.count ? "" : '<p class="vision-note">圈选范围内未识别到符合面积阈值的屋顶。</p>'}
    <div class="section-title">地图配色</div>
    <div class="legend">
      <span><i style="background:#c2410c"></i>大型 &gt; 3000 m²</span>
      <span><i style="background:#0f7b5f"></i>中型 800–3000 m²</span>
      <span><i style="background:#4d8f7b"></i>小型 &lt; 800 m²</span>
      <span><i style="background:#2563eb"></i>点击后锁定并排板</span>
    </div>

    <div class="section-title">影像校核 ${visionBtn}</div>
    <div id="vision-panel">${state.vision && state.vision.available ? visionHtml(state.vision) : `
      <div class="vision-box">
        <p class="vision-note">卫星影像校核可补充屋面类型、可见遮挡和初步选址建议。</p>
      </div>`}</div>

    <p class="vision-note">模型假设：${fmt(d.assumptions.pv_yield_kwh_per_kwp)} kWh/kWp·年，
      电网排放因子 ${d.assumptions.co2_factor} kgCO₂/kWh。
      供规划参考，实施前需做结构复核与现场踏勘。</p>
  `;

  const vb = $("btn-vision");
  if (vb) vb.onclick = runVision;
  if (state.vision && state.vision.available) {
    const img = $("vision-panel").querySelector("img");
    if (img) img.src = state.vision.image_url;
  }
}

function visionHtml(v) {
  const escape = (value) => {
    const text = document.createElement("span");
    text.textContent = value ?? "";
    return text.innerHTML;
  };
  return `
    <div class="vision-box">
      <img alt="卫星影像" />
      <div class="vision-rows">
        <div class="row"><span>屋面构成</span><b>平顶 ${fmt(v.roofs?.flat_pct)}% · 坡顶 ${fmt(v.roofs?.pitched_pct)}%</b></div>
        <div class="row"><span>光伏适宜比例</span><b>${fmt(v.roofs?.suitable_pct)}%</b></div>
      </div>
      <p class="vision-note">${escape(v.summary)}</p>
      ${Array.isArray(v.constraints) && v.constraints.length ? `<p class="vision-note">限制因素：${escape(v.constraints.join("；"))}</p>` : ""}
    </div>`;
}

async function runVision() {
  showLoading("正在读取卫星影像…");
  try {
    const r = await fetch(API + "/api/site/vision", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ polygon: { type: "Polygon", coordinates: [state.sitePolygonWgs] } }),
    });
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || `HTTP ${r.status}`);
    if (!data.available) {
      toast(data.reason || "影像模型不可用");
      $("vision-panel").textContent = data.reason || "影像模型不可用";
      return;
    }
    state.vision = data;
    renderResult();
  } catch (e) {
    toast(e.message || "影像分析失败");
  } finally {
    hideLoading();
  }
}

/* ---------- 示例区域 ---------- */
async function demoArea() {
  if (roofEdit) return;
  // WGS-84 bounds inset from the first large-roof trial patch.
  const wgs = [
    [120.33424, 30.23059], [120.33966, 30.23059],
    [120.33966, 30.23529], [120.33424, 30.23529], [120.33424, 30.23059],
  ];
  state.sitePolygonWgs = wgs;
  const gcj = wgs.map(([lng, lat]) => { const g = toGcj(lng, lat); return [g[1], g[0]]; });
  if (state.ringLayer) map.removeLayer(state.ringLayer);
  state.ringLayer = L.polygon(gcj, SELECTION_STYLE).addTo(map);
  map.fitBounds(state.ringLayer.getBounds(), { padding: [24, 24] });
  await runAnalyze();
}

/* ---------- UI 小工具 ---------- */
function showLoading(text) {
  $("loading-text").textContent = text || "处理中…";
  $("loading").hidden = false;
}
function hideLoading() { $("loading").hidden = true; }
let toastTimer = null;
function toast(msg) {
  const t = $("toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, 2600);
}

/* ---------- 结果面板开合 ---------- */
function showSheet() {
  $("sheet").classList.remove("closed");
  $("btn-reopen").hidden = true;
}
function hideSheet() {
  const s = $("sheet");
  s.classList.add("closed");
  s.classList.remove("expanded");
  $("btn-reopen").hidden = !state.result;
}

/* ---------- 历史画区域记录（localStorage） ---------- */
const HIST_KEY = "carbon-site-history-v1";
const HIST_MAX = 30;

function loadHistory() {
  try {
    const list = JSON.parse(localStorage.getItem(HIST_KEY) || "[]");
    return Array.isArray(list) ? list : [];
  } catch (e) {
    return [];
  }
}

function saveHistory(list) {
  try {
    localStorage.setItem(HIST_KEY, JSON.stringify(list.slice(0, HIST_MAX)));
    return true;
  } catch (e) {
    return false;
  }
}

function sameRing(a, b) {
  if (!a || !b || a.length !== b.length) return false;
  return a.every((p, i) => Math.abs(p[0] - b[i][0]) < 1e-6
    && Math.abs(p[1] - b[i][1]) < 1e-6);
}

function fmtTime(ts) {
  const d = new Date(ts);
  const p = (n) => String(n).padStart(2, "0");
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

function pushHistory() {
  const d = state.result;
  if (!d || !state.sitePolygonWgs) return;
  const ring = state.sitePolygonWgs.map(([lng, lat]) => [+lng.toFixed(6), +lat.toFixed(6)]);
  const list = loadHistory();
  const i = list.findIndex((r) => sameRing(r.ring, ring));
  const rec = {
    id: (i >= 0 && list[i].id) || "s" + Date.now().toString(36),
    ts: Date.now(),
    area_ha: d.site.area_ha,
    count: d.buildings.count,
    co2_t: d.totals.co2_t_year,
    invest_wan: d.totals.invest_wan,
    ring,
  };
  if (d.roof_detection.manually_reviewed) rec.correctedResult = d;
  if (i >= 0) list.splice(i, 1);
  list.unshift(rec);
  return saveHistory(list);
}

function renderHistory() {
  const list = loadHistory();
  $("history-empty").hidden = list.length > 0;
  $("history-list").innerHTML = list.map((r) => `
    <div class="history-item" data-id="${r.id}">
      <div class="hi-main">
        <div class="hi-title">${fmt(r.area_ha, 2)} 公顷 · ${fmt(r.count)} 栋</div>
        <div class="hi-meta">${fmtTime(r.ts)} · 年减碳 ${fmt(r.co2_t, 1)} t · 投资 ${fmt(r.invest_wan, 1)} 万</div>
      </div>
      <button class="hi-del" data-del="${r.id}" title="删除这条记录">×</button>
    </div>`).join("");
}

function toggleHistory(force) {
  const box = $("history");
  const show = force === undefined ? box.hidden : force;
  box.hidden = !show;
  if (show) renderHistory();
}

async function restoreHistory(id) {
  if (roofEdit) return;
  const rec = loadHistory().find((r) => r.id === id);
  if (!rec || !rec.ring) return;
  toggleHistory(false);
  state.sitePolygonWgs = rec.ring;
  state.vision = null;
  const gcj = rec.ring.map(([lng, lat]) => { const g = toGcj(lng, lat); return [g[1], g[0]]; });
  if (state.ringLayer) map.removeLayer(state.ringLayer);
  state.ringLayer = L.polygon(gcj, SELECTION_STYLE).addTo(map);
  map.fitBounds(state.ringLayer.getBounds(), { padding: [24, 24] });
  if (rec.correctedResult) {
    state.result = rec.correctedResult;
    displayRoofResult();
    showSheet();
    return;
  }
  await runAnalyze();
}

function onHistoryClick(e) {
  const del = e.target.closest("[data-del]");
  if (del) {
    e.stopPropagation();
    saveHistory(loadHistory().filter((r) => r.id !== del.dataset.del));
    renderHistory();
    return;
  }
  const item = e.target.closest(".history-item");
  if (item) restoreHistory(item.dataset.id);
}

/* ---------- 高德地点与区划搜索 ---------- */
let searchSdk;
let searchVersion = 0;
let searchOverlay;

function loadSearchSdk(key) {
  if (searchSdk) return searchSdk;
  searchSdk = new Promise((resolve, reject) => {
    window._AMapSecurityConfig = { serviceHost: location.origin + "/AMapService" };
    const script = document.createElement("script");
    const fail = () => {
      clearTimeout(timeout);
      script.remove();
      reject(new Error("高德地图服务加载失败"));
    };
    const timeout = setTimeout(fail, 12000);
    script.src = "https://webapi.amap.com/maps?v=2.0&key=" + encodeURIComponent(key);
    script.onerror = fail;
    script.onload = () => {
      if (!window.AMap?.plugin) { fail(); return; }
      window.AMap.plugin(["AMap.PlaceSearch", "AMap.DistrictSearch"], () => {
        clearTimeout(timeout);
        resolve(window.AMap);
      });
    };
    document.head.append(script);
  }).catch((error) => { searchSdk = null; throw error; });
  return searchSdk;
}

function toggleMapSearch(open) {
  $("map-search").hidden = !open;
  $("btn-map-search").setAttribute("aria-expanded", String(open));
  if (open) {
    toggleHistory(false);
    $("map-search-query").focus();
  }
}

function showSearchStatus(message) {
  $("map-search-status").textContent = message;
  $("map-search-status").hidden = !message;
}

function clearSearchOverlay() {
  if (searchOverlay) map.removeLayer(searchOverlay);
  searchOverlay = null;
  $("map-search-clear").hidden = true;
}

function searchLatLng(point) {
  if (!point) return null;
  const lat = point.getLat?.() ?? point.lat, lng = point.getLng?.() ?? point.lng;
  return Number.isFinite(lat) && Number.isFinite(lng) ? [lat, lng] : null;
}

function locateSearchResult(item, isDistrict) {
  const center = searchLatLng(isDistrict ? item.center : item.location);
  const polygons = isDistrict ? (item.boundaries || []).map((path) =>
    [path.map(searchLatLng).filter(Boolean)]).filter(([ring]) => ring.length >= 3) : [];
  if (!center && !polygons.length) return;
  clearSearchOverlay();
  if (polygons.length) {
    searchOverlay = L.polygon(polygons, { color: "#ffd260", weight: 3, fillOpacity: 0.1,
      interactive: false }).addTo(map);
    map.fitBounds(searchOverlay.getBounds(), { padding: [28, 28], maxZoom: 16 });
  } else {
    searchOverlay = L.circleMarker(center, { color: "#fff", fillColor: "#0f7b5f",
      fillOpacity: 1, radius: 7, interactive: false }).addTo(map);
    map.setView(center, isDistrict ? 12 : 17);
  }
  $("map-search-clear").hidden = false;
  toggleMapSearch(false);
  $("btn-map-search").focus();
}

function configureMapSearch(key) {
  if (!key) return;
  const button = $("btn-map-search");
  const query = $("map-search-query");
  const mode = $("map-search-mode");
  const results = $("map-search-results");
  button.hidden = false;
  button.onclick = () => toggleMapSearch($("map-search").hidden);
  $("map-search-clear").onclick = clearSearchOverlay;
  $("map-search").addEventListener("keydown", (event) => {
    if (event.key === "Escape") { toggleMapSearch(false); button.focus(); }
  });
  const resetResults = () => {
    searchVersion++;
    results.replaceChildren();
    results.hidden = true;
    showSearchStatus("");
  };
  query.oninput = resetResults;
  mode.onchange = () => {
    resetResults();
    query.placeholder = mode.value === "district" ? "区划名称或代码" : "园区、地名或地址";
  };
  $("map-search-form").onsubmit = async (event) => {
    event.preventDefault();
    resetResults();
    const keyword = query.value.trim();
    if (!keyword) return;
    const version = searchVersion;
    const isDistrict = mode.value === "district";
    showSearchStatus("正在查询…");
    try {
      const amap = await loadSearchSdk(key);
      if (version !== searchVersion) return;
      const service = isDistrict ? new amap.DistrictSearch({ subdistrict: 0, extensions: "all" })
        : new amap.PlaceSearch({ city: "杭州", citylimit: false, pageSize: 8 });
      const [status, data] = await new Promise((resolve) => {
        const timeout = setTimeout(() => resolve(["timeout"]), 10000);
        service.search(keyword, (status, data) => { clearTimeout(timeout); resolve([status, data]); });
      });
      if (version !== searchVersion) return;
      if (status !== "complete" && status !== "no_data") throw new Error();
      const items = isDistrict ? data?.districtList : data?.poiList?.pois;
      for (const item of items || []) {
        if (!item.location && !item.center && !item.boundaries?.length) continue;
        const row = document.createElement("li");
        const action = document.createElement("button");
        action.type = "button";
        action.textContent = item.name;
        const detail = document.createElement("small");
        detail.textContent = isDistrict ? item.adcode : item.address;
        if (detail.textContent) action.append(detail);
        action.onclick = () => locateSearchResult(item, isDistrict);
        row.append(action);
        results.append(row);
      }
      results.hidden = !results.childElementCount;
      showSearchStatus(results.hidden ? "未找到匹配结果" : "");
    } catch {
      if (version === searchVersion) showSearchStatus("查询暂时不可用，请重试");
    }
  };
}

/* ---------- 事件绑定 ---------- */
$("btn-draw").onclick = startDraw;
$("btn-cancel").onclick = cancelDraw;
$("btn-finish").onclick = finishDraw;
$("btn-demo").onclick = demoArea;
$("btn-add-roof").onclick = () => startRoofEdit();
$("roof-edit-save").onclick = saveRoofDraft;
$("roof-edit-cancel").onclick = () => finishRoofEdit();
$("roof-edit-undo").onclick = () => {
  if (!roofEdit || roofEdit.feature) return;
  roofEdit.parts[0][0].pop();
  refreshRoofDraft();
};
$("btn-locate").onclick = () => map.flyTo(CITY_VIEW.center, CITY_VIEW.zoom, { duration: 1.4 });
$("btn-china").onclick = () => map.flyTo(CHINA_VIEW.center, CHINA_VIEW.zoom, { duration: 1.2 });
$("sheet-handle").onclick = () => $("sheet").classList.toggle("expanded");
$("sheet-close").onclick = hideSheet;
$("btn-reopen").onclick = showSheet;
$("btn-history").onclick = () => { toggleMapSearch(false); toggleHistory(); };
$("history-close").onclick = () => toggleHistory(false);
$("history-list").onclick = onHistoryClick;

map.on("zoomend", () => { updateAdminVisibility(); scheduleSub(); updateScaleHint(); });
map.on("moveend", () => { scheduleSub(); updateScaleHint(); declutter(); });
loadAdmin();
updateScaleHint();

fetch(API + "/api/config")
  .then((r) => r.json())
  .then((c) => {
    state.visionAvailable = c.visionAvailable;
    configureMapSearch(c.amapWebKey);
    const q = new URLSearchParams(location.search);
    // ?demo=1 直接跑示例，方便演示和自检
    if (q.get("demo") === "1") { demoArea(); return; }
    // ?lat=30.27&lng=120.15&z=9 直接定位
    if (q.get("lat") && q.get("lng")) {
      const z = Number(q.get("z") || 12);
      map.setView([Number(q.get("lat")), Number(q.get("lng"))], z);
    }
  })
  .catch(() => {});
