/* 三维建筑体量 —— 零依赖 WebGL 渲染
 *
 * 数据：/data/buildings-3d.geojson（WGS-84 轮廓 + h 高度，米）
 * 底图：/api/tiles/{z}/{x}/{y}.png（高德卫星，GCJ-02）
 * 所以：先把轮廓转成 GCJ-02，再统一投到 Web 墨卡托的本地米制坐标。
 */

const API = "";
const DATA_URL = "/data/buildings-3d.geojson";
const TILE_ZOOM = 16;
const BUILDING_BASE_Z = 0.6;   // 抬一点，避免和地面 z-fighting

/* ---------- 坐标转换（与 app.js 一致） ---------- */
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

/* ---------- 墨卡托投影 ---------- */
const R_EARTH = 6378137;
const mercX = (lng) => R_EARTH * lng * Math.PI / 180;
const mercY = (lat) => R_EARTH * Math.log(Math.tan(Math.PI / 4 + lat * Math.PI / 360));

/* ---------- 高度分档 ---------- */
const BANDS = [
  { max: 6, color: "#e8f4ee" },
  { max: 12, color: "#b7dfd0" },
  { max: 18, color: "#86c9b2" },
  { max: 36, color: "#4fa98d" },
  { max: 72, color: "#2c856b" },
  { max: Infinity, color: "#f0a13c" },
];
const hex2rgb = (h) => [parseInt(h.slice(1, 3), 16) / 255,
  parseInt(h.slice(3, 5), 16) / 255, parseInt(h.slice(5, 7), 16) / 255];
function bandColor(h) {
  for (const b of BANDS) if (h <= b.max) return hex2rgb(b.color);
  return hex2rgb(BANDS[BANDS.length - 1].color);
}

