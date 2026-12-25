// 3D view of the breadboard build. Every position comes from instrument_layout.py; this file only draws.
// Units are millimetres. Layout axes: x right, y away from the player, z up.
import * as THREE from 'three';
import {OrbitControls} from './OrbitControls.js';
import {RoomEnvironment} from './RoomEnvironment.js';

const V = (x, y, z) => new THREE.Vector3(x, z, -y);
const BB = {w: 165.1, d: 54.6, top: 8.5, slab: 5, gap: 1.6};
const LP_Z = 10.15;                                  // the LaunchPads stand on their lower headers
const LED_COLOR = {green: '#36e04a', red: '#ff3226', yellow: '#ffc61a'};
const METAL = '#c9cdd0', INK = '#20272a';
const LONG = '#ff5a48', SHORT = '#3f8cff';           // LED legs: long (+) and short (−), same colours in the page

export async function create3D(box, api) {
  const data = await (await fetch('/layout')).json();
  const renderer = new THREE.WebGLRenderer({antialias: true, powerPreference: 'high-performance'});
  renderer.shadowMap.enabled = true;
  renderer.toneMapping = THREE.NeutralToneMapping;
  box.prepend(renderer.domElement);

  const scene = new THREE.Scene();
  scene.background = new THREE.Color('#6d7d83');
  scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture;
  scene.environmentIntensity = 0.42;
  const sun = new THREE.DirectionalLight('#fff6e8', 1.9);
  sun.position.copy(V(-130, -60, 300));
  sun.target.position.copy(V(0, 45, 0));
  sun.castShadow = true;
  sun.shadow.mapSize.set(4096, 4096);
  sun.shadow.normalBias = 0.35;
  Object.assign(sun.shadow.camera, {left: -200, right: 200, top: 150, bottom: -150, near: 50, far: 520});
  scene.add(sun, sun.target);
  const table = new THREE.Mesh(new THREE.PlaneGeometry(2400, 2400), new THREE.ShadowMaterial({opacity: 0.32}));
  table.rotation.x = -Math.PI / 2;
  table.receiveShadow = true;
  scene.add(table);

  // ---------------------------------------------------------------- helpers
  const maxAniso = renderer.capabilities.getMaxAnisotropy();
  function canvasTexture(w, h, scale, paint) {
    const c = document.createElement('canvas');
    c.width = Math.round(w * scale); c.height = Math.round(h * scale);
    const g = c.getContext('2d');
    g.scale(c.width / w, c.height / h);
    paint(g);
    const t = new THREE.CanvasTexture(c);
    t.colorSpace = THREE.SRGBColorSpace;
    t.anisotropy = maxAniso;
    return t;
  }
  // Boxes and cylinders are collected into two meshes per part (plastic and metal).
  const PLASTIC = new THREE.MeshStandardMaterial({vertexColors: true, roughness: 0.55});
  const METALLIC = new THREE.MeshStandardMaterial({vertexColors: true, roughness: 0.3, metalness: 0.85});
  class Batch {
    constructor() { this.p = []; this.n = []; this.c = []; }
    add(geometry, color, matrix) {
      const g = geometry.index ? geometry.toNonIndexed() : geometry.clone();
      if (matrix) g.applyMatrix4(matrix);
      const c = new THREE.Color(color), n = g.attributes.position.count;
      for (const x of g.attributes.position.array) this.p.push(x);
      for (const x of g.attributes.normal.array) this.n.push(x);
      for (let i = 0; i < n; i++) this.c.push(c.r, c.g, c.b);
    }
    mesh(material) {
      const g = new THREE.BufferGeometry();
      g.setAttribute('position', new THREE.Float32BufferAttribute(this.p, 3));
      g.setAttribute('normal', new THREE.Float32BufferAttribute(this.n, 3));
      g.setAttribute('color', new THREE.Float32BufferAttribute(this.c, 3));
      const m = new THREE.Mesh(g, material);
      m.castShadow = m.receiveShadow = true;
      return m;
    }
  }
  let plastic = new Batch(), metal = new Batch(), root = scene;
  const groups = new Map();                           // id of a part or wire -> its group, for the Build tab
  function flush() {                                  // batches -> meshes in the current group
    if (plastic.p.length) root.add(plastic.mesh(PLASTIC));
    if (metal.p.length) root.add(metal.mesh(METALLIC));
    plastic = new Batch(); metal = new Batch();
  }
  function grouped(id, draw) {
    root = new THREE.Group();
    scene.add(root);
    groups.set(id, root);
    const result = draw();
    flush();
    root = scene;
    return result;
  }
  const shown = o => { for (; o; o = o.parent) if (!o.visible) return false; return true; };
  const at = (x, y, z) => new THREE.Matrix4().makeTranslation(V(x, y, z));
  const block = (batch, x, y, z0, w, d, h, color) => batch.add(new THREE.BoxGeometry(w, h, d), color, at(x, y, z0 + h / 2));
  const drum = (batch, x, y, z0, r, h, color, n = 28) => batch.add(new THREE.CylinderGeometry(r, r, h, n), color, at(x, y, z0 + h / 2));
  function rod(batch, a, b, r, color) {
    const d = b.clone().sub(a), q = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), d.clone().normalize());
    batch.add(new THREE.CylinderGeometry(r, r, d.length(), 8), color,
      new THREE.Matrix4().compose(a.clone().add(b).multiplyScalar(0.5), q, new THREE.Vector3(1, 1, 1)));
  }
  const clickable = [], pickable = [];                // buttons / things that show information
  const items = new Map();                            // id -> {nets, text, ...}
  function hitBox(id, x, y, z, w, d, h) {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), new THREE.MeshBasicMaterial({visible: false}));
    m.position.copy(V(x, y, z + h / 2));
    m.userData.id = id;
    root.add(m);
    pickable.push(m);
    return m;
  }

  // ---------------------------------------------------------------- breadboards
  const lps = Object.entries(data.lp);
  const stickers = {BB1: [], BB2: []}, signs = {BB1: [], BB2: []};
  for (const p of data.parts) {
    const bb = p.holes[0].slice(0, 3), cx = data.bb[bb];
    if (p.id === 'LED_FREE') stickers[bb].push([(p.at[0][0] + p.at[1][0]) / 2 - cx, 4.6, p.label]);
    if (p.type === 'buzzer') stickers[bb].push([(p.at[0][0] + p.at[1][0]) / 2 - cx, -7.6, p.label]);
    if (p.type === 'button' || p.type === 'key') stickers[bb].push([p.at[0][0] - 1.35 * 2.54 - cx, p.at[0][1], p.label, 2.1]);
    if (p.type === 'led') p.at.forEach((q, i) => signs[bb].push([q[0] - cx, q[1] - 1.27, i]));
  }
  for (const [bb, cx] of Object.entries(data.bb)) {
    const tex = canvasTexture(BB.w, BB.d, 13, g => {
      g.fillStyle = '#efede4'; g.fillRect(0, 0, BB.w, BB.d);
      const X = c => BB.w / 2 + (c - 32) * 2.54, Y = y => BB.d / 2 - y;
      for (const [r, y] of Object.entries(data.rails)) {
        g.strokeStyle = r[1] === '+' ? '#d4473e' : '#3b6fc4'; g.lineWidth = 0.35;
        const ly = Y(y) + (r[1] === '+' ? -1.45 : 1.45);
        g.beginPath(); g.moveTo(X(3) - 1.5, ly); g.lineTo(X(31) + 1.5, ly); g.moveTo(X(33) - 1.5, ly); g.lineTo(X(61) + 1.5, ly); g.stroke();
      }
      const hole = (x, y) => {
        g.fillStyle = '#d2cfc3'; g.fillRect(x - 0.75, y - 0.75, 1.5, 1.5);
        g.fillStyle = '#34393a'; g.fillRect(x - 0.48, y - 0.48, 0.96, 0.96);
      };
      for (let c = 1; c <= 63; c++) for (const y of Object.values(data.rows)) hole(X(c), Y(y));
      for (const c of data.railCols) for (const y of Object.values(data.rails)) hole(X(c), Y(y));
      g.fillStyle = '#6b706d'; g.textAlign = 'center'; g.textBaseline = 'middle'; g.font = '1.7px Arial';
      for (let c = 1; c <= 63; c++) if (c === 1 || c % 5 === 0) for (const y of [16.4, -16.4]) g.fillText(c, X(c), Y(y));
      for (const [r, y] of Object.entries(data.rows)) for (const x of [X(1) - 2.3, X(63) + 2.3]) g.fillText(r, x, Y(y));
      const label = (x, y, t, w, size = 1.75) => {
        g.fillStyle = '#fffef9'; g.strokeStyle = '#aaa99f'; g.lineWidth = 0.12;
        g.fillRect(x - w / 2, y - 1.15, w, 2.3); g.strokeRect(x - w / 2, y - 1.15, w, 2.3);
        g.fillStyle = '#1d2629'; g.font = `bold ${size}px Arial`; g.fillText(t, x, y + 0.08);
      };
      for (const [r, y] of Object.entries(data.rails)) {
        const t = data.railNames[bb][r];
        for (const at of [4.6, BB.w - 4.6]) label(at, Y(y), t, 8.2);
      }
      for (const [x, y, t, size = 1.75] of stickers[bb]) label(BB.w / 2 + x, Y(y), t, t.length * size * 0.72 + 1, size);
      for (const [x, y, short] of signs[bb]) {         // + at the long leg, − at the short leg of every LED
        g.fillStyle = short ? '#1e62c8' : '#cf2317';
        g.fillRect(BB.w / 2 + x - 0.5, Y(y) - 0.13, 1, 0.26);
        if (!short) g.fillRect(BB.w / 2 + x - 0.13, Y(y) - 0.45, 0.26, 0.9);
      }
    });
    const body = '#e6e3d8', half = BB.d / 2 - BB.gap;
    block(plastic, cx, 0, 0, BB.w, BB.d, BB.slab, body);
    for (const s of [1, -1]) {
      block(plastic, cx, s * (BB.gap + half / 2), BB.slab, BB.w, half, BB.top - BB.slab - 0.02, body);
      const g = new THREE.PlaneGeometry(BB.w, half), uv = g.attributes.uv;
      for (let i = 0; i < uv.count; i++) uv.setY(i, (BB.d / 2 + s * (BB.gap + half / 2) + (uv.getY(i) - 0.5) * half) / BB.d);
      const top = new THREE.Mesh(g, new THREE.MeshStandardMaterial({map: tex, roughness: 0.75}));
      top.rotation.x = -Math.PI / 2;
      top.position.copy(V(cx, s * (BB.gap + half / 2), BB.top));
      top.receiveShadow = true;
      scene.add(top);
    }
  }

  flush();

  // ---------------------------------------------------------------- LaunchPads (TI board data)
  const B = data.board;
  const silk = canvasTexture(B.w, B.h, 24, g => {
    g.translate(0, B.h); g.scale(1, -1);
    g.fillStyle = '#ad1a20'; g.fillRect(0, 0, B.w, B.h);
    const trace = (a, close) => { g.beginPath(); for (let i = 0; i < a.length; i += 2) g.lineTo(a[i], a[i + 1]); if (close) g.closePath(); };
    g.fillStyle = '#d9b757';
    for (const p of B.pads) { trace(p, true); g.fill(); }
    g.strokeStyle = g.fillStyle = '#f6f3ee'; g.lineCap = g.lineJoin = 'round';
    for (const [w, p] of B.silk) { g.lineWidth = w; trace(p); g.stroke(); }
    for (const p of B.fill) { trace(p, true); g.fill(); }
    g.fillStyle = '#4b5458';
    for (const [x, y] of [[2.54, 2.54], [55.88, 2.54], [2.54, 76.2], [55.88, 76.2]]) { g.beginPath(); g.arc(x, y, 1.6, 0, 7); g.fill(); }
  });
  const chipText = canvasTexture(24, 5, 24, g => {
    g.fillStyle = '#1c1c1e'; g.fillRect(0, 0, 24, 5); g.fillStyle = '#c5c8c9';
    g.font = '1.9px Arial'; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText('MSP430G2553', 12, 2.6);
  });
  function hull(boxes) {                              // convex boxes from the Python model -> one geometry
    const p = [], c = [], col = new THREE.Color();
    for (const b of boxes) {
      col.set(b.c);
      for (const f of b.f) for (let k = 1; k + 1 < f.length; k++) for (const i of [f[0], f[k], f[k + 1]]) {
        p.push(b.p[3 * i], b.p[3 * i + 2], -b.p[3 * i + 1]);
        c.push(col.r, col.g, col.b);
      }
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(p, 3));
    g.setAttribute('color', new THREE.Float32BufferAttribute(c, 3));
    g.computeVertexNormals();
    return g;
  }
  const side = {};
  let jumperMarks = [];
  lps.forEach(([lp, [x, y]], n) => {
    const group = new THREE.Group();
    group.position.copy(V(x, y, LP_Z));
    scene.add(group);
    const shape = new THREE.Shape(B.outline.map(([a, b]) => new THREE.Vector2(a, b)));
    const pcb = new THREE.Mesh(new THREE.ExtrudeGeometry(shape, {depth: B.t, bevelEnabled: false}),
      new THREE.MeshStandardMaterial({color: '#7a1519', roughness: 0.6}));
    pcb.rotation.x = -Math.PI / 2; pcb.position.y = -B.t - 0.01;
    const face = new THREE.ShapeGeometry(shape), uv = face.attributes.uv, pos = face.attributes.position;
    for (let i = 0; i < uv.count; i++) uv.setXY(i, pos.getX(i) / B.w, pos.getY(i) / B.h);
    const top = new THREE.Mesh(face, new THREE.MeshStandardMaterial({map: silk, roughness: 0.45}));
    top.rotation.x = -Math.PI / 2;
    const buckets = {off: [], rest: [], S1: [], S1up: [], S1down: [], S2: [], D1: [], D2: []};
    for (const b of data.launchpad) {
      if (b.shunt && data.removed[lp].includes(b.shunt)) { buckets.off.push(b); continue; }
      const lens = b.role && b.role[0] === 'lens' && b.role[1];
      if (lens === 'D1' || lens === 'D2') buckets[lens].push(b);
      else if (b.g === 'S1') buckets[b.only ? (b.only[1] ? 'S1down' : 'S1up') : 'S1'].push(b);
      else if (b.g === 'S2') { if (!b.only || !b.only[1]) buckets.S2.push(b); }
      else if (!b.only || !b.only[1]) buckets.rest.push(b);
    }
    const mesh = (boxes, extra) => {
      const m = new THREE.Mesh(hull(boxes), new THREE.MeshStandardMaterial({vertexColors: true, roughness: 0.42, metalness: 0.15, ...extra}));
      m.castShadow = m.receiveShadow = true;
      group.add(m);
      return m;
    };
    mesh(buckets.rest);
    const off = mesh(buckets.off, {emissive: '#ffb020', emissiveIntensity: 0.55});     // jumpers to take off, only seen in the Build tab
    off.visible = false;
    groups.set('JUMPERS', off);
    jumperMarks = data.removed[lp].map(name => {
      const p = buckets.off.filter(b => b.shunt === name).flatMap(b => b.p), mean = k => p.filter((_, i) => i % 3 === k).reduce((a, v) => a + v, 0) / (p.length / 3);
      return [x + mean(0), y + mean(1), LP_Z + mean(2) + 3, name];
    });
    const name = data.s1[lp];
    const s1 = [mesh(buckets.S1), mesh(buckets.S1up), mesh(buckets.S1down)];
    s1[2].visible = false;
    side[name] = {up: s1[1], down: s1[2]};
    for (const m of s1) { m.userData = {button: name, id: `S1${n}`}; clickable.push(m); }
    items.set(`S1${n}`, {nets: [], text: `LaunchPad button S1 (P1.3), same as ${name.toUpperCase()}`});
    const s2 = mesh(buckets.S2);
    s2.userData = {rst: n, id: `S2${n}`};
    clickable.push(s2);
    items.set(`S2${n}`, {nets: [], text: 'LaunchPad button S2: reset'});
    for (const ref of ['D1', 'D2']) mesh(buckets[ref], {vertexColors: false, color: '#dfe3dc'});   // on-board LEDs, jumpers off
    const text = new THREE.Mesh(new THREE.PlaneGeometry(20, 4.2), new THREE.MeshStandardMaterial({map: chipText, roughness: 0.6}));
    text.rotation.set(-Math.PI / 2, 0, Math.PI / 2);
    text.position.copy(V(29.21, 25.4, 6.66));
    group.add(pcb, top, text);
    pcb.castShadow = top.receiveShadow = true;
  });

  // ---------------------------------------------------------------- writing on the table
  Object.entries(data.bb).forEach(([bb, cx]) => {
    const t = canvasTexture(150, 9, 12, g => {
      g.fillStyle = '#f3f6f6'; g.textBaseline = 'middle'; g.textAlign = 'center'; g.font = '600 6px system-ui, Arial';
      g.fillText(data.captions[bb], 75, 4.8);
    });
    const m = new THREE.Mesh(new THREE.PlaneGeometry(150, 9), new THREE.MeshBasicMaterial({map: t, transparent: true, depthWrite: false}));
    m.rotation.x = -Math.PI / 2;
    m.position.copy(V(cx, -37, 0.1));
    scene.add(m);
  });

  // ---------------------------------------------------------------- parts on the breadboards
  const leds = [], caps = {}, buttonCaps = {game: [], rec: [], play: []}, rings = [];
  const Z = BB.top;
  const lens = new Batch(), rim = new THREE.Shape();
  rim.absarc(0, 0, 2.9, 0.56, 2 * Math.PI - 0.56);    // the rim is flat on the side of the short leg
  rim.closePath();
  lens.add(new THREE.ExtrudeGeometry(rim, {depth: 1, bevelEnabled: false, curveSegments: 36}), '#fff', new THREE.Matrix4().makeRotationX(-Math.PI / 2));
  drum(lens, 0, 0, 1, 2.5, 3.6, '#fff');
  lens.add(new THREE.SphereGeometry(2.5, 28, 12, 0, 7, 0, Math.PI / 2), '#fff', at(0, 0, 4.6));
  const lensGeometry = lens.mesh(PLASTIC).geometry;
  const glowTexture = canvasTexture(64, 64, 2, g => {
    const r = g.createRadialGradient(32, 32, 0, 32, 32, 32);
    r.addColorStop(0, 'rgba(255,255,255,1)'); r.addColorStop(0.25, 'rgba(255,255,255,.55)'); r.addColorStop(1, 'rgba(255,255,255,0)');
    g.fillStyle = r; g.fillRect(0, 0, 64, 64);
  });
  const dark = c => { const k = new THREE.Color(c); return 0.3 * k.r + 0.59 * k.g + 0.11 * k.b < 0.32; };

  function axial(p) {                                 // leads and centre line of a resistor
    const [a, b] = p.at, zc = Z + 1.9, L = Math.hypot(b[0] - a[0], b[1] - a[1]);
    const P0 = V(a[0], a[1], zc), P1 = V(b[0], b[1], zc);
    rod(metal, V(a[0], a[1], Z - 1), P0, 0.3, METAL); rod(metal, V(b[0], b[1], Z - 1), P1, 0.3, METAL); rod(metal, P0, P1, 0.3, METAL);
    const dir = P1.clone().sub(P0).normalize(), mid = P0.clone().add(P1).multiplyScalar(0.5);
    const along = (t, len, r, color) => rod(plastic, mid.clone().addScaledVector(dir, t - len / 2), mid.clone().addScaledVector(dir, t + len / 2), r, color);
    hitBox(p.id, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2, Z, Math.abs(b[0] - a[0]) + 2.2, Math.abs(b[1] - a[1]) + 2.2, 3.4);
    return [along, L];
  }
  function resistor(p) {
    const [along, L] = axial(p), len = Math.min(6.2, L - 1.6), end = 1.5;
    along(0, len, 1, '#dcc397'); along(-(len - end) / 2, end, 1.22, '#dcc397'); along((len - end) / 2, end, 1.22, '#dcc397');
    const bands = {220: ['#c8302a', '#c8302a', '#7a4a21'], 1000: ['#7a4a21', '#17181a', '#c8302a']}[p.ohms];
    along(-(len - end) / 2, 0.55, 1.26, bands[0]); along(-0.7, 0.55, 1.05, bands[1]); along(0.5, 0.55, 1.05, bands[2]);
    along((len - end) / 2, 0.55, 1.26, '#c9a13b');
    return `${p.ohms === 1000 ? '1 kΩ' : p.ohms + ' Ω'} resistor`;
  }
  function led5(p) {
    const [a, c] = p.at, x = (a[0] + c[0]) / 2, y = a[1], z = Z + 5, color = LED_COLOR[p.color];
    rod(plastic, V(a[0], y, Z - 7.5), V(a[0], y, z), 0.32, LONG); rod(plastic, V(c[0], y, Z - 4), V(c[0], y, z), 0.32, SHORT);
    const m = new THREE.Mesh(lensGeometry, new THREE.MeshStandardMaterial({
      color: new THREE.Color(color).multiplyScalar(0.42), emissive: color, emissiveIntensity: 0, roughness: 0.22, transparent: true, opacity: 0.93}));
    m.position.copy(V(x, y, z));
    m.castShadow = true;
    const glow = new THREE.Sprite(new THREE.SpriteMaterial({map: glowTexture, color, transparent: true, opacity: 0, depthWrite: false}));
    glow.position.copy(V(x, y, z + 4.5)); glow.scale.set(26, 26, 1); glow.visible = false;
    root.add(m, glow);
    leds.push({i: p.led, m, glow, v: 0});
    hitBox(p.id, x, y, Z, 5.8, 5.8, 12.4);
    return `${p.color} LED${p.label ? ' for ' + p.label : ''}. Long leg (+, red) and short leg (−, blue)`;
  }
  function button(p) {                                // 6 x 6 mm, two legs
    const x = (p.at[0][0] + p.at[1][0]) / 2, y = p.at[0][1], big = p.type === 'key', capR = big ? 2.75 : 2.3, h = big ? 3.8 : 3;
    for (const [lx, ly] of p.at) rod(metal, V(lx, ly, Z - 4), V(lx, ly, Z + 0.6), 0.35, METAL);
    block(plastic, x, y, Z + 0.3, 6, 6, 3.3, '#24282a');
    block(metal, x, y, Z + 3.6, 5.7, 5.7, 0.25, '#aeb4b7');
    const cap = new THREE.Group(), shell = new THREE.Mesh(new THREE.CylinderGeometry(capR - 0.25, capR, h, 40), new THREE.MeshStandardMaterial({color: p.color, roughness: 0.38}));
    shell.position.y = h / 2;
    shell.castShadow = true;
    cap.add(shell);
    if (big) {
      const face = canvasTexture(10, 10, 20, g => {
        g.fillStyle = p.color; g.fillRect(0, 0, 10, 10);
        g.fillStyle = dark(p.color) ? '#ffffff' : '#1c2224'; g.textAlign = 'center'; g.textBaseline = 'middle';
        g.font = '700 6px ui-monospace, Menlo, monospace'; g.fillText(api.keyName(p.key), 5, 5.3);
      });
      const disc = new THREE.Mesh(new THREE.CircleGeometry(capR - 0.25, 40), new THREE.MeshStandardMaterial({map: face, roughness: 0.4}));
      disc.rotation.x = -Math.PI / 2; disc.position.y = h + 0.02;
      cap.add(disc);
    }
    cap.position.copy(V(x, y, Z + 3.85));
    root.add(cap);
    const hit = hitBox(p.id, x, y, Z, 8, 8, 9);
    Object.assign(hit.userData, big ? {key: p.key} : {button: p.button});
    clickable.push(hit);
    const entry = {cap, y0: cap.position.y, y: 0, goal: 0};
    if (big) caps[p.key] = entry; else buttonCaps[p.button].push(entry);
    return (big ? `Key ${p.key + 1}, ${p.key === 0 ? 'low ' : p.key === 7 ? 'high ' : ''}${p.label} (keyboard ${api.keyName(p.key)})`
      : `${p.label} button (keyboard ${api.buttonKey(p.button)})`) + '. Push button with two legs';
  }
  function buzzer(p) {
    const [x, y] = [0, 1].map(k => (p.at[0][k] + p.at[1][k]) / 2);
    drum(plastic, x, y, Z + 0.4, 6, 9, '#1d2022', 48);
    drum(plastic, x, y, Z + 9.4, 5.3, 0.3, '#2b2f31', 48);
    drum(plastic, x, y, Z + 9.7, 1.1, 0.05, '#050606');
    for (const [lx, ly] of p.at) rod(metal, V(lx, ly, Z - 1), V(lx, ly, Z + 0.6), 0.35, METAL);
    for (let k = 0; k < 3; k++) {
      const ring = new THREE.Mesh(new THREE.RingGeometry(0.93, 1, 56), new THREE.MeshBasicMaterial({color: '#ffffff', transparent: true, opacity: 0, side: 2, depthWrite: false}));
      ring.rotation.x = -Math.PI / 2;
      ring.position.copy(V(x, y, Z + 11));
      ring.visible = false;
      root.add(ring);
      rings.push({ring, k, flag: 1 << p.buzzer});
    }
    hitBox(p.id, x, y, Z, 12, 12, 10);
    return `Passive buzzer ${p.buzzer + 1}, from its timer output to ground`;
  }
  for (const p of data.parts) if (p.type === 'led') p.netA = data.wires.find(w => w.b === p.holes[0].replace(':h', ':j')).nets[0];
  for (const p of data.parts) {
    const title = grouped(p.id, () => ({resistor, led: led5, buzzer, key: button, button})[p.type](p));
    items.set(p.id, {nets: p.nets, text: `${title}: ${p.where.join(' to ')}`});
  }

  // ---------------------------------------------------------------- wires
  const wires = [];
  let rank = 0;
  for (const w of data.wires) grouped(w.id, () => {
    const pinA = w.a.startsWith('LP'), pinB = w.b.startsWith('LP'), [a, b] = w.at;
    const cap = (p, pin) => {                         // plug on a header pin or in a hole; returns where the wire leaves
      const z = pin ? LP_Z + 1.2 : Z, h = pin ? 13 : 9;
      block(plastic, p[0], p[1], z, 2.3, 2.3, h, INK);
      return z + h;
    };
    let pts, r = 0.72;
    if (!pinA && !pinB && !w.via) {                   // short link lying on the board
      const h = Z + (Math.hypot(a[0] - b[0], a[1] - b[1]) > 12 ? 9 : 2.6);
      const inner = t => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, h];
      pts = [[...a, Z - 1], [...a, h - 1.4], inner(0.2), inner(0.8), [...b, h - 1.4], [...b, Z - 1]];
      r = 0.6;
    } else {
      const za = cap(a, pinA), zb = cap(b, pinB);
      if (w.via) {                                    // through the gap between the two boards
        const x = b[0] < 0 ? -3 : 0.6;
        pts = [[...a, za], [...a, za + 5], [x, 42, 40], [x, 10, 27], [x, -10, 25], [...b, zb + 6], [...b, zb]];
      } else {
        const h = 31 + (rank++ % 6) * 3.4, m = t => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
        pts = [[...a, za], [...a, za + 4], [...m(0.35), h + 3], [...m(0.75), h], [...b, zb + 5], [...b, zb]];
      }
    }
    const curve = new THREE.CatmullRomCurve3(pts.map(p => V(...p)), false, 'centripetal');
    const mesh = new THREE.Mesh(new THREE.TubeGeometry(curve, pts.length * 14, r, 9),
      new THREE.MeshStandardMaterial({color: w.color, roughness: 0.45, emissive: w.color, emissiveIntensity: 0}));
    mesh.castShadow = true;
    mesh.userData.id = w.id;
    root.add(mesh);
    pickable.push(mesh);
    items.set(w.id, {nets: w.nets, text: `${w.name[0].toUpperCase() + w.name.slice(1)} wire: ${w.where.join(' to ')}`});
    wires.push({...w, mesh, on: 0,
      leds: data.parts.filter(p => p.type === 'led' && p.netA === w.nets[0]).map(p => p.led),
      voice: w.name === 'buzzer 1' ? 1 : w.name === 'buzzer 2' ? 2 : 0});
  });

  // ---------------------------------------------------------------- Build tab: only what is placed so far, the next part drops in
  const marks = new THREE.Group(), LABEL = 0.021;     // rings around the holes and their names
  scene.add(marks);
  const place = h => h.startsWith('LP') ? LP_Z + 10 : Z;
  function mark(x, y, z, text, color, left) {
    const ring = new THREE.Mesh(new THREE.TorusGeometry(1.25, 0.22, 10, 32), new THREE.MeshBasicMaterial({color, depthTest: false, transparent: true}));
    ring.rotation.x = -Math.PI / 2;
    ring.position.copy(V(x, y, z + 0.2));
    ring.renderOrder = 8;
    const pen = document.createElement('canvas').getContext('2d'), font = '600 14px system-ui, Arial';
    pen.font = font;
    const w = pen.measureText(text).width + 14, map = canvasTexture(w, 22, 3, g => {
      g.fillStyle = '#10181b'; g.beginPath(); g.roundRect(0, 0, w, 22, 5); g.fill();
      g.fillStyle = color; g.font = font; g.textBaseline = 'middle'; g.textAlign = 'center'; g.fillText(text, w / 2, 11.5);
    });
    const tag = new THREE.Sprite(new THREE.SpriteMaterial({map, sizeAttenuation: false, depthTest: false, toneMapped: false}));
    tag.scale.set(LABEL * w / 22, LABEL, 1);
    tag.center.set(left ? 1 + 10 / w : -10 / w, 0.5);
    tag.position.copy(ring.position);
    tag.renderOrder = 9;
    marks.add(ring, tag);
  }
  let building = null, still = matchMedia('(prefers-reduced-motion: reduce)');
  function build(state) {                             // {done: ids, now: id or null, focus: ids}; null = the finished circuit
    building = state;
    select(null);
    const done = state && new Set(state.done);
    for (const [id, g] of groups) { g.visible = id === 'JUMPERS' ? !!state && state.now === id : !state || done.has(id) || id === state.now; g.position.y = 0; }
    for (const w of wires) {                          // long wires in front would hide the place of the next part
      const faint = state && w.id !== state.now && w.a.startsWith('LP');
      Object.assign(w.mesh.material, {transparent: !!faint, opacity: faint ? 0.3 : 1, depthWrite: !faint});
      w.mesh.material.needsUpdate = true;
    }
    for (const m of marks.children) { m.material.map?.dispose(); m.material.dispose(); if (!m.isSprite) m.geometry.dispose(); }
    marks.clear();
    if (state) {
      const part = data.parts.find(p => p.id === state.now), wire = data.wires.find(w => w.id === state.now), it = part ?? wire;
      if (state.now === 'JUMPERS') jumperMarks.forEach(([x, y, z, name]) => mark(x, y, z, name, '#ffc04a', name !== 'J7' && name !== 'TXD'));
      if (it) {
        const holes = part ? part.holes : [wire.a, wire.b], [a, b] = it.at;
        [a, b].forEach((q, i) => mark(q[0], q[1], place(holes[i]), state.labels[i], part?.type === 'led' ? [LONG, SHORT][i] : '#ffe08a',
          Math.abs(a[0] - b[0]) > 1 ? q[0] === Math.min(a[0], b[0]) : false));
      }
      const spots = state.now === 'JUMPERS' ? jumperMarks : [...data.parts, ...data.wires].filter(p => p.id === state.now || !state.now && state.focus.includes(p.id)).flatMap(p => p.at);
      if (spots.length) {
        const x = spots.map(q => q[0]), y = spots.map(q => q[1]), [x0, x1, y0, y1] = [Math.min(...x), Math.max(...x), Math.min(...y), Math.max(...y)];
        fly({target: [(x0 + x1) / 2, (y0 + y1) / 2, 10], dir: [0, -0.62, 1], w: Math.max(54, x1 - x0 + 50), h: Math.max(36, (y1 - y0) * 0.95 + 34)});
      } else view('all');
    }
    dirty = true;
  }

  // ---------------------------------------------------------------- camera
  const camera = new THREE.PerspectiveCamera(30, 1, 10, 3000);
  const controls = new OrbitControls(camera, renderer.domElement);
  Object.assign(controls, {enableDamping: true, dampingFactor: 0.12, maxPolarAngle: 1.5, minDistance: 60, maxDistance: 1300, zoomToCursor: true});
  controls.keys = {};
  const VIEWS = {
    all: {target: [0, 44, 0], dir: [0, -0.74, 1], w: 214, h: 80},
    top: {target: [0, 54, 0], dir: [0, -0.001, 1], w: 200, h: 106},
    low: {target: [-83, 28, 6], dir: [-0.12, -0.72, 1], w: 88, h: 66},
    high: {target: [83, 28, 6], dir: [0.12, -0.72, 1], w: 88, h: 66},
  };
  let flight = null, current = 'all';
  const view = (name, jump) => fly(VIEWS[current = name], jump);
  function fly(v, jump) {
    const tan = Math.tan(camera.fov * Math.PI / 360);
    const dist = 1.04 * Math.max(v.h / tan, v.w / tan / camera.aspect);
    const target = V(...v.target), pos = target.clone().addScaledVector(V(...v.dir).normalize(), dist);
    if (jump) { camera.position.copy(pos); controls.target.copy(target); controls.update(); flight = null; }
    else flight = {t: 0, p0: camera.position.clone(), q0: controls.target.clone(), pos, target};
    dirty = true;
  }
  let dirty = true, moved = false;
  controls.addEventListener('change', () => { dirty = true; });
  controls.addEventListener('start', () => { flight = null; moved = true; });
  function resize() {
    const w = box.clientWidth, h = box.clientHeight;
    if (!w || !h) return;
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    renderer.setSize(w, h);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    if (!moved && !building) view(current, true);
    dirty = true;
  }
  new ResizeObserver(resize).observe(box);

  // ---------------------------------------------------------------- pointer
  const ray = new THREE.Raycaster(), mouse = new THREE.Vector2(), down = new Map();
  function pick(e, list) {
    const r = renderer.domElement.getBoundingClientRect();
    mouse.set((e.clientX - r.left) / r.width * 2 - 1, 1 - (e.clientY - r.top) / r.height * 2);
    ray.setFromCamera(mouse, camera);
    return ray.intersectObjects(list.filter(shown), false)[0]?.object.userData;
  }
  let everything = null;
  const all = () => everything ??= [...new Set([...clickable, ...pickable])];
  const act = (u, e, on) => {
    if (u.key !== undefined) api.pointer(u.key, e, on);
    else if (u.button) api.button(u.button, on);
    else if (on) api.reset(u.rst);
  };
  const isControl = u => u && (u.key !== undefined || u.button || u.rst !== undefined);
  box.addEventListener('pointerdown', e => {
    if (e.target !== renderer.domElement || e.button) return;
    const u = pick(e, all());
    if (isControl(u)) {                               // a button: keep the camera still
      e.stopPropagation(); e.preventDefault();
      box.setPointerCapture(e.pointerId);
      down.set(e.pointerId, u);
      act(u, e, true);
    } else down.set(e.pointerId, {x: e.clientX, y: e.clientY, id: u?.id});
  }, {capture: true});
  const up = e => {
    const u = down.get(e.pointerId);
    down.delete(e.pointerId);
    if (!u) return;
    if (isControl(u)) act(u, e, false);
    else if (Math.hypot(e.clientX - u.x, e.clientY - u.y) < 5 && !building) select(u.id);
  };
  box.addEventListener('pointerup', up);
  box.addEventListener('pointercancel', up);
  let hover = null;
  box.addEventListener('pointermove', e => { if (!down.size && e.target === renderer.domElement) hover = e; });
  box.addEventListener('pointerleave', () => { hover = null; api.info(selected ? items.get(selected).text : ''); });

  // ---------------------------------------------------------------- highlight one connection
  let selected = null;
  function select(id) {
    selected = id && id !== selected && items.get(id)?.nets.length ? id : null;
    const nets = selected ? new Set(items.get(selected).nets) : null;
    for (const w of wires) {
      const mine = !nets || nets.has(w.nets[0]);
      Object.assign(w.mesh.material, {transparent: !mine, opacity: mine ? 1 : 0.1, depthWrite: mine});
      w.mesh.material.needsUpdate = true;
      w.picked = nets && mine;
    }
    api.info(selected ? items.get(selected).text : '');
    api.selected(selected);
    dirty = true;
  }

  // ---------------------------------------------------------------- live state
  let flags = 0;
  const ease = (o, key, goal, k) => {                 // returns true while still moving
    const d = goal - o[key];
    if (Math.abs(d) < 0.004) { if (d) { o[key] = goal; return true; } return false; }
    o[key] += d * k;
    return true;
  };
  function frame(time) {
    requestAnimationFrame(frame);
    if (!box.clientWidth) return;
    if (flight) {
      flight.t = Math.min(1, flight.t + 1 / 40);
      const k = flight.t * flight.t * (3 - 2 * flight.t);
      camera.position.lerpVectors(flight.p0, flight.pos, k);
      controls.target.lerpVectors(flight.q0, flight.target, k);
      if (flight.t === 1) flight = null;
      dirty = true;
    }
    controls.update();
    if (hover) {
      const u = pick(hover, all());
      hover = null;
      renderer.domElement.style.cursor = isControl(u) ? 'pointer' : 'grab';
      api.info(u ? items.get(u.id).text : selected ? items.get(selected).text : '');
    }
    if (building?.now) {                              // lifted, drops in, stays, lifts again
      const t = (time - (building.t0 ??= time)) % 3600, down = Math.max(0, Math.min(1, (t - 900) / 650)), up = Math.max(0, (t - 3300) / 300);
      groups.get(building.now).position.y = still.matches ? 0 : 15 * (1 - down * down * (3 - 2 * down) + up * up);
      dirty = true;
    }
    for (const c of [...Object.values(caps), ...Object.values(buttonCaps).flat()])
      if (ease(c, 'y', c.goal, 0.55)) { c.cap.position.y = c.y0 - c.y; dirty = true; }
    for (const w of wires) {
      const busy = w.leds.length ? Math.max(...w.leds.map(i => state[i])) / 255 : flags & w.voice ? 1 : 0;
      if (ease(w, 'on', w.picked ? 1 : busy, 0.35)) { w.mesh.material.emissiveIntensity = 0.75 * w.on; dirty = true; }
    }
    rings.forEach(({ring, k, flag}) => {
      const sound = flags & flag;
      if (!sound && !ring.visible) return;
      const t = (time / 900 + k / 3) % 1;
      ring.visible = !!sound;
      ring.scale.setScalar(6 + 13 * t);
      ring.material.opacity = 0.75 * (1 - t);
      dirty = true;
    });
    if (dirty) { dirty = false; renderer.render(scene, camera); }
  }
  let state = new Uint8Array(12);
  resize();
  view('all', true);
  requestAnimationFrame(frame);

  return {
    data, camera, controls, view(name) { moved = false; view(name); }, select, build, redraw() { resize(); },
    leds(s) {                                         // 8 note LEDs, FREE, REC, PLAY, flags (1, 2: buzzers)
      state = s;
      flags = s[11];
      for (const l of leds) {
        const v = s[l.i] / 255;
        if (Math.abs(v - l.v) < 0.01) continue;
        l.v = v;
        l.m.material.emissiveIntensity = 1.5 * v;
        l.glow.material.opacity = 0.85 * v;
        l.glow.visible = v > 0.02;
        dirty = true;
      }
    },
    key(i, on) { caps[i].goal = on ? 1.5 : 0; },
    button(name, on) {
      for (const c of buttonCaps[name]) c.goal = on ? 1 : 0;
      if (side[name]) { side[name].up.visible = !on; side[name].down.visible = on; }
      dirty = true;
    },
  };
}
