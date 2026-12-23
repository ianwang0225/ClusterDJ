import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { CSS2DRenderer, CSS2DObject } from 'three/addons/renderers/CSS2DRenderer.js';

// ------------------------------------------------------------ 常數與工具

const PALETTE = ['#5B8FF9', '#F6BD16', '#5AD8A6', '#E8684A', '#9270CA', '#FF9D4D',
  '#6DC8EC', '#FF99C3', '#A0D911', '#269A99', '#C9A27E', '#F0F0F0'];
const GRAY = new THREE.Color('#5f6473');
const $ = (id) => document.getElementById(id);
const colorOf = (c) => PALETTE[((c % PALETTE.length) + PALETTE.length) % PALETTE.length];
const fmt = (v, d = 2) => (v === null || v === undefined ? '–' : Number(v).toFixed(d));
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const sign = (v, d = 0) => (v > 0 ? '+' : '') + Number(v).toFixed(d);
const clusterOf = (color) => (S ? S.centroids.find((c) => c.color === color) : null);
const clusterName = (color) => { const c = clusterOf(color); return c ? c.name : `群 ${color + 1}`; };

let S = null;            // 伺服器傳來的最新狀態
let info = {};
let sweepData = [];
let currentFrame = -1;   // 目前顯示的迭代步驟
let playTimer = null;
let zOffset = 3;

// ------------------------------------------------------------ Three.js 場景

const wrap = $('canvas-wrap');
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
wrap.appendChild(renderer.domElement);

const labelRenderer = new CSS2DRenderer();
Object.assign(labelRenderer.domElement.style, { position: 'absolute', top: '0', left: '0', pointerEvents: 'none' });
wrap.appendChild(labelRenderer.domElement);

const scene = new THREE.Scene();
scene.background = new THREE.Color('#0e1015');
const camera = new THREE.PerspectiveCamera(45, 1, 0.05, 300);
camera.position.set(7.5, 5, 8.5);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.autoRotateSpeed = 0.6;

scene.add(new THREE.AmbientLight(0xffffff, 0.75));
const sun = new THREE.DirectionalLight(0xffffff, 1.4);
sun.position.set(5, 10, 7);
scene.add(sun);

const world = new THREE.Group();          // 方案二會旋轉這個群組
scene.add(world);
const gridGroup = new THREE.Group();
const pointsGroup = new THREE.Group();
const centroidGroup = new THREE.Group();
const linkGroup = new THREE.Group();
const assignGroup = new THREE.Group();
world.add(gridGroup, pointsGroup, centroidGroup, linkGroup, assignGroup);

function resize() {
  const w = wrap.clientWidth, h = wrap.clientHeight;
  if (!w || !h) return;
  renderer.setSize(w, h);
  labelRenderer.setSize(w, h);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
new ResizeObserver(resize).observe(wrap);
resize();

// 後端的 (x, y, z) → 場景座標。
// 先換回圓柱座標再轉一次，讓 12 在正上方、編號順時針增加（和 Camelot 輪一樣）。
// 這只是旋轉加鏡射，兩點之間的距離完全不變。
function toScene(p) {
  const [x, y, z] = p;
  const r = Math.hypot(x, y);
  const phi = Math.PI / 2 - Math.atan2(y, x);
  return new THREE.Vector3(r * Math.cos(phi), z - zOffset, -r * Math.sin(phi));
}
function cylToScene(camelot, r, y) {
  const phi = Math.PI / 2 - (2 * Math.PI * (camelot % 12)) / 12;
  return new THREE.Vector3(r * Math.cos(phi), y, -r * Math.sin(phi));
}

function clearGroup(g) {
  g.traverse((o) => {
    if (o.isCSS2DObject && o.element.parentNode) o.element.parentNode.removeChild(o.element);
    if (o.geometry) o.geometry.dispose();
  });
  g.clear();
}

function label(text, cls, color) {
  const el = document.createElement('div');
  el.className = 'label3d ' + (cls || '');
  el.textContent = text;
  if (color) el.style.color = color;
  return new CSS2DObject(el);
}

// ------------------------------------------------------------ 圓柱格線

let gridKey = '';
function buildGrid() {
  const p = S.params;
  const key = JSON.stringify(p);
  if (key === gridKey) return;
  gridKey = key;
  clearGroup(gridGroup);
  const H = p.bpm_scale;
  zOffset = H / 2;
  const rMin = p.r0, rMax = p.r0 + p.energy_scale;
  const mat = new THREE.LineBasicMaterial({ color: '#2c3240' });
  const matStrong = new THREE.LineBasicMaterial({ color: '#3a4152' });

  const circle = (r, y, m) => {
    const pts = [];
    for (let i = 0; i <= 96; i++) {
      const a = (i / 96) * Math.PI * 2;
      pts.push(new THREE.Vector3(r * Math.cos(a), y, r * Math.sin(a)));
    }
    gridGroup.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), m));
  };
  for (const y of [-H / 2, H / 2]) {
    circle(rMax, y, matStrong);
    if (rMin > 0.01) circle(rMin, y, mat);
  }
  // 12 個調性方向
  for (let n = 1; n <= 12; n++) {
    const a = cylToScene(n, Math.max(rMin, 0.001), -H / 2);
    const b = cylToScene(n, rMax + 0.15, -H / 2);
    gridGroup.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints([a, b]), mat));
    const l = label(String(n), 'axis');
    l.position.copy(cylToScene(n, rMax + 0.45, -H / 2));
    gridGroup.add(l);
    if (n % 3 === 0) {
      const top = cylToScene(n, rMax, H / 2), bot = cylToScene(n, rMax, -H / 2);
      gridGroup.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints([bot, top]), mat));
    }
  }
  // 中心軸 = BPM 軸
  gridGroup.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(
    [new THREE.Vector3(0, -H / 2, 0), new THREE.Vector3(0, H / 2, 0)]), matStrong));
  const lo = Math.log2(p.bpm_min), hi = Math.log2(p.bpm_max);
  const ticks = p.fold_bpm
    ? [p.fold_low, p.fold_low * 1.2, p.fold_low * 1.45, p.fold_low * 1.7, p.fold_low * 2]
    : [80, 90, 100, 110, 120, 130, 140, 150, 160, 170, 180];
  for (const b of ticks) {
    if (b < p.bpm_min - 1e-6 || b > p.bpm_max + 1e-6) continue;
    const y = (H * (Math.log2(b) - lo)) / (hi - lo) - H / 2;
    const l = label(`${Math.round(b)} BPM`, 'axis');
    l.position.set(0, y, 0);
    gridGroup.add(l);
  }
  const e0 = label('E 0', 'axis'); e0.position.copy(cylToScene(12, rMin, H / 2 + 0.25));
  const e1 = label('E 1', 'axis'); e1.position.copy(cylToScene(12, rMax, H / 2 + 0.25));
  gridGroup.add(e0, e1);
  gridGroup.visible = $('v-grid').checked;
}