/* ---------- 三角化（耳切法） ---------- */
function signedArea(pts) {
  let s = 0;
  for (let i = 0; i < pts.length; i++) {
    const [x1, y1] = pts[i], [x2, y2] = pts[(i + 1) % pts.length];
    s += x1 * y2 - x2 * y1;
  }
  return s / 2;
}
function pointInTri(p, a, b, c) {
  const d1 = (p[0] - b[0]) * (a[1] - b[1]) - (a[0] - b[0]) * (p[1] - b[1]);
  const d2 = (p[0] - c[0]) * (b[1] - c[1]) - (b[0] - c[0]) * (p[1] - c[1]);
  const d3 = (p[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (p[1] - a[1]);
  const neg = d1 < 0 || d2 < 0 || d3 < 0;
  const pos = d1 > 0 || d2 > 0 || d3 > 0;
  return !(neg && pos);
}
function triangulate(pts) {
  const n = pts.length;
  if (n < 3) return [];
  if (n === 3) return [[0, 1, 2]];
  const idx = pts.map((_, i) => i);
  const out = [];
  let guard = 0;
  while (idx.length > 3 && guard++ <= n * n) {
    let clipped = false;
    for (let i = 0; i < idx.length; i++) {
      const ia = idx[(i - 1 + idx.length) % idx.length];
      const ib = idx[i];
      const ic = idx[(i + 1) % idx.length];
      const a = pts[ia], b = pts[ib], c = pts[ic];
      const cross = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
      if (cross <= 1e-9) continue;               // 凹点或退化
      let blocked = false;
      for (const j of idx) {
        if (j === ia || j === ib || j === ic) continue;
        if (pointInTri(pts[j], a, b, c)) { blocked = true; break; }
      }
      if (blocked) continue;
      out.push([ia, ib, ic]);
      idx.splice(i, 1);
      clipped = true;
      break;
    }
    if (!clipped) {                              // 失败就退回扇形
      out.length = 0;
      for (let k = 1; k < n - 1; k++) out.push([0, k, k + 1]);
      return out;
    }
  }
  if (idx.length === 3) out.push([idx[0], idx[1], idx[2]]);
  return out;
}

/* ---------- 矩阵 ---------- */
function mat4Perspective(fovy, aspect, near, far) {
  const f = 1 / Math.tan(fovy / 2), nf = 1 / (near - far);
  return new Float32Array([
    f / aspect, 0, 0, 0,
    0, f, 0, 0,
    0, 0, (far + near) * nf, -1,
    0, 0, 2 * far * near * nf, 0,
  ]);
}
function mat4LookAt(eye, center, up) {
  let zx = eye[0] - center[0], zy = eye[1] - center[1], zz = eye[2] - center[2];
  let l = Math.hypot(zx, zy, zz) || 1; zx /= l; zy /= l; zz /= l;
  let xx = up[1] * zz - up[2] * zy, xy = up[2] * zx - up[0] * zz, xz = up[0] * zy - up[1] * zx;
  l = Math.hypot(xx, xy, xz) || 1; xx /= l; xy /= l; xz /= l;
  const yx = zy * xz - zz * xy, yy = zz * xx - zx * xz, yz = zx * xy - zy * xx;
  return new Float32Array([
    xx, yx, zx, 0,
    xy, yy, zy, 0,
    xz, yz, zz, 0,
    -(xx * eye[0] + xy * eye[1] + xz * eye[2]),
    -(yx * eye[0] + yy * eye[1] + yz * eye[2]),
    -(zx * eye[0] + zy * eye[1] + zz * eye[2]),
    1,
  ]);
}
function mat4Mul(a, b) {
  const o = new Float32Array(16);
  for (let i = 0; i < 4; i++) {
    for (let j = 0; j < 4; j++) {
      let s = 0;
      for (let k = 0; k < 4; k++) s += a[k * 4 + j] * b[i * 4 + k];
      o[i * 4 + j] = s;
    }
  }
  return o;
}

/* ---------- 状态 ---------- */
const canvas = document.getElementById("gl");
const gl = canvas.getContext("webgl", { antialias: true, alpha: false });
const view = {
  bearing: -22, elevation: 34, distance: 1900,
  target: [0, 0, 0], spin: true,
};

let buildingCount = 0;
let progBuilding = null, progGround = null;
let bufBuildings = null, bufGround = null, texGround = null;

/* ---------- 着色器 ---------- */
function makeProgram(vsSrc, fsSrc) {
  const vs = gl.createShader(gl.VERTEX_SHADER);
  gl.shaderSource(vs, vsSrc); gl.compileShader(vs);
  const fs = gl.createShader(gl.FRAGMENT_SHADER);
  gl.shaderSource(fs, fsSrc); gl.compileShader(fs);
  const p = gl.createProgram();
  gl.attachShader(p, vs); gl.attachShader(p, fs); gl.linkProgram(p);
  if (!gl.getProgramParameter(p, gl.LINK_STATUS)) {
    throw new Error(gl.getProgramInfoLog(p) || "shader link failed");
  }
  return p;
}

const BUILDING_VS = `
attribute vec3 a_pos;
attribute vec3 a_col;
uniform mat4 u_mvp;
varying vec3 v_col;
void main() {
  v_col = a_col;
  gl_Position = u_mvp * vec4(a_pos, 1.0);
}`;
const BUILDING_FS = `
precision mediump float;
varying vec3 v_col;
void main() { gl_FragColor = vec4(v_col, 1.0); }`;

const GROUND_VS = `
attribute vec3 a_pos;
attribute vec2 a_uv;
uniform mat4 u_mvp;
varying vec2 v_uv;
void main() {
  v_uv = a_uv;
  gl_Position = u_mvp * vec4(a_pos, 1.0);
}`;
const GROUND_FS = `
precision mediump float;
varying vec2 v_uv;
uniform sampler2D u_tex;
void main() {
  vec3 tex = texture2D(u_tex, v_uv).rgb;
  float d = length((v_uv - 0.5) * 2.0);
  float a = 1.0 - smoothstep(0.74, 1.0, d);
  vec3 bg = vec3(0.051, 0.082, 0.071);
  gl_FragColor = vec4(mix(bg, tex * 0.94, a), 1.0);
}`;

/* ---------- 底图：拼一张卫星瓦片 ---------- */
function tileRange(minLng, minLat, maxLng, maxLat, z) {
  const world = 256 * Math.pow(2, z);
  const toPx = (mx, my) => [
    (mx + R_EARTH * Math.PI) / (2 * R_EARTH * Math.PI) * world,
    (R_EARTH * Math.PI - my) / (2 * R_EARTH * Math.PI) * world,
  ];
  const [x0, y0] = toPx(mercX(minLng), mercY(maxLat));
  const [x1, y1] = toPx(mercX(maxLng), mercY(minLat));
  return {
    tx0: Math.floor(x0 / 256), tx1: Math.floor(x1 / 256),
    ty0: Math.floor(y0 / 256), ty1: Math.floor(y1 / 256),
    world,
  };
}

function loadImage(url) {
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => resolve(null);
    img.src = url;
  });
}

async function buildGroundTexture(bounds) {
  const z = TILE_ZOOM;
  const { tx0, tx1, ty0, ty1 } = tileRange(
    bounds.minLng, bounds.minLat, bounds.maxLng, bounds.maxLat, z);
  const nx = tx1 - tx0 + 1, ny = ty1 - ty0 + 1;
  const cv = document.createElement("canvas");
  cv.width = nx * 256; cv.height = ny * 256;
  const ctx = cv.getContext("2d");
  ctx.fillStyle = "#121d18";
  ctx.fillRect(0, 0, cv.width, cv.height);

  const jobs = [];
  for (let ty = ty0; ty <= ty1; ty++) {
    for (let tx = tx0; tx <= tx1; tx++) {
      jobs.push(loadImage(`${API}/api/tiles/${z}/${tx}/${ty}.png`).then((img) => {
        if (img) ctx.drawImage(img, (tx - tx0) * 256, (ty - ty0) * 256, 256, 256);
      }));
    }
  }
  await Promise.all(jobs);

  const e = 2 * R_EARTH * Math.PI, world = 256 * Math.pow(2, z);
  const left = (tx0 * 256 / world) * e - R_EARTH * Math.PI;
  const right = ((tx1 + 1) * 256 / world) * e - R_EARTH * Math.PI;
  const top = R_EARTH * Math.PI - (ty0 * 256 / world) * e;
  const bottom = R_EARTH * Math.PI - ((ty1 + 1) * 256 / world) * e;

  const tex = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, tex);
  gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, cv);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  return { tex, left, right, top, bottom };
}

/* ---------- 建筑网格 ---------- */
function buildMesh(features, origin) {
  const pos = [], col = [];
  const L = [-0.42, -0.50, 0.76];
  const ll = Math.hypot(L[0], L[1], L[2]);
  L[0] /= ll; L[1] /= ll; L[2] /= ll;

  const pushTri = (a, b, c, rgb, shade) => {
    pos.push(a[0], a[1], a[2], b[0], b[1], b[2], c[0], c[1], c[2]);
    for (let i = 0; i < 3; i++) col.push(rgb[0] * shade, rgb[1] * shade, rgb[2] * shade);
  };

  for (const f of features) {
    const rings = f.geometry.coordinates;
    const h = f.properties.h;
    if (!rings || !rings.length || !(h > 0)) continue;

    const outer = rings[0];
    const pts = [];
    for (const [lng, lat] of outer) {
      const [gLng, gLat] = toGcj(lng, lat);
      pts.push([mercX(gLng) - origin[0], mercY(gLat) - origin[1]]);
    }
    if (pts.length > 1 &&
        pts[0][0] === pts[pts.length - 1][0] && pts[0][1] === pts[pts.length - 1][1]) {
      pts.pop();
    }
    if (pts.length < 3) continue;
    if (signedArea(pts) < 0) pts.reverse();      // 统一成逆时针

    const base = bandColor(h);
    const top = h + BUILDING_BASE_Z;

    // 立面
    for (let i = 0; i < pts.length; i++) {
      const a = pts[i], b = pts[(i + 1) % pts.length];
      const dx = b[0] - a[0], dy = b[1] - a[1];
      const len = Math.hypot(dx, dy);
      if (len < 0.15) continue;
      const nx = dy / len, ny = -dx / len;
      const shade = 0.52 + 0.48 * Math.max(0, nx * L[0] + ny * L[1]);
      const a0 = [a[0], a[1], BUILDING_BASE_Z], b0 = [b[0], b[1], BUILDING_BASE_Z];
      const a1 = [a[0], a[1], top], b1 = [b[0], b[1], top];
      pushTri(a0, b0, b1, base, shade);
      pushTri(a0, b1, a1, base, shade);
    }

    // 屋顶
    const tris = triangulate(pts);
    const roofShade = 0.94 + 0.06 * L[2];
    for (const [i, j, k] of tris) {
      pushTri([pts[i][0], pts[i][1], top],
        [pts[j][0], pts[j][1], top],
        [pts[k][0], pts[k][1], top], base, roofShade);
    }
  }

  return {
    pos: new Float32Array(pos),
    col: new Float32Array(col),
    count: pos.length / 3,
  };
}

/* ---------- 绘制 ---------- */
function resize() {
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const w = Math.floor(canvas.clientWidth * dpr);
  const h = Math.floor(canvas.clientHeight * dpr);
  if (canvas.width !== w || canvas.height !== h) {
    canvas.width = w; canvas.height = h;
  }
}