// ------------------------------------------------------------ 曲目點

const sphereGeo = new THREE.SphereGeometry(0.065, 14, 10);
const diamondGeo = new THREE.OctahedronGeometry(0.09);
const pointMat = new THREE.MeshStandardMaterial({ roughness: 0.45, metalness: 0.1 });
let meshA = null, meshB = null;     // A = 小調（球），B = 大調（菱形）
let pts = [];                       // 依 historyOrder 排列
let ptById = new Map();
let idsKey = '';
const dummy = new THREE.Object3D();
const TWEEN_MS = 450;

function syncPoints(now) {
  const byId = new Map(S.tracks.map((t) => [t.id, t]));
  const order = S.historyOrder;
  const key = order.join('|');
  const prev = ptById;
  if (key !== idsKey) {
    idsKey = key;
    for (const m of [meshA, meshB]) if (m) { pointsGroup.remove(m); m.dispose(); }
    const nA = order.filter((id) => byId.get(id).minor).length;
    const nB = order.length - nA;
    meshA = new THREE.InstancedMesh(sphereGeo, pointMat, Math.max(nA, 1));
    meshB = new THREE.InstancedMesh(diamondGeo, pointMat, Math.max(nB, 1));
    meshA.count = nA; meshB.count = nB;
    pointsGroup.add(meshA, meshB);
    let a = 0, b = 0;
    pts = order.map((id, i) => {
      const t = byId.get(id);
      const old = prev.get(id);
      const to = toScene(t.pos);
      return {
        id, i, t,
        mesh: t.minor ? meshA : meshB,
        inst: t.minor ? a++ : b++,
        from: old ? old.cur.clone() : to.clone(),
        to, cur: old ? old.cur.clone() : to.clone(),
        t0: now,
        born: old ? 0 : (prev.size ? now : 0),
      };
    });
    ptById = new Map(pts.map((p) => [p.id, p]));
  } else {
    for (const p of pts) {
      p.t = byId.get(p.id);
      p.from = p.cur.clone();
      p.to = toScene(p.t.pos);
      p.t0 = now;
    }
  }
  updatePointMatrices(now, true);
}