function draw() {
  if (!gl) return;
  resize();
  gl.viewport(0, 0, canvas.width, canvas.height);
  gl.clearColor(0.051, 0.082, 0.071, 1);
  gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  gl.enable(gl.DEPTH_TEST);

  const rad = Math.PI / 180;
  const brg = view.bearing * rad, el = view.elevation * rad;
  const d = view.distance;
  const eye = [
    view.target[0] + d * Math.cos(el) * Math.sin(brg),
    view.target[1] + d * Math.cos(el) * Math.cos(brg),
    view.target[2] + d * Math.sin(el),
  ];
  const proj = mat4Perspective(42 * rad, canvas.width / canvas.height, 5, 30000);
  const vm = mat4LookAt(eye, view.target, [0, 0, 1]);
  const mvp = mat4Mul(proj, vm);

  // 地面
  if (bufGround && texGround) {
    gl.useProgram(progGround);
    gl.uniformMatrix4fv(progGround.uMvp, false, mvp);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, texGround);
    gl.uniform1i(progGround.uTex, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, bufGround.pos);
    gl.enableVertexAttribArray(progGround.aPos);
    gl.vertexAttribPointer(progGround.aPos, 3, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, bufGround.uv);
    gl.enableVertexAttribArray(progGround.aUv);
    gl.vertexAttribPointer(progGround.aUv, 2, gl.FLOAT, false, 0, 0);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }

  // 建筑
  if (bufBuildings) {
    gl.useProgram(progBuilding);
    gl.uniformMatrix4fv(progBuilding.uMvp, false, mvp);
    gl.bindBuffer(gl.ARRAY_BUFFER, bufBuildings.pos);
    gl.enableVertexAttribArray(progBuilding.aPos);
    gl.vertexAttribPointer(progBuilding.aPos, 3, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, bufBuildings.col);
    gl.enableVertexAttribArray(progBuilding.aCol);
    gl.vertexAttribPointer(progBuilding.aCol, 3, gl.FLOAT, false, 0, 0);
    gl.drawArrays(gl.TRIANGLES, 0, bufBuildings.count);
  }
}

/* ---------- 交互 ---------- */
const pointers = new Map();
let pinchStart = 0, pinchDist = 0;

function bindControls() {
  canvas.addEventListener("pointerdown", (e) => {
    canvas.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      pinchStart = Math.hypot(a.x - b.x, a.y - b.y);
      pinchDist = view.distance;
    }
    setSpin(false);
  });

  canvas.addEventListener("pointermove", (e) => {
    const p = pointers.get(e.pointerId);
    if (!p) return;
    const dx = e.clientX - p.x, dy = e.clientY - p.y;
    p.x = e.clientX; p.y = e.clientY;

    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      const dist = Math.hypot(a.x - b.x, a.y - b.y);
      if (pinchStart > 0) {
        view.distance = clamp(pinchDist * pinchStart / Math.max(dist, 1), 350, 6000);
      }
      return;
    }
    view.bearing -= dx * 0.28;
    view.elevation = clamp(view.elevation + dy * 0.22, 6, 82);
  });

  const end = (e) => { pointers.delete(e.pointerId); pinchStart = 0; };
  canvas.addEventListener("pointerup", end);
  canvas.addEventListener("pointercancel", end);

  canvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    view.distance = clamp(view.distance * Math.exp(e.deltaY * 0.0011), 350, 6000);
    setSpin(false);
  }, { passive: false });
}

const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

function setSpin(on) {
  view.spin = on;
  const btn = document.getElementById("btn-spin");
  btn.classList.toggle("on", on);
  btn.setAttribute("aria-pressed", String(on));
}