function updatePointMatrices(now, force = false) {
  let updated = false;
  for (const p of pts) {
    const k = Math.min(1, (now - p.t0) / TWEEN_MS);
    let s = 1;
    let busy = k < 1;
    if (p.born) {
      const age = (now - p.born) / 600;
      if (age >= 1) { p.born = 0; busy = true; }   // 最後一次把大小設回 1
      else { s = 0.2 + 2.2 * age * (1 - age) + age * 0.8; busy = true; }  // 從小彈出
    }
    if (!busy && !force) continue;
    const e = 1 - Math.pow(1 - k, 3);
    p.cur.lerpVectors(p.from, p.to, e);
    dummy.position.copy(p.cur);
    dummy.scale.setScalar(s);
    dummy.updateMatrix();
    p.mesh.setMatrixAt(p.inst, dummy.matrix);
    updated = true;
  }
  if (updated) {
    for (const m of [meshA, meshB]) if (m) { m.instanceMatrix.needsUpdate = true; m.boundingSphere = null; }
  }
  return updated;
}

function colorPoints(labels) {
  const tmp = new THREE.Color();
  for (const p of pts) {
    if (labels) tmp.set(colorOf(S.colorsByIndex[labels[p.i]]));
    else tmp.copy(GRAY);
    p.mesh.setColorAt(p.inst, tmp);
  }
  for (const m of [meshA, meshB]) if (m && m.instanceColor) m.instanceColor.needsUpdate = true;
}

// ------------------------------------------------------------ 中心點

let cObjs = [];
const wireGeo = new THREE.IcosahedronGeometry(0.2, 0);
const coreGeo = new THREE.SphereGeometry(0.05, 12, 8);

function syncCentroids(now) {
  const k = S.centroids.length;
  if (cObjs.length !== k) {
    clearGroup(centroidGroup);
    cObjs = [];
    for (let j = 0; j < k; j++) {
      const g = new THREE.Group();
      const wire = new THREE.Mesh(wireGeo, new THREE.MeshBasicMaterial({ wireframe: true, transparent: true, opacity: 0.9 }));
      const core = new THREE.Mesh(coreGeo, new THREE.MeshBasicMaterial());
      const l = label('', 'centroid');
      l.position.set(0, 0.32, 0);
      g.add(wire, core, l);
      centroidGroup.add(g);
      const start = toScene(S.centroids[j].pos);
      g.position.copy(start);
      cObjs.push({ g, wire, core, l, from: start.clone(), to: start.clone(), t0: now });
    }
  }
  S.centroids.forEach((c, j) => {
    const o = cObjs[j];
    const col = colorOf(c.color);
    o.wire.material.color.set(col);
    o.core.material.color.set(col);
    o.l.element.textContent = `${c.name} · ${c.size} 首`;
    o.l.element.title = c.subtitle;
    o.l.element.style.color = col;
  });
  centroidGroup.visible = $('v-centroids').checked;
}

function moveCentroids(positions, now) {
  positions.forEach((p, j) => {
    const o = cObjs[j];
    if (!o) return;
    o.from = o.g.position.clone();
    o.to = toScene(p);
    o.t0 = now;
  });
}

function updateCentroids(now) {
  let moving = false;
  for (const o of cObjs) {
    const k = Math.min(1, (now - o.t0) / TWEEN_MS);
    const e = 1 - Math.pow(1 - k, 3);
    o.g.position.lerpVectors(o.from, o.to, e);
    o.wire.rotation.y += 0.01;
    if (k < 1) moving = true;
  }
  return moving;
}

// ------------------------------------------------------------ 迭代播放

function frameText(f, i, n) {
  const step = `步驟 ${i + 1} / ${n}`;
  if (f.kind === 'init') return `${step}　初始化：k-means++ 挑出 ${S.k} 個起始中心`;
  if (f.kind === 'assign') return `${step}　指派：每首歌歸到最近的中心　J = ${fmt(f.inertia, 2)}`;
  return `${step}　更新：中心移到群內曲目的平均位置　J = ${fmt(f.inertia, 2)}`;
}

function showFrame(i, animate = true) {
  if (!S || !S.history.length) return;
  i = Math.max(0, Math.min(i, S.history.length - 1));
  currentFrame = i;
  const f = S.history[i];
  const last = i === S.history.length - 1;
  colorPoints(f.labels);
  moveCentroids(f.centroids, animate ? performance.now() : -1e9);
  $('frame').value = i;
  $('frame-out').textContent = last ? '完成' : `${i + 1}`;
  const badge = $('frame-badge');
  if (last && !playTimer) {
    badge.hidden = true;
  } else {
    badge.hidden = false;
    badge.textContent = frameText(f, i, S.history.length);
  }
  drawAssignLines(!last || playTimer ? f : null);
  linkGroup.visible = last && !playTimer && $('v-links').checked;
  drawJChart();
}

function drawAssignLines(f) {
  clearGroup(assignGroup);
  if (!f || !f.labels || !$('show-assign').checked) return;
  const pos = [], col = [];
  const cs = f.centroids.map(toScene);
  const tmp = new THREE.Color();
  for (const p of pts) {
    const j = f.labels[p.i];
    const c = cs[j];
    pos.push(p.to.x, p.to.y, p.to.z, c.x, c.y, c.z);
    tmp.set(colorOf(S.colorsByIndex[j]));
    col.push(tmp.r, tmp.g, tmp.b, tmp.r, tmp.g, tmp.b);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute('color', new THREE.Float32BufferAttribute(col, 3));
  assignGroup.add(new THREE.LineSegments(g, new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.22 })));
}

function play() {
  if (!S || S.history.length < 2) return;
  if (playTimer) { stop(); return; }
  $('btn-play').textContent = '停止';
  $('btn-play').classList.add('active');
  let i = 0;
  playTimer = setInterval(() => {
    if (i >= S.history.length) { stop(); return; }
    showFrame(i++);
  }, 750);
  showFrame(i++);
}

function stop() {
  clearInterval(playTimer);
  playTimer = null;
  $('btn-play').textContent = '播放迭代過程';
  $('btn-play').classList.remove('active');
  if (S) showFrame(S.history.length - 1);
}

// ------------------------------------------------------------ 正在播與推薦連線

const halo = new THREE.Mesh(new THREE.RingGeometry(0.15, 0.2, 40),
  new THREE.MeshBasicMaterial({ color: 0xffffff, side: THREE.DoubleSide, transparent: true }));
halo.visible = false;
scene.add(halo);

function drawLinks() {
  clearGroup(linkGroup);
  const rec = S.recommend;
  const cur = S.nowPlaying && ptById.get(S.nowPlaying);
  if (!rec || !cur) return;
  for (const r of rec.sameCluster) {
    const p = ptById.get(r.id);
    if (!p) continue;
    const g = new THREE.BufferGeometry().setFromPoints([cur.to, p.to]);
    linkGroup.add(new THREE.Line(g, new THREE.LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.55 })));
  }
  for (const r of rec.bridges) {
    const p = ptById.get(r.id);
    if (!p) continue;
    const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints([cur.to, p.to]),
      new THREE.LineDashedMaterial({ color: colorOf(r.toCluster), dashSize: 0.08, gapSize: 0.06 }));
    line.computeLineDistances();
    linkGroup.add(line);
  }
}

// ------------------------------------------------------------ 圖表