/* ---------- 启动 ---------- */
async function start() {
  const loading = document.getElementById("loading");
  const text = document.getElementById("loading-text");

  if (!gl) {
    text.textContent = "当前浏览器不支持 WebGL，无法显示三维视图。";
    return;
  }

  progBuilding = makeProgram(BUILDING_VS, BUILDING_FS);
  progBuilding.aPos = gl.getAttribLocation(progBuilding, "a_pos");
  progBuilding.aCol = gl.getAttribLocation(progBuilding, "a_col");
  progBuilding.uMvp = gl.getUniformLocation(progBuilding, "u_mvp");

  progGround = makeProgram(GROUND_VS, GROUND_FS);
  progGround.aPos = gl.getAttribLocation(progGround, "a_pos");
  progGround.aUv = gl.getAttribLocation(progGround, "a_uv");
  progGround.uMvp = gl.getUniformLocation(progGround, "u_mvp");
  progGround.uTex = gl.getUniformLocation(progGround, "u_tex");

  text.textContent = "正在加载建筑轮廓…";
  let data;
  try {
    data = await (await fetch(DATA_URL)).json();
  } catch (err) {
    text.textContent = "建筑轮廓加载失败。";
    return;
  }

  const features = data.features || [];
  if (!features.length) { text.textContent = "没有可显示的建筑。"; return; }

  // 包围盒（WGS-84）
  let minLng = 1e9, minLat = 1e9, maxLng = -1e9, maxLat = -1e9;
  for (const f of features) {
    for (const [lng, lat] of f.geometry.coordinates[0]) {
      if (lng < minLng) minLng = lng;
      if (lng > maxLng) maxLng = lng;
      if (lat < minLat) minLat = lat;
      if (lat > maxLat) maxLat = lat;
    }
  }
  // 瓦片是 GCJ-02 的，取瓦片范围必须用 GCJ 包围盒，
  // 否则整张底图会整体偏移约 500 m。
  const gcCorners = [
    toGcj(minLng, minLat), toGcj(maxLng, minLat),
    toGcj(maxLng, maxLat), toGcj(minLng, maxLat),
  ];
  let gMinLng = Math.min(...gcCorners.map((c) => c[0]));
  let gMaxLng = Math.max(...gcCorners.map((c) => c[0]));
  let gMinLat = Math.min(...gcCorners.map((c) => c[1]));
  let gMaxLat = Math.max(...gcCorners.map((c) => c[1]));

  const pad = 0.0022;
  gMinLng -= pad; gMaxLng += pad; gMinLat -= pad; gMaxLat += pad;

  // 本地原点：GCJ 包围盒中心
  const origin = [mercX((gMinLng + gMaxLng) / 2), mercY((gMinLat + gMaxLat) / 2)];

  text.textContent = "正在构建建筑体量…";
  await new Promise((r) => requestAnimationFrame(r));
  const mesh = buildMesh(features, origin);
  buildingCount = features.length;

  bufBuildings = {
    pos: gl.createBuffer(),
    col: gl.createBuffer(),
    count: mesh.count,
  };
  gl.bindBuffer(gl.ARRAY_BUFFER, bufBuildings.pos);
  gl.bufferData(gl.ARRAY_BUFFER, mesh.pos, gl.STATIC_DRAW);
  gl.bindBuffer(gl.ARRAY_BUFFER, bufBuildings.col);
  gl.bufferData(gl.ARRAY_BUFFER, mesh.col, gl.STATIC_DRAW);

  text.textContent = "正在加载卫星底图…";
  const ground = await buildGroundTexture({
    minLng: gMinLng, minLat: gMinLat, maxLng: gMaxLng, maxLat: gMaxLat,
  });
  texGround = ground.tex;

  const gx = (v) => v - origin[0];
  const gy = (v) => v - origin[1];
  // 左下、右下、左上、右上（TRIANGLE_STRIP）
  const verts = new Float32Array([
    gx(ground.left), gy(ground.bottom), 0,
    gx(ground.right), gy(ground.bottom), 0,
    gx(ground.left), gy(ground.top), 0,
    gx(ground.right), gy(ground.top), 0,
  ]);
  const uv = new Float32Array([0, 0, 1, 0, 0, 1, 1, 1]);
  bufGround = { pos: gl.createBuffer(), uv: gl.createBuffer() };
  gl.bindBuffer(gl.ARRAY_BUFFER, bufGround.pos);
  gl.bufferData(gl.ARRAY_BUFFER, verts, gl.STATIC_DRAW);
  gl.bindBuffer(gl.ARRAY_BUFFER, bufGround.uv);
  gl.bufferData(gl.ARRAY_BUFFER, uv, gl.STATIC_DRAW);

  canvas.addEventListener("webglcontextlost", (e) => e.preventDefault());

  document.getElementById("subtitle").textContent =
    `杭州武林广场 · ${buildingCount.toLocaleString("zh-CN")} 栋 · 演示数据`;

  view.distance = DEFAULT_DISTANCE();

  bindControls();
  document.getElementById("btn-reset").onclick = resetView;
  document.getElementById("btn-spin").onclick = () => setSpin(!view.spin);

  loading.hidden = true;
  requestAnimationFrame(loop);
}

const DEFAULT_DISTANCE = () => (window.innerWidth < window.innerHeight ? 2600 : 1900);

function resetView() {
  view.bearing = -22;
  view.elevation = 34;
  view.distance = DEFAULT_DISTANCE();
  setSpin(true);
}

let lastTs = 0;
function loop(ts) {
  const dt = lastTs ? Math.min(ts - lastTs, 60) : 16;
  lastTs = ts;
  if (view.spin) view.bearing += dt * 0.006;
  draw();
  requestAnimationFrame(loop);
}

start().catch((err) => {
  console.error(err);
  const text = document.getElementById("loading-text");
  if (text) text.textContent = "三维视图初始化失败：" + err.message;
});