function setupCanvas(cv) {
  const dpr = window.devicePixelRatio || 1;
  const w = cv.clientWidth, h = cv.clientHeight || cv.height;
  if (cv.width !== Math.round(w * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
  const ctx = cv.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  ctx.font = '11px system-ui, sans-serif';
  return { ctx, w, h };
}

function drawJChart() {
  const cv = $('chart-j');
  const { ctx, w, h } = setupCanvas(cv);
  if (!S || !S.history.length) return;
  const items = S.history.map((f, i) => ({ i, f })).filter((d) => d.f.inertia !== null);
  if (!items.length) return;
  const pad = { l: 44, r: 10, t: 10, b: 20 };
  const vals = items.map((d) => d.f.inertia);
  const lo = Math.min(...vals), hi = Math.max(...vals);
  const span = hi - lo || 1;
  const X = (i) => pad.l + ((w - pad.l - pad.r) * (i - 1)) / Math.max(1, S.history.length - 2);
  const Y = (v) => pad.t + (h - pad.t - pad.b) * (1 - (v - lo) / span);
  const dec = span < 0.5 ? 3 : span < 5 ? 2 : 1;   // 熱啟動時 J 變化很小，要多顯示幾位
  ctx.fillStyle = '#8a90a0';
  ctx.fillText(fmt(hi, dec), 4, pad.t + 8);
  ctx.fillText(fmt(lo, dec), 4, h - pad.b);
  ctx.fillText('步驟 →', w - 48, h - 5);
  ctx.strokeStyle = '#7aa7ff';
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  items.forEach((d, n) => (n ? ctx.lineTo(X(d.i), Y(d.f.inertia)) : ctx.moveTo(X(d.i), Y(d.f.inertia))));
  ctx.stroke();
  for (const d of items) {
    ctx.fillStyle = d.f.kind === 'assign' ? '#7aa7ff' : '#cfd8ff';
    ctx.beginPath();
    ctx.arc(X(d.i), Y(d.f.inertia), d.i === currentFrame ? 4.5 : 2, 0, Math.PI * 2);
    ctx.fill();
  }
}

let kChartGeom = null;
function drawKChart() {
  const cv = $('chart-k');
  const { ctx, w, h } = setupCanvas(cv);
  if (!sweepData.length) {
    ctx.fillStyle = '#8a90a0';
    ctx.fillText('計算中…', 10, 20);
    return;
  }
  const pad = { l: 44, r: 34, t: 10, b: 22 };
  const ks = sweepData.map((d) => d.k);
  const kmin = Math.min(...ks), kmax = Math.max(...ks);
  const X = (k) => pad.l + ((w - pad.l - pad.r) * (k - kmin)) / Math.max(1, kmax - kmin);
  const J = sweepData.map((d) => d.inertia);
  const jhi = Math.max(...J), jlo = Math.min(...J);
  const YJ = (v) => pad.t + (h - pad.t - pad.b) * (1 - (v - jlo) / (jhi - jlo || 1));
  const sil = sweepData.filter((d) => d.silhouette !== null);
  const shi = Math.max(0.01, ...sil.map((d) => d.silhouette));
  const slo = Math.min(0, ...sil.map((d) => d.silhouette));
  const YS = (v) => pad.t + (h - pad.t - pad.b) * (1 - (v - slo) / (shi - slo || 1));
  kChartGeom = { X, kmin, kmax };

  // 目前的 k
  ctx.fillStyle = 'rgba(122,167,255,.12)';
  ctx.fillRect(X(S.k) - 7, pad.t, 14, h - pad.t - pad.b);

  ctx.fillStyle = '#8a90a0';
  for (const k of ks) ctx.fillText(String(k), X(k) - 3, h - 6);
  ctx.fillText(fmt(jhi, 0), 4, pad.t + 8);
  ctx.fillText(fmt(jlo, 0), 4, h - pad.b);
  ctx.fillText(fmt(shi, 2), w - pad.r + 4, pad.t + 8);
  ctx.fillText(fmt(slo, 2), w - pad.r + 4, h - pad.b);

  const line = (data, Xf, Yf, color) => {
    ctx.strokeStyle = color; ctx.fillStyle = color; ctx.lineWidth = 1.5;
    ctx.beginPath();
    data.forEach((d, n) => (n ? ctx.lineTo(Xf(d[0]), Yf(d[1])) : ctx.moveTo(Xf(d[0]), Yf(d[1]))));
    ctx.stroke();
    for (const d of data) { ctx.beginPath(); ctx.arc(Xf(d[0]), Yf(d[1]), 2.2, 0, Math.PI * 2); ctx.fill(); }
  };
  line(sweepData.map((d) => [d.k, d.inertia]), X, YJ, '#7aa7ff');
  line(sil.map((d) => [d.k, d.silhouette]), X, YS, '#F6BD16');

  // 手肘點 ▲ 和自動選的 k ★
  const info = S.autoK && S.autoK.info;
  ctx.font = '13px system-ui, sans-serif';
  if (info && info.elbowK) {
    const d = sweepData.find((x) => x.k === info.elbowK);
    if (d) { ctx.fillStyle = '#7aa7ff'; ctx.fillText('▲', X(d.k) - 6, YJ(d.inertia) - 6); }
  }
  if (info && S.autoK.enabled) {
    const d = sweepData.find((x) => x.k === info.k);
    if (d && d.silhouette !== null) { ctx.fillStyle = '#F6BD16'; ctx.fillText('★', X(d.k) - 6, YS(d.silhouette) - 6); }
  }
}

$('chart-k').addEventListener('click', (ev) => {
  if (!kChartGeom) return;
  const rect = ev.currentTarget.getBoundingClientRect();
  const x = ev.clientX - rect.left;
  let best = null, bd = 1e9;
  for (let k = Math.max(2, kChartGeom.kmin); k <= kChartGeom.kmax; k++) {
    const d = Math.abs(kChartGeom.X(k) - x);
    if (d < bd) { bd = d; best = k; }
  }
  if (best && best !== S.k) setK(best);
});

let sweepTimer = null;
function refreshSweep() {
  clearTimeout(sweepTimer);
  sweepTimer = setTimeout(async () => {
    try {
      const r = await api('/api/sweep?k_max=12');
      if (S && r.version === S.version) { sweepData = r.sweep; drawKChart(); }
    } catch (e) { /* 下一次狀態更新會再試 */ }
  }, 250);
}

// ------------------------------------------------------------ 側邊面板

function trackMeta(t) {
  return `${t.key ?? '?'} · ${fmt(t.bpm, 1)} BPM · E ${t.energy === null ? '?' : fmt(t.energy, 2)}`;
}

function renderNow() {
  const el = $('now');
  const t = S.nowPlaying && S.tracks.find((x) => x.id === S.nowPlaying);
  if (!t) {
    el.className = 'card muted';
    el.textContent = '在 3D 空間裡點一首歌，或從下面搜尋';
    return;
  }
  el.className = 'card';
  const chip = t.color !== undefined
    ? `<span class="chip" style="background:${colorOf(t.color)}">${esc(clusterName(t.color))}</span>` : '';
  el.innerHTML = `<b>${esc(t.title)}</b> ${chip}<br><span class="muted small">${esc(t.artist)}　${esc(t.genre)}</span><br>`
    + `<span class="small">${t.key} (${esc(t.keyName)}) · ${fmt(t.bpm, 1)} BPM · 能量 ${t.energy === null ? '未計算' : fmt(t.energy, 2)}</span>`;
}

function renderStats() {
  $('st-k').textContent = S.k;
  $('st-n').textContent = S.activeCount + (S.unanalyzedCount ? `（另有 ${S.unanalyzedCount} 首未分析）` : '');
  $('st-j').textContent = fmt(S.inertia, 2);
  $('st-sil').textContent = fmt(S.silhouette, 3);
  const k = $('k');
  k.max = Math.max(2, Math.min(12, S.activeCount));
  if (document.activeElement !== k) { k.value = S.k; $('k-out').textContent = S.k; }
  $('frame').max = Math.max(0, S.history.length - 1);
}

function renderLegend() {
  const el = $('legend');
  el.innerHTML = '';
  for (const c of [...S.centroids].sort((a, b) => a.color - b.color)) {
    const d = document.createElement('div');
    d.innerHTML = `<span style="color:${colorOf(c.color)}">●</span> ${esc(c.name)}　<span class="muted">${c.size} 首</span>`;
    el.appendChild(d);
  }
}

function renderClusters() {
  const ul = $('cluster-list');
  ul.innerHTML = '';
  const cur = S.nowPlaying && S.tracks.find((t) => t.id === S.nowPlaying);
  for (const c of [...S.centroids].sort((a, b) => b.size - a.size)) {
    const li = document.createElement('li');
    if (cur && cur.color === c.color) li.className = 'mine';
    li.innerHTML = `<span class="dot" style="background:${colorOf(c.color)}"></span>`
      + `<span class="t">${esc(c.name)}<span class="sub">${esc(c.subtitle)}</span></span>`
      + `<span class="m">${cur && cur.color === c.color ? '正在播' : ''}</span>`;
    ul.appendChild(li);
  }
}

function renderAutoK() {
  const a = S.autoK || {};
  const box = $('auto-k');
  box.checked = !!a.enabled;
  const el = $('auto-info');
  const info = a.info;
  if (!a.enabled || !info) { el.hidden = true; return; }
  el.hidden = false;
  const [lo, hi] = info.range;
  let html = `自動選了 <b>k = ${info.k}</b>：在 k = ${lo}～${hi} 之間比較`
    + `（上限讓每群平均至少 ${a.tracksPerCluster} 首）。`
    + `輪廓係數最高的是 k = ${info.bestK}（${fmt(info.bestSilhouette, 3)}）`;
  if (info.k !== info.bestK) {
    html += `，k = ${info.k} 的 ${fmt(info.silhouette, 3)} 只差不到 ${a.tol}，所以取比較少的群`;
  }
  html += '。';
  if (info.elbowK) html += ` 手肘法指向 k = ${info.elbowK}${info.elbowK === info.k ? '，兩種方法一致' : ''}。`;
  if (info.kept) html += `<br>加歌後重新評估：其他 k 沒有明顯比較好，維持 k = ${S.k}。`;
  el.innerHTML = html;
}

function renderEvent() {
  const e = S.lastEvent || {};
  const el = $('event');
  if (e.type === 'add') {
    el.className = 'card small';
    let html = `新增 <b>${(e.added || []).length}</b> 首 → <b>熱啟動</b>（沿用舊中心）${e.iterations} 次迭代收斂，原本的歌有 <b>${e.changedWarm ?? 0}</b> 首換群。`;
    if (e.coldIterations !== undefined) {
      html += `<br><span class="muted">對照組，從頭<b>冷啟動</b>：${e.coldIterations} 次迭代，對齊顏色後仍有 ${e.changedColdAligned} 首換群；`
        + `如果不做顏色對齊，畫面上會有 ${e.changedColdRaw} 首變色。</span>`;
    }
    if (e.autoKChanged) html += `<br>自動選 k：重新評估後從 k = ${e.autoKChanged[0]} 改成 ${e.autoKChanged[1]}。`;
    el.innerHTML = html;
  } else if (e.type) {
    const names = { init: '初始分群', set_k: `改成 k = ${S.k}`, rerun: '重新冷啟動', params: '調整空間權重', auto_k: `自動選 k = ${S.k}` };
    el.className = 'card small muted';
    el.textContent = `${names[e.type] || e.type}（${e.mode === 'warm' ? '熱啟動' : '冷啟動 k-means++'}）：${e.iterations} 次迭代收斂，J = ${fmt(e.inertia, 2)}`;
  }
}

function syncParamInputs() {
  const p = S.params;
  const set = (id, v, d) => {
    const el = $(id);
    if (document.activeElement !== el) el.value = v;
    $(id + '-out').textContent = fmt(v, d);
  };
  set('p-energy', p.energy_scale, 1);
  set('p-bpm', p.bpm_scale, 1);
  set('p-r0', p.r0, 1);
  $('p-fold').checked = p.fold_bpm;
}

const deckName = (g) => (g ? g.replace(/^\[Channel(\d+)\]$/, 'Deck $1') : '');

function renderMixxx() {
  // 推薦、載入、接歌助手都搬進 Mixxx 介面了，網頁只顯示連線狀態
  const m = S.mixxx || { enabled: false };
  const pill = $('mixxx-pill');
  pill.hidden = !m.enabled;
  if (!m.enabled) return;
  pill.textContent = m.connected ? 'Mixxx 已連線' : 'Mixxx 未連線';
  pill.className = 'pill ' + (m.connected ? 'ok' : 'bad');
  pill.title = m.error || (m.connected ? '分群圖、推薦、接歌助手都在 Mixxx 的 K-MEANS 面板裡' : '啟動改過的 Mixxx 之後會自動連線');
}

// ------------------------------------------------------------ 套用狀態

function renderEnergyNote() {
  const el = $('energy-note');
  if (!el || !S || (info && info.demo)) { if (el) el.hidden = true; return; }
  const n = S.tracks.length;
  const miss = S.tracks.filter((t) => t.energy === null).length;
  el.hidden = miss === 0;
  el.textContent = miss === n
    ? `全部 ${n} 首都沒有能量值，一律當作 0.5，所以半徑都一樣。請到 Mixxx 曲庫的「分析」頁，選「k-means：能量」再按分析。`
    : `${miss} / ${n} 首沒有能量值（當作 0.5）。到 Mixxx 曲庫的「分析」頁選「k-means：能量」補算。`;
}

function applyState(s) {
  if (S && s.version === S.version && s.nowPlaying === S.nowPlaying) {
    // 只有 Mixxx 的連線或 deck 狀態變了：不用重畫 3D
    if (JSON.stringify(s.mixxx) !== JSON.stringify(S.mixxx)) {
      S.mixxx = s.mixxx;
      renderMixxx();
    }
    return;
  }
  const now = performance.now();
  const wasPlaying = !!playTimer;
  if (wasPlaying) { clearInterval(playTimer); playTimer = null; $('btn-play').textContent = '播放迭代過程'; $('btn-play').classList.remove('active'); }
  const prevVersion = S ? S.version : -1;
  S = s;
  buildGrid();
  syncPoints(now);
  syncCentroids(now);
  showFrame(S.history.length - 1);
  drawLinks();
  linkGroup.visible = $('v-links').checked;
  renderNow(); renderStats(); renderLegend(); renderEvent(); syncParamInputs(); renderMixxx();
  renderClusters(); renderAutoK(); renderEnergyNote();
  if (S.version !== prevVersion) refreshSweep();
  drawKChart();
}

// ------------------------------------------------------------ API

async function api(path, body) {
  const opt = body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
  const r = await fetch(path, opt);
  if (!r.ok) {
    let msg = await r.text();
    try { msg = JSON.parse(msg).detail || msg; } catch (e) { /* 保留原文 */ }
    throw new Error(msg);
  }
  return r.json();
}

async function call(path, body) {
  try {
    const s = await api(path, body ?? {});
    applyState(s);
    return s;
  } catch (e) {
    toast(e.message);
  }
}

const setNow = (id) => call('/api/now_playing', { id });
const setK = (k) => call('/api/k', { k });

let toastTimer = null;
function toast(msg) {
  const el = $('toast');
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 3500);
}

function connect() {
  const ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`);
  const pill = $('conn');
  ws.onopen = () => { pill.textContent = '即時連線'; pill.className = 'pill ok'; };
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.type === 'state') applyState(msg.state);
  };
  ws.onclose = () => {
    pill.textContent = '已斷線，重試中'; pill.className = 'pill bad';
    setTimeout(connect, 1500);
  };
}

// ------------------------------------------------------------ 互動

$('k').addEventListener('input', (e) => { $('k-out').textContent = e.target.value; });
$('k').addEventListener('change', (e) => setK(Number(e.target.value)));
$('auto-k').addEventListener('change', (e) => call('/api/auto_k', { enabled: e.target.checked }));
$('btn-rerun').onclick = async () => {
  // 冷啟動後直接播放整個過程：從 k-means++ 的起始中心一路收斂
  const s = await call('/api/rerun', {});
  if (s) play();
};
$('btn-play').onclick = play;
$('frame').addEventListener('input', (e) => {
  if (playTimer) { clearInterval(playTimer); playTimer = null; $('btn-play').textContent = '播放迭代過程'; $('btn-play').classList.remove('active'); }
  showFrame(Number(e.target.value));
});
$('show-assign').addEventListener('change', () => showFrame(currentFrame, false));

let paramTimer = null;
function sendParams() {
  clearTimeout(paramTimer);
  paramTimer = setTimeout(() => call('/api/params', {
    energy_scale: Number($('p-energy').value),
    bpm_scale: Number($('p-bpm').value),
    r0: Number($('p-r0').value),
    fold_bpm: $('p-fold').checked,
  }), 220);
}
for (const [id, d] of [['p-energy', 1], ['p-bpm', 1], ['p-r0', 1]]) {
  $(id).addEventListener('input', (e) => { $(id + '-out').textContent = fmt(e.target.value, d); sendParams(); });
}
$('p-fold').addEventListener('change', sendParams);

$('v-centroids').addEventListener('change', (e) => { centroidGroup.visible = e.target.checked; });
$('v-links').addEventListener('change', (e) => { linkGroup.visible = e.target.checked && !playTimer; });
$('v-grid').addEventListener('change', (e) => { gridGroup.visible = e.target.checked; });
$('v-rotate').addEventListener('change', (e) => { controls.autoRotate = e.target.checked; });

// 滑鼠：懸停看資訊、點一下設為正在播
const raycaster = new THREE.Raycaster();
const mouse = new THREE.Vector2();
let downAt = null;
function pick(ev) {
  const rect = renderer.domElement.getBoundingClientRect();
  mouse.x = ((ev.clientX - rect.left) / rect.width) * 2 - 1;
  mouse.y = -((ev.clientY - rect.top) / rect.height) * 2 + 1;
  raycaster.setFromCamera(mouse, camera);
  const hits = raycaster.intersectObjects([meshA, meshB].filter(Boolean), false);
  if (!hits.length) return null;
  const h = hits[0];
  return pts.find((p) => p.mesh === h.object && p.inst === h.instanceId) || null;
}
renderer.domElement.addEventListener('pointermove', (ev) => {
  const tip = $('tooltip');
  const p = S && pick(ev);
  if (!p) { tip.hidden = true; renderer.domElement.style.cursor = ''; return; }
  renderer.domElement.style.cursor = 'pointer';
  const t = S.tracks.find((x) => x.id === p.id);
  tip.hidden = false;
  tip.innerHTML = `<b>${esc(t.title)}</b><br><span class="muted">${esc(t.artist)}　${esc(t.genre)}</span><br>`
    + `${t.key} (${esc(t.keyName)}) · ${fmt(t.bpm, 1)} BPM<br>能量 ${t.energy === null ? '未計算（用 0.5）' : fmt(t.energy, 2)}`
    + `<br><span style="color:${colorOf(t.color)}">● ${esc(clusterName(t.color))}</span>`;
  const rect = wrap.getBoundingClientRect();
  tip.style.left = `${Math.min(ev.clientX - rect.left + 14, rect.width - 270)}px`;
  tip.style.top = `${ev.clientY - rect.top + 14}px`;
});
renderer.domElement.addEventListener('pointerdown', (ev) => { downAt = [ev.clientX, ev.clientY]; });
renderer.domElement.addEventListener('pointerup', (ev) => {
  if (!downAt || Math.hypot(ev.clientX - downAt[0], ev.clientY - downAt[1]) > 5) return;
  const p = S && pick(ev);
  if (p) setNow(p.id);
});
renderer.domElement.addEventListener('pointerleave', () => { $('tooltip').hidden = true; });

// ------------------------------------------------------------ 動畫迴圈

const worldPos = new THREE.Vector3();
function shortestAngle(a) { return Math.atan2(Math.sin(a), Math.cos(a)); }

function animate(now) {
  requestAnimationFrame(animate);
  controls.update();
  updatePointMatrices(now);
  updateCentroids(now);

  const cur = S && S.nowPlaying && ptById.get(S.nowPlaying);
  if (cur) {
    // 方案二：讓正在播的歌的方位角對準鏡頭
    if ($('v-lock').checked) {
      const a = Math.atan2(cur.cur.x, cur.cur.z);
      const c = Math.atan2(camera.position.x - controls.target.x, camera.position.z - controls.target.z);
      world.rotation.y += shortestAngle(c - a - world.rotation.y) * 0.08;
    }
    world.updateMatrixWorld();
    worldPos.copy(cur.cur);
    world.localToWorld(worldPos);
    halo.position.copy(worldPos);
    halo.quaternion.copy(camera.quaternion);
    const pulse = 1 + 0.15 * Math.sin(now / 250);
    halo.scale.setScalar(pulse);
    halo.visible = true;
  } else {
    halo.visible = false;
  }
  renderer.render(scene, camera);
  labelRenderer.render(scene, camera);
}
requestAnimationFrame(animate);

// ------------------------------------------------------------ 啟動

(async () => {
  try {
    info = await api('/api/info');
    $('source').textContent = info.demo ? '示範資料（隨機產生的曲目）' : `Mixxx 曲庫：${info.db}${info.watch ? '（自動偵測中）' : ''}`;
  } catch (e) {
    $('source').textContent = '無法連到後端';
  }
  connect();
})();
window.addEventListener('resize', () => { drawJChart(); drawKChart(); });
