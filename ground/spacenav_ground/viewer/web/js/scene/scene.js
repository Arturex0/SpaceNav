// The 3D flight scene.
// World axes: x = east, y = up, z = -north (metres from the pad).

import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { Line2 } from 'three/addons/lines/Line2.js';
import { LineMaterial } from 'three/addons/lines/LineMaterial.js';
import { LineGeometry } from 'three/addons/lines/LineGeometry.js';
import { Sky } from 'three/addons/objects/Sky.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { Ground, sunPosition } from './ground.js';
import { buildRocket, buildFlame, buildParachute, buildSmoke } from './rocket.js';
import { lowerBound } from '../analysis.js';
import { U, num, esc } from '../format.js';

export const PHASE_HEX = ['#7b88a8', '#ff7a1a', '#ffc53d', '#5ab8ff', '#2dd4bf', '#9aa6c4', '#5ad8ff'];
const RAMP = ['#24308a', '#2f6bff', '#36c6ff', '#3ddc97', '#ffd54a', '#ff9f0a', '#ff3d4f'];
const Q_MAP = new THREE.Quaternion(-Math.SQRT1_2, 0, 0, Math.SQRT1_2);   // ENU -> three (rotate -90° about x)
const UP = new THREE.Vector3(0, 1, 0);

function ramp(x) {
  const n = RAMP.length - 1;
  const f = Math.max(0, Math.min(1, x)) * n;
  const i = Math.min(n - 1, Math.floor(f));
  const a = new THREE.Color(RAMP[i]), b = new THREE.Color(RAMP[i + 1]);
  return a.lerp(b, f - i);
}

function glowTexture() {
  const c = document.createElement('canvas');
  c.width = c.height = 64;
  const g = c.getContext('2d');
  const grd = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  grd.addColorStop(0, 'rgba(255,255,255,1)'); grd.addColorStop(0.25, 'rgba(255,255,255,.6)'); grd.addColorStop(1, 'rgba(255,255,255,0)');
  g.fillStyle = grd; g.fillRect(0, 0, 64, 64);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

export class FlightScene {
  constructor(canvas, labelsEl, hooks = {}) {
    this.canvas = canvas;
    this.labelsEl = labelsEl;
    this.hooks = hooks;
    this.layers = { map: true, terrain: true, rings: true, path: true, future: true, shadow: true, drop: true, velocity: false, markers: true, smoke: true, axes: false };
    this.mode = 'orbit';
    this.colorBy = 'phase';
    this.scaleMode = 'auto';
    this.quality = 'high';
    this.bloomOn = true;
    this.t = 0;
    this.needs = true;

    const r = (this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, logarithmicDepthBuffer: true, powerPreference: 'high-performance', preserveDrawingBuffer: false }));
    r.toneMapping = THREE.NeutralToneMapping;
    r.toneMappingExposure = 1.0;
    r.outputColorSpace = THREE.SRGBColorSpace;
    r.setClearColor('#060a14');

    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(45, 1, 0.3, 4e6);
    this.camera.position.set(1500, 800, 1500);
    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.08;
    this.controls.zoomSpeed = 1.1;
    this.controls.maxPolarAngle = Math.PI * 0.495;
    this.controls.addEventListener('change', () => { this.needs = true; });
    this.controls.addEventListener('start', () => { this.userTouch = performance.now(); });

    // sky, light
    this.sky = new Sky();
    this.sky.scale.setScalar(3e6);
    // The sky model is far brighter than a photo of the ground; scale it down here
    // instead of with the exposure, so the satellite map keeps its real colours.
    this.skyGain = { value: 0.42 };
    this.sky.material.uniforms.uGain = this.skyGain;
    this.sky.material.fragmentShader = this.sky.material.fragmentShader
      .replace('void main() {', 'uniform float uGain;\nvoid main() {')
      .replace('gl_FragColor = vec4( retColor, 1.0 );', 'gl_FragColor = vec4( retColor * uGain, 1.0 );');
    const su = this.sky.material.uniforms;
    su.turbidity.value = 2.0; su.rayleigh.value = 1.9; su.mieCoefficient.value = 0.003; su.mieDirectionalG.value = 0.82;
    this.scene.add(this.sky);
    this.sun = new THREE.DirectionalLight('#fff4e6', 2.6);
    this.scene.add(this.sun);
    this.hemi = new THREE.HemisphereLight('#bcd2ff', '#3a3322', 0.9);
    this.scene.add(this.hemi);
    this.scene.fog = new THREE.FogExp2('#a9bcd8', 0.00002);
    this.stars = this.makeStars();
    this.scene.add(this.stars);

    this.ground = new Ground(this.scene, r, () => { this.onGroundChange(); });
    this.world = new THREE.Group();     // everything flight-specific
    this.scene.add(this.world);
    this.glowTex = glowTexture();

    // post-processing
    this.composer = new EffectComposer(r);
    this.composer.addPass(new RenderPass(this.scene, this.camera));
    this.bloom = new UnrealBloomPass(new THREE.Vector2(256, 256), 0.55, 0.5, 1.02);
    this.composer.addPass(this.bloom);
    this.composer.addPass(new OutputPass());

    this.tmp = { v: new THREE.Vector3(), v2: new THREE.Vector3(), q: new THREE.Quaternion() };
    this.camAnim = null;
    this.chaseDist = 40;
    this.followTarget = true;
    this.lastCamPos = new THREE.Vector3();

    new ResizeObserver(() => this.resize()).observe(canvas.parentElement);
    this.bindPointer();
    this.clock = new THREE.Clock();
    const loop = () => { this.frame(); requestAnimationFrame(loop); };
    requestAnimationFrame(loop);
  }

  makeStars() {
    const n = 2500, p = new Float32Array(n * 3), s = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      const u = Math.random() * 2 - 1, a = Math.random() * Math.PI * 2, r = 1.5e6;
      const q = Math.sqrt(1 - u * u);
      p[3 * i] = Math.cos(a) * q * r; p[3 * i + 1] = Math.abs(u) * r; p[3 * i + 2] = Math.sin(a) * q * r;
      s[i] = Math.random();
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(p, 3));
    const m = new THREE.PointsMaterial({ size: 1.6, sizeAttenuation: false, color: '#ffffff', transparent: true, opacity: 0, fog: false, depthWrite: false });
    const pts = new THREE.Points(g, m);
    pts.frustumCulled = false;
    return pts;
  }

  resize() {
    const el = this.canvas.parentElement;
    const w = el.clientWidth, h = el.clientHeight;
    if (!w || !h) return;
    const pr = Math.min(window.devicePixelRatio || 1, this.quality === 'high' ? 2 : this.quality === 'medium' ? 1.5 : 1);
    this.renderer.setPixelRatio(pr);
    this.renderer.setSize(w, h, false);
    this.composer.setPixelRatio(pr);
    this.composer.setSize(w, h);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.size = { w, h };
    for (const m of this.lineMats || []) m.resolution.set(w, h);
    this.needs = true;
  }

  setQuality(q, bloom) {
    this.quality = q; this.bloomOn = bloom && q !== 'low';
    this.resize();
  }

  // ------------------------------------------------------------------ flight

  clearFlight() {
    this.world.traverse((o) => { if (o.geometry) o.geometry.dispose(); if (o.material) (Array.isArray(o.material) ? o.material : [o.material]).forEach((m) => m.dispose()); });
    this.scene.remove(this.world);
    this.world = new THREE.Group();
    this.scene.add(this.world);
    this.labelsEl.innerHTML = '';
    this.markers = [];
    this.rings = [];
  }

  setFlight(f, opts) {
    this.clearFlight();
    this.f = f;
    this.opts = opts;
    const S = f.series;
    this.S = S;
    const idx = f.pathIdx;
    // extent of the flight (for map size, camera, grid)
    let ext = 50, hmax = 1;
    const lo = f.tLaunch != null ? f.tLaunch - 5 : -Infinity, hi = f.tLaunch != null ? (f.tLand ?? f.tLaunch + 1200) + 5 : Infinity;
    for (let k = 0; k < idx.length; k++) {
      const j = idx[k], t = S.t[j];
      if (t < lo || t > hi) continue;
      ext = Math.max(ext, Math.abs(S.e[j]), Math.abs(S.n[j]));
      hmax = Math.max(hmax, S.u[j]);
    }
    this.extent = ext;
    this.hmax = hmax;
    const R = Math.max(1200, ext * 1.35, hmax * 0.7);
    this.R = R;
    this.ground.setGridScale(R);
    this.scene.fog.density = 0.11 / R;

    // path
    const n = idx.length;
    const pos = new Float32Array(n * 3);
    this.pathT = new Float64Array(n);
    this.pathRawY = new Float32Array(n);
    for (let k = 0; k < n; k++) {
      const j = idx[k];
      pos[3 * k] = S.e[j]; pos[3 * k + 1] = Math.max(0, S.u[j]); pos[3 * k + 2] = -S.n[j];
      this.pathRawY[k] = pos[3 * k + 1];
      this.pathT[k] = S.t[j];
    }
    this.pathPos = pos;
    const mk = (width, opacity) => {
      const g = new LineGeometry();
      g.setPositions(pos);
      g.setColors(new Float32Array(n * 3).fill(1));
      const m = new LineMaterial({ linewidth: width, vertexColors: true, transparent: opacity < 1, opacity, worldUnits: false, depthWrite: opacity >= 1, fog: false });
      const l = new Line2(g, m);
      l.computeLineDistances();
      l.frustumCulled = false;
      return l;
    };
    this.pathGhost = mk(2.2, 0.38);
    this.pathLive = mk(3.6, 1);
    this.pathLive.renderOrder = 3;
    this.world.add(this.pathGhost, this.pathLive);
    this.lineMats = [this.pathGhost.material, this.pathLive.material];
    this.applyColors();

    // ground track + drop line
    this.trackIdx = [];
    const tp = [];
    for (let k = 0; k < n; k += 3) { this.trackIdx.push(k); tp.push(pos[3 * k], 0.4, pos[3 * k + 2]); }
    const tg = new LineGeometry();
    tg.setPositions(new Float32Array(tp));
    this.track = new Line2(tg, new LineMaterial({ linewidth: 2.2, color: '#05070c', transparent: true, opacity: 0.55, worldUnits: false, depthWrite: false }));
    this.track.frustumCulled = false;
    this.world.add(this.track);
    this.lineMats.push(this.track.material);
    const dg = new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(), new THREE.Vector3(0, 1, 0)]);
    this.drop = new THREE.Line(dg, new THREE.LineDashedMaterial({ color: '#ffffff', transparent: true, opacity: 0.45, dashSize: 10, gapSize: 8 }));
    this.drop.frustumCulled = false;
    this.world.add(this.drop);

    // rocket
    this.rocketRoot = new THREE.Group();
    this.rocketBody = new THREE.Group();
    this.model = buildRocket({ color: opts.rocketColor, accent: opts.rocketAccent });
    this.model.position.y = -0.5;
    this.rocketBody.add(this.model);
    this.flame = buildFlame();
    this.flame.position.y = -0.52;
    this.flame.scale.set(1, 0.6, 1);
    this.rocketBody.add(this.flame);
    this.flameLight = new THREE.PointLight('#ff8a2a', 0, 0, 2);
    this.flameLight.position.y = -0.7;
    this.rocketBody.add(this.flameLight);
    this.axes = new THREE.AxesHelper(0.8);
    this.axes.visible = this.layers.axes;
    this.rocketBody.add(this.axes);
    this.rocketRoot.add(this.rocketBody);
    this.glow = new THREE.Sprite(new THREE.SpriteMaterial({ map: this.glowTex, color: new THREE.Color('#ffc46e').multiplyScalar(2.2), transparent: true, depthWrite: false, depthTest: false, sizeAttenuation: false }));
    this.glow.scale.setScalar(0.05);
    this.glow.position.y = -0.56;           // at the nozzle
    this.rocketBody.add(this.glow);
    this.chute = buildParachute();
    this.chute.visible = false;
    this.rocketRoot.add(this.chute);
    this.world.add(this.rocketRoot);
    const nb = new THREE.Vector3(f.nose[0], f.nose[1], f.nose[2]);
    this.qMount = new THREE.Quaternion().setFromUnitVectors(UP, nb);
    this.vel = new THREE.ArrowHelper(new THREE.Vector3(0, 1, 0), new THREE.Vector3(), 1, 0x5ad8ff, 0.2, 0.08);
    this.vel.visible = false;
    this.world.add(this.vel);

    // pad, landing
    this.pad = this.makePad();
    this.world.add(this.pad);

    // smoke
    this.buildSmoke();

    // sun & sky from the real time and place
    const unix = f.utc0 != null ? f.utc0 + (f.tLaunch ?? f.summary.tFirst) : null;
    const sp = unix != null && f.origin.hasPos ? sunPosition(unix, f.origin.lat, f.origin.lon) : { elevation: 32, azimuth: 215 };
    this.sunInfo = sp;
    this.setSun(sp.elevation, sp.azimuth);

    // markers, rings
    this.buildMarkers();
    this.ground.build(f.origin, R, opts).then(() => this.afterGround());
    this.buildRings();

    // camera: from the south-east, framing the flight
    const D = Math.max(800, Math.hypot(ext, hmax) * 1.6);
    this.home = { pos: new THREE.Vector3(D * 0.55, Math.max(300, hmax * 0.55 + D * 0.18), D * 0.75), target: new THREE.Vector3(0, hmax * 0.35, 0) };
    this.camera.position.copy(this.home.pos);
    this.controls.target.copy(this.home.target);
    this.controls.maxDistance = Math.max(2e4, D * 12);
    this.controls.minDistance = 2;
    this.controls.update();
    this.followTarget = false;
    this.mode = 'orbit';
    this.controls.enabled = true;
    this.setTime(this.t);
    this.needs = true;
  }

  makePad() {
    const g = new THREE.Group();
    const ring = new THREE.Mesh(new THREE.RingGeometry(0.8, 1, 64), new THREE.MeshBasicMaterial({ color: '#ff9f0a', transparent: true, opacity: 0.85, side: THREE.DoubleSide, depthWrite: false }));
    ring.rotation.x = -Math.PI / 2;
    g.add(ring);
    const disc = new THREE.Mesh(new THREE.CircleGeometry(0.8, 48), new THREE.MeshBasicMaterial({ color: '#ff9f0a', transparent: true, opacity: 0.12, depthWrite: false }));
    disc.rotation.x = -Math.PI / 2;
    g.add(disc);
    const beacon = new THREE.Sprite(new THREE.SpriteMaterial({ map: this.glowTex, color: '#ff9f0a', transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, sizeAttenuation: false }));
    beacon.scale.setScalar(0.035);
    beacon.position.y = 0.05;
    g.add(beacon);
    this.padBeacon = beacon;
    g.renderOrder = 4;
    return g;
  }

  buildSmoke() {
    const f = this.f, S = this.S;
    if (!f.isFlight || !f.burns.length) { this.smoke = null; return; }
    // wind from the drift under the parachute
    const wind = new THREE.Vector3();
    if (f.tLand != null) {
      const a = (f.deploys[0] ?? f.tApogee) + 10, b = f.tLand - 10;
      let se = 0, sn = 0, c = 0;
      for (let j = lowerBound(S.t, a); j < S.t.length && S.t[j] < b; j += 20) { se += S.ve[j]; sn += S.vn[j]; c++; }
      if (c) wind.set(se / c, 0, -sn / c);
      if (wind.length() > 25) wind.setLength(25);
    }
    this.wind = wind;
    const pts = [];
    let seed = 1;
    const rnd = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
    for (const b of f.burns) {
      const dur = b.t1 - b.t0;
      const N = Math.min(5000, Math.max(300, Math.round(dur * 900)));
      for (let i = 0; i < N; i++) {
        const t = b.t0 + (i / N) * dur;
        const p = this.posAt(t);
        pts.push({ p, t, seed: rnd() });
      }
      // a thinner trail through the next second (residual smoke)
      for (let i = 0; i < 200; i++) { const t = b.t1 + (i / 200) * 1.2; pts.push({ p: this.posAt(t), t, seed: rnd() }); }
    }
    this.smoke = buildSmoke(pts, wind);
    this.world.add(this.smoke);
  }

  buildMarkers() {
    const f = this.f;
    this.markers = [];
    const keys = new Set(['launch', 'burnout', 'ignition', 'apogee', 'deploy', 'main', 'land', 'maxq']);
    for (const e of f.events) {
      if (e.source !== 'detected' || !keys.has(e.key)) continue;
      const p = this.posAt(e.t);
      let val = '';
      if (e.key === 'apogee') { const r = U.len(e.vals.h); val = `${num(r.v, 0)} ${r.u}`; }
      else if (e.key === 'maxq') val = `${(e.vals.q / 1000).toFixed(0)} kPa`;
      else if (e.key === 'deploy' || e.key === 'main') { const r = U.len(e.vals.h); val = `${num(r.v, 0)} ${r.u}`; }
      else if (e.key === 'land') { const r = U.dist(e.vals.range); val = `${num(r.v, r.d)} ${r.u}`; }
      else if (e.key === 'burnout') val = `${e.vals.burn.toFixed(1)} s`;
      const el = document.createElement('div');
      el.className = 'mk';
      const text = e.label.toUpperCase();
      el.style.setProperty('--mc', e.color);
      el.innerHTML = `<div class="pill">${esc(e.label.toUpperCase())}${val ? ` <em>${esc(val)}</em>` : ''}</div><div class="stem"></div>`;
      el.addEventListener('click', () => this.hooks.seek && this.hooks.seek(e.t));
      this.labelsEl.appendChild(el);
      const dot = new THREE.Sprite(new THREE.SpriteMaterial({ map: this.glowTex, color: e.color, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, sizeAttenuation: false, toneMapped: false, fog: false }));
      dot.scale.setScalar(0.022);
      dot.position.copy(p);
      this.world.add(dot);
      this.markers.push({ e, el, p, dot, text, val });
    }
  }

  buildRings() {
    for (const r of this.rings || []) this.world.remove(r.line);
    for (const el of this.labelsEl.querySelectorAll('.ring-label, .compass-label')) el.remove();
    this.rings = [];
    const R = this.R;
    const nice = [50, 100, 250, 500, 1000, 2000, 2500, 5000, 10000, 20000, 25000, 50000, 100000, 200000];
    const want = nice.filter((d) => d <= R * 0.95 && d >= R / 14);
    const pick = want.length > 4 ? want.filter((_, i) => i % Math.ceil(want.length / 4) === 0 || i === want.length - 1) : want;
    const hf = this.ground.height;
    for (const d of pick) {
      const pts = [];
      for (let k = 0; k <= 160; k++) {
        const a = (k / 160) * Math.PI * 2;
        const e = Math.sin(a) * d, nn = Math.cos(a) * d;
        pts.push(new THREE.Vector3(e, hf(e, nn) + 1.2, -nn));
      }
      const g = new THREE.BufferGeometry().setFromPoints(pts);
      const line = new THREE.Line(g, new THREE.LineBasicMaterial({ color: '#dfe7ff', transparent: true, opacity: 0.32, depthWrite: false }));
      line.renderOrder = 2;
      this.world.add(line);
      const el = document.createElement('div');
      el.className = 'ring-label';
      const r = U.dist(d);
      el.textContent = `${num(r.v, r.v < 10 && r.u !== 'm' && r.u !== 'ft' ? 1 : 0)} ${r.u}`;
      this.labelsEl.appendChild(el);
      this.rings.push({ line, el, p: new THREE.Vector3(0, hf(0, d) + 1.2, -d) });
    }
    const out = pick.length ? pick[pick.length - 1] * 1.08 : R * 0.6;
    for (const [lab, e, nn] of [['N', 0, out], ['E', out, 0], ['S', 0, -out], ['W', -out, 0]]) {
      const el = document.createElement('div');
      el.className = 'compass-label' + (lab === 'N' ? ' n' : '');
      el.textContent = lab;
      this.labelsEl.appendChild(el);
      this.rings.push({ el, p: new THREE.Vector3(e, hf(e, nn) + 2, -nn) });
    }
    this.applyLayers();
  }

  onGroundChange() {
    this.needs = true;
    this.hooks.groundStatus && this.hooks.groundStatus(this.ground.status);
  }

  afterGround() {
    // re-drape everything that sits on the ground
    const hf = this.ground.height;
    if (this.track) {
      const tp = [];
      for (const k of this.trackIdx) { const e = this.pathPos[3 * k], nn = -this.pathPos[3 * k + 2]; tp.push(e, hf(e, nn) + 0.6, -nn); }
      this.track.geometry.setPositions(new Float32Array(tp));
      this.track.computeLineDistances();
    }
    this.pad.position.y = hf(0, 0) + 0.2;
    // The fused altitude is above the pad; where the real ground is higher
    // (or the baro reads a few metres low near the landing site) the path
    // would run underground. Lift it to just above the terrain there.
    const pos = this.pathPos;
    let lifted = 0;
    for (let k = 0; k < pos.length; k += 3) {
      const e = pos[k], nn = -pos[k + 2];
      const g = hf(e, nn) + 1.0;
      const raw = this.pathRawY[k / 3];
      const y = Math.max(raw, g);
      if (y !== pos[k + 1]) { pos[k + 1] = y; lifted++; }
    }
    if (lifted) {
      for (const l of [this.pathGhost, this.pathLive]) { l.geometry.setPositions(pos); l.computeLineDistances(); }
      this.applyColors();
    }
    for (const m of this.markers || []) { m.p.y = Math.max(m.p.y, hf(m.p.x, -m.p.z) + 1.0); m.dot.position.copy(m.p); }
    this.buildRings();
    this.setTime(this.t);
    this.needs = true;
  }

  setSun(elev, az) {
    const phi = THREE.MathUtils.degToRad(90 - elev), theta = THREE.MathUtils.degToRad(az);
    const dir = new THREE.Vector3(Math.sin(phi) * Math.sin(theta), Math.cos(phi), -Math.sin(phi) * Math.cos(theta));
    this.sunDir = dir;
    this.sky.material.uniforms.sunPosition.value.copy(dir);
    this.sun.position.copy(dir).multiplyScalar(1e5);
    const day = THREE.MathUtils.smoothstep(elev, -8, 6);
    this.sun.intensity = 0.25 + 2.5 * day;
    this.sun.color.set(elev < 12 ? '#ffd2a0' : '#fff4e6');
    this.hemi.intensity = 0.25 + 0.75 * day;
    this.scene.fog.color.set(day > 0.5 ? (elev < 15 ? '#c4c6cc' : '#aebfd6') : '#141b2c');
    this.skyGain.value = 0.12 + 0.3 * day;
    this.sun.intensity = 0.4 + 2.0 * day;
    this.nightness = 1 - day;
    this.ground.setSun(dir, day, 1);
    this.applyColors();
    // environment for reflections
    try {
      const pm = new THREE.PMREMGenerator(this.renderer);
      const envScene = new THREE.Scene();
      const sky2 = new Sky();
      sky2.scale.setScalar(1000);
      Object.keys(sky2.material.uniforms).forEach((k) => { if (this.sky.material.uniforms[k]) sky2.material.uniforms[k].value = this.sky.material.uniforms[k].value; });
      envScene.add(sky2);
      if (this.envRT) this.envRT.dispose();
      this.envRT = pm.fromScene(envScene, 0, 0.1, 2000);
      this.scene.environment = this.envRT.texture;
      pm.dispose();
    } catch (e) { /* no env map: still fine */ }
    this.needs = true;
  }

  // ------------------------------------------------------------------ colours, layers

  setColorBy(m) { this.colorBy = m; this.applyColors(); }

  applyColors() {
    if (!this.pathLive) return;
    const f = this.f, S = this.S, idx = f.pathIdx, n = idx.length;
    const col = new Float32Array(n * 3);
    const sm = f.summary;
    const maxV = sm.maxSpeed || 1, maxH = Math.max(1, sm.apogee || this.hmax), maxG = Math.min(20, sm.maxG || 5), maxM = Math.max(1.2, sm.maxMach || 1);
    const phaseC = PHASE_HEX.map((h) => new THREE.Color(h));
    const kx = 1.45;   // over 1 so the path catches the glow
    for (let k = 0; k < n; k++) {
      const j = idx[k];
      let c;
      switch (this.colorBy) {
        case 'speed': c = ramp(S.speed[j] / maxV); break;
        case 'alt': c = ramp(S.u[j] / maxH); break;
        case 'accel': c = ramp(Math.sqrt(Math.max(0, S.gTot[j]) / maxG)); break;
        case 'mach': c = ramp(S.mach[j] / maxM); break;
        default: c = phaseC[S.phase[j]] || phaseC[0];
      }
      col[3 * k] = c.r * kx; col[3 * k + 1] = c.g * kx; col[3 * k + 2] = c.b * kx;
    }
    for (const l of [this.pathGhost, this.pathLive]) l.geometry.setColors(col);
    this.needs = true;
  }

  setLayer(name, on) { this.layers[name] = on; this.applyLayers(); if (name === 'map' || name === 'terrain') this.hooks.rebuildGround && this.hooks.rebuildGround(); }

  applyLayers() {
    const L = this.layers;
    if (this.pathLive) {
      this.pathLive.visible = L.path; this.pathGhost.visible = L.path && L.future;
      this.track.visible = L.shadow; this.drop.visible = L.drop;
      this.vel.visible = L.velocity; this.axes.visible = L.axes;
      if (this.smoke) this.smoke.visible = L.smoke;
      for (const m of this.markers || []) { m.dot.visible = L.markers; m.el.style.display = L.markers ? '' : 'none'; }
    }
    for (const r of this.rings || []) { if (r.line) r.line.visible = L.rings; r.el.style.display = L.rings ? '' : 'none'; }
    this.needs = true;
  }

  // ------------------------------------------------------------------ time

  idxAt(t) {
    const T = this.S.t, n = T.length;
    let i = lowerBound(T, t);
    if (i <= 0) return [0, 0];
    if (i >= n) return [n - 1, 0];
    return [i - 1, (t - T[i - 1]) / (T[i] - T[i - 1] || 1)];
  }

  posAt(t, out = new THREE.Vector3()) {
    const [i, f] = this.idxAt(t), S = this.S, j = Math.min(S.t.length - 1, i + 1);
    const e = S.e[i] + (S.e[j] - S.e[i]) * f, nn = S.n[i] + (S.n[j] - S.n[i]) * f, u = S.u[i] + (S.u[j] - S.u[i]) * f;
    return out.set(e, Math.max(0, u), -nn);
  }

  quatAt(t, out = new THREE.Quaternion()) {
    const [i, f] = this.idxAt(t), q = this.S.q, j = Math.min(this.S.t.length - 1, i + 1);
    const a = new THREE.Quaternion(q[4 * i + 1], q[4 * i + 2], q[4 * i + 3], q[4 * i]);
    const b = new THREE.Quaternion(q[4 * j + 1], q[4 * j + 2], q[4 * j + 3], q[4 * j]);
    out.copy(a).slerp(b, f);
    return out;
  }

  setTime(t) {
    this.t = t;
    if (!this.S) return;
    const S = this.S, f = this.f;
    const p = this.posAt(t, this.tmp.v);
    this.rocketRoot.position.copy(p);
    const qb = this.quatAt(t, this.tmp.q);
    this.rocketBody.quaternion.copy(Q_MAP).multiply(qb).multiply(this.qMount);
    const [i, fr] = this.idxAt(t);
    const phase = S.phase[i];
    // flame
    const g = S.gAx[i];
    const burning = phase === 1 || (f.isFlight && g > 2 && t >= (f.tLaunch ?? Infinity) && t < (f.tApogee ?? -Infinity));
    this.flame.visible = burning;
    const power = Math.min(1.6, Math.max(0.4, g / 8));
    this.flame.scale.set(2.4, 0.6 + power * 1.0, 2.4);
    this.flame.material.uniforms.uPower.value = burning ? power : 0;
    this.flameLight.intensity = burning ? 6 * power : 0;
    this.glow.visible = burning;
    this.glow.material.opacity = burning ? 0.75 : 0;
    // parachute
    const tDep = f.deploys && f.deploys.length ? f.deploys[0] : null;
    const tMain = f.deploys && f.deploys.length > 1 ? f.deploys[f.deploys.length - 1] : null;
    const landed = f.tLand != null && t > f.tLand + 1.5;
    if (tDep != null && t >= tDep && !landed) {
      const isMain = tMain != null && t >= tMain;
      const open = Math.min(1, (t - (isMain ? tMain : tDep)) / 1.4);
      const ease = 1 - Math.pow(1 - open, 3);
      const size = (isMain ? 1.25 : 0.55) * (0.15 + 0.85 * ease);
      this.chute.visible = true;
      this.chute.scale.set(size, (isMain ? 1.25 : 0.7) * (0.4 + 0.6 * ease), size);
      // canopy trails the motion: up the relative wind
      const j = Math.min(S.t.length - 1, i + 1);
      const ve = S.ve[i] + (S.ve[j] - S.ve[i]) * fr, vn = S.vn[i] + (S.vn[j] - S.vn[i]) * fr, vu = S.vu[i] + (S.vu[j] - S.vu[i]) * fr;
      const air = new THREE.Vector3(ve - (this.wind ? this.wind.x : 0), vu, -vn - (this.wind ? this.wind.z : 0));
      const dir = air.lengthSq() > 0.5 ? air.normalize().negate() : UP.clone();
      if (dir.y < 0.2) { dir.y = 0.2; dir.normalize(); }
      this.chute.quaternion.setFromUnitVectors(UP, dir);
      this.chute.position.set(0, 0, 0);
    } else this.chute.visible = false;
    // never below the ground (see afterGround)
    const gh = this.ground.height(p.x, -p.z);
    if (p.y < gh + 1.0) { p.y = gh + 1.0; this.rocketRoot.position.copy(p); }
    // drop line
    const dp = this.drop.geometry.attributes.position;
    dp.setXYZ(0, p.x, p.y, p.z); dp.setXYZ(1, p.x, gh + 0.5, p.z); dp.needsUpdate = true;
    this.drop.computeLineDistances();
    const span = Math.max(4, (p.y - gh) / 30);
    this.drop.material.dashSize = span; this.drop.material.gapSize = span * 0.8;
    // progress along the path
    const k = lowerBound(this.pathT, t);
    this.pathLive.geometry.instanceCount = Math.max(0, k - 1);
    if (this.track) {
      let tk = 0; while (tk < this.trackIdx.length && this.trackIdx[tk] < k) tk++;
      this.track.geometry.instanceCount = Math.max(0, tk - 1);
    }
    // velocity arrow
    if (this.layers.velocity) {
      const j = Math.min(S.t.length - 1, i + 1);
      const v = new THREE.Vector3(S.ve[i] + (S.ve[j] - S.ve[i]) * fr, S.vu[i] + (S.vu[j] - S.vu[i]) * fr, -(S.vn[i] + (S.vn[j] - S.vn[i]) * fr));
      const sp = v.length();
      if (sp > 0.5) { this.vel.visible = true; this.vel.position.copy(p); this.vel.setDirection(v.normalize()); this.velLen = sp; }
      else this.vel.visible = false;
    }
    if (this.smoke) this.smoke.material.uniforms.uTime.value = t;
    this.flame.material.uniforms.uTime.value = performance.now() / 1000;
    for (const m of this.markers || []) m.el.classList.toggle('future', m.e.t > t + 0.01);
    this.needs = true;
  }

  // ------------------------------------------------------------------ camera

  setMode(mode) {
    if (mode === this.mode) { if (mode === 'orbit') this.flyHome(); return; }
    const from = { pos: this.camera.position.clone(), target: this.controls.target.clone(), fov: this.camera.fov };
    this.mode = mode;
    this.controls.enabled = mode === 'orbit';
    this.camAnim = { from, t0: performance.now(), dur: 900 };
    if (mode === 'orbit') {
      // keep the current view direction, re-centre on the rocket
      const p = this.rocketRoot ? this.rocketRoot.position : new THREE.Vector3();
      const dist = Math.max(80, Math.min(this.extent * 2, this.camera.position.distanceTo(p)));
      const dir = this.camera.position.clone().sub(p).normalize();
      if (dir.y < 0.15) dir.y = 0.25;
      dir.normalize();
      this.orbitGoal = { pos: p.clone().add(dir.multiplyScalar(dist)), target: p.clone() };
    }
    this.camera.up.set(0, 1, 0);
    this.needs = true;
  }

  flyHome() {
    if (!this.home) return;
    this.camAnim = { from: { pos: this.camera.position.clone(), target: this.controls.target.clone(), fov: this.camera.fov }, t0: performance.now(), dur: 900 };
    this.orbitGoal = { pos: this.home.pos.clone(), target: this.home.target.clone() };
    this.followTarget = false;
  }

  focusRocket() {
    if (!this.rocketRoot) return;
    this.followTarget = true;
    const p = this.rocketRoot.position;
    const off = this.camera.position.clone().sub(this.controls.target);
    const d = Math.max(60, Math.min(off.length(), 2000));
    this.camAnim = { from: { pos: this.camera.position.clone(), target: this.controls.target.clone(), fov: this.camera.fov }, t0: performance.now(), dur: 700 };
    this.orbitGoal = { pos: p.clone().add(off.setLength(d)), target: p.clone() };
  }

  cameraGoal() {
    // where the active mode wants the camera this frame
    const p = this.rocketRoot.position;
    const S = this.S, [i, fr] = this.idxAt(this.t), j = Math.min(S.t.length - 1, i + 1);
    const v = new THREE.Vector3(S.ve[i] + (S.ve[j] - S.ve[i]) * fr, S.vu[i] + (S.vu[j] - S.vu[i]) * fr, -(S.vn[i] + (S.vn[j] - S.vn[i]) * fr));
    switch (this.mode) {
      case 'chase': {
        // beside and a little behind the rocket, slightly above, so the ground stays in view
        const sp = v.length();
        if (sp > 3) this.chaseDir = (this.chaseDir || v.clone().normalize()).lerp(v.clone().normalize(), 0.06).normalize();
        const dir = this.chaseDir || new THREE.Vector3(0, 1, 0);
        const D = this.chaseDist;
        let side = new THREE.Vector3().crossVectors(dir, UP);
        if (side.lengthSq() < 1e-3) side = new THREE.Vector3(1, 0, 0);
        side.normalize();
        const pos = p.clone().addScaledVector(dir, -D * 0.55).addScaledVector(side, D * 0.8).addScaledVector(UP, D * 0.35);
        const gh = this.ground.height(pos.x, -pos.z) + 2;
        if (pos.y < gh) pos.y = gh;
        return { pos, target: p.clone().addScaledVector(dir, D * 0.15), fov: 42 };
      }
      case 'ground': {
        const f = this.f;
        const lb = f.summary.landing ? Math.atan2(f.summary.landing.e, f.summary.landing.n) : 0.6;
        const a = lb + Math.PI / 2;
        const d = Math.max(180, Math.min(900, this.extent * 0.12));
        const e = Math.sin(a) * d, nn = Math.cos(a) * d;
        const pos = new THREE.Vector3(e, this.ground.height(e, nn) + 1.8, -nn);
        const dist = pos.distanceTo(p);
        const frame = Math.max(14, (v.length() * 1.6 + 8) * (this.scaleMode === 'auto' ? 1 : 0.6));
        const fov = THREE.MathUtils.clamp(THREE.MathUtils.radToDeg(2 * Math.atan(frame / dist)), 0.6, 60);
        return { pos, target: p.clone(), fov };
      }
      case 'top': {
        const h = Math.max(400, p.y + Math.max(this.extent * 1.1, 900));
        return { pos: new THREE.Vector3(p.x, h, p.z + 0.001), target: new THREE.Vector3(p.x, 0, p.z), fov: 45, up: new THREE.Vector3(0, 0, -1) };
      }
      case 'onboard': {
        const q = this.rocketBody.quaternion;
        const s = this.rocketRoot.scale.x;
        const side = new THREE.Vector3(1, 0, 0).applyQuaternion(q);
        const noseW = new THREE.Vector3(0, 1, 0).applyQuaternion(q);
        const pos = p.clone().addScaledVector(side, 0.075 * s).addScaledVector(noseW, 0.15 * s);
        const target = pos.clone().addScaledVector(noseW, -10 * s);
        return { pos, target, fov: 78, up: side.clone() };
      }
      default: return null;
    }
  }

  frame() {
    const now = performance.now();
    const dt = Math.min(0.1, this.clock.getDelta());
    if (!this.S || !this.size) {
      if (this.needs && this.size) { this.renderer.render(this.scene, this.camera); this.needs = false; }
      return;
    }
    let moving = false;
    // rocket scale
    const cd = this.camera.position.distanceTo(this.rocketRoot.position);
    const L = this.opts.rocketLength || 1.6;
    let s = this.scaleMode === 'real' || this.mode === 'onboard' ? L : Math.max(L, cd * 0.058 * Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2)) / Math.tan(THREE.MathUtils.degToRad(22.5)));
    if (this.mode === 'chase' && this.scaleMode !== 'real') s = Math.max(L, this.chaseDist / 7);   // the rocket fills a good part of the view
    this.rocketRoot.scale.setScalar(s);
    // screen-sized sprites must not inherit their parent's scale
    this.glow.scale.setScalar(0.035 / s);
    const ps = Math.max(6, this.camera.position.distanceTo(this.pad.position) * 0.02);
    this.pad.scale.setScalar(ps);
    this.padBeacon.scale.setScalar(0.03 / ps);
    if (this.vel.visible) this.vel.setLength(Math.max(s * 1.2, Math.min(this.velLen * s * 0.06, cd * 0.3)), s * 0.25, s * 0.1);
    if (this.smoke) {
      this.smoke.material.uniforms.uScale.value = this.size.h / (2 * Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2)));
      // smoke is drawn near real size, enlarged a little when the rocket is magnified
      this.smoke.material.uniforms.uSize.value = Math.min(6, Math.max(1, Math.sqrt(s / L) * 0.6));
    }
    if (this.flame.visible) { this.flame.material.uniforms.uTime.value = now / 1000; moving = true; }

    const goal = this.mode === 'orbit' ? null : this.cameraGoal();
    if (this.camAnim) {
      const a = this.camAnim, k = Math.min(1, (now - a.t0) / a.dur), e = 1 - Math.pow(1 - k, 3);
      const g = goal || this.orbitGoal || { pos: a.from.pos, target: a.from.target };
      this.camera.position.lerpVectors(a.from.pos, g.pos, e);
      const tgt = a.from.target.clone().lerp(g.target, e);
      if (g.fov) this.camera.fov = a.from.fov + (g.fov - a.from.fov) * e;
      if (g.up) this.camera.up.copy(g.up); else this.camera.up.set(0, 1, 0);
      if (this.mode === 'orbit') this.controls.target.copy(tgt);
      this.camera.lookAt(tgt);
      this.camera.updateProjectionMatrix();
      if (k >= 1) { this.camAnim = null; this.orbitGoal = null; if (this.mode === 'orbit') { this.camera.fov = 45; this.camera.updateProjectionMatrix(); this.controls.update(); } }
      moving = true;
    } else if (goal) {
      // frame-rate independent smoothing
      const kp = this.mode === 'onboard' ? 1 : 1 - Math.exp(-dt * 9), kf = 1 - Math.exp(-dt * 7);
      this.camera.position.lerp(goal.pos, kp);
      if (goal.up) this.camera.up.lerp(goal.up, kp); else this.camera.up.set(0, 1, 0);
      this.camera.lookAt(goal.target);
      if (Math.abs(this.camera.fov - goal.fov) > 0.01) { this.camera.fov += (goal.fov - this.camera.fov) * kf; this.camera.updateProjectionMatrix(); }
      if (this.camera.position.distanceToSquared(this.lastCamPos) > 1e-6) moving = true;
    } else {
      // orbit: follow the rocket (move target and camera together)
      if (this.followTarget) {
        const p = this.rocketRoot.position;
        const d = this.tmp.v2.copy(p).sub(this.controls.target);
        if (d.lengthSq() > 1e-6) {
          const k = 1 - Math.pow(0.0015, dt);
          d.multiplyScalar(k);
          this.controls.target.add(d);
          this.camera.position.add(d);
          moving = true;
        }
      }
      if (this.controls.update()) moving = true;
    }
    this.lastCamPos.copy(this.camera.position);
    this.stars.material.opacity = Math.min(0.9, Math.max(this.nightness || 0, (this.camera.position.y - 15000) / 30000));
    if (this.needs || moving) {
      this.needs = false;
      this.updateLabels();
      if (this.bloomOn) this.composer.render(); else this.renderer.render(this.scene, this.camera);
    }
  }

  updateLabels() {
    const w = this.size.w, h = this.size.h;
    const v = this.tmp.v2;
    const place = (el, p, dy = 0) => {
      v.copy(p).project(this.camera);
      if (v.z > 1 || v.z < -1 || Math.abs(v.x) > 1.2 || Math.abs(v.y) > 1.2) { el.style.visibility = 'hidden'; return; }
      el.style.visibility = 'visible';
      el.style.transform = `translate(${((v.x + 1) / 2) * w}px, ${((1 - v.y) / 2) * h + dy}px) translate(-50%, -100%)`;
    };
    if (this.layers.markers) {
      // place, then push overlapping pills upwards so none hide each other
      const boxes = [];
      for (const m of this.markers || []) {
        m.snap = null;
        v.copy(m.p).project(this.camera);
        if (v.z > 1 || v.z < -1 || Math.abs(v.x) > 1.2 || Math.abs(v.y) > 1.2) { m.el.style.visibility = 'hidden'; continue; }
        m.el.style.visibility = 'visible';
        const bw = m.w || (m.w = m.el.offsetWidth || 110);
        boxes.push({ m, x: ((v.x + 1) / 2) * w, y: ((1 - v.y) / 2) * h - 6, w: bw });
      }
      boxes.sort((a, b) => b.y - a.y);
      const placed = [];
      for (const b of boxes) {
        let y = b.y, guard = 0;
        for (;;) {
          const hit = placed.find((p) => Math.abs(p.x - b.x) < (p.w + b.w) / 2 + 4 && Math.abs(p.y - y) < 24);
          if (!hit || guard++ > 6) break;
          y = hit.y - 25;
        }
        placed.push({ x: b.x, y, w: b.w });
        b.m.snap = { x: b.x, y, anchor: b.y + 6 };     // for snapshots
        b.m.el.style.transform = `translate(${b.x}px, ${y}px) translate(-50%, -100%)`;
        b.m.el.querySelector('.stem').style.height = `${18 + (b.y - y)}px`;
      }
    }
    for (const r of this.rings || []) if (this.layers.rings) {
      r.snap = null;
      v.copy(r.p).project(this.camera);
      if (v.z > 1 || Math.abs(v.x) > 1.1 || Math.abs(v.y) > 1.1) { r.el.style.visibility = 'hidden'; continue; }
      r.el.style.visibility = 'visible';
      r.snap = { x: ((v.x + 1) / 2) * w, y: ((1 - v.y) / 2) * h };
      r.el.style.transform = `translate(${((v.x + 1) / 2) * w}px, ${((1 - v.y) / 2) * h}px) translate(-50%, -50%)`;
    }
  }

  bindPointer() {
    const c = this.canvas;
    let down = null;
    c.addEventListener('pointerdown', (e) => { down = { x: e.clientX, y: e.clientY, t: performance.now() }; });
    c.addEventListener('pointerup', (e) => {
      if (!down) return;
      const moved = Math.hypot(e.clientX - down.x, e.clientY - down.y);
      const quick = performance.now() - down.t < 350;
      down = null;
      if (moved > 4 || !quick || !this.pathGhost) return;
      // click on the path: jump there
      const r = c.getBoundingClientRect();
      const ray = new THREE.Raycaster();
      ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), this.camera);
      ray.params.Line2 = { threshold: 6 };
      try {
        const hit = ray.intersectObject(this.pathGhost, false)[0];
        if (hit && hit.faceIndex != null && this.hooks.seek) this.hooks.seek(this.pathT[Math.min(this.pathT.length - 1, hit.faceIndex)]);
      } catch (err) { /* raycast not supported */ }
    });
    c.addEventListener('dblclick', () => { if (this.mode === 'orbit') this.focusRocket(); });
    c.addEventListener('wheel', (e) => {
      if (this.mode === 'chase') { this.chaseDist = THREE.MathUtils.clamp(this.chaseDist * Math.exp(e.deltaY * 0.0015), 4, 20000); this.needs = true; }
    }, { passive: true });
    this.controls.addEventListener('start', () => { if (this.camAnim) this.camAnim = null; });
  }

  // The 3D view as a PNG. opts: { markers, rings, data, title, scale } and
  // overlay: { title, subtitle, clock, phase, phaseColor, metrics: [{label, value, unit, sub}] }
  // (the HUD values, from main.js). Overlays are drawn with canvas 2D on top of
  // the rendered frame, in the same style as the HTML labels.
  async snapshot(opts = {}, overlay = null) {
    const scale = Math.max(1, Math.min(3, opts.scale || 1));
    const pr = this.renderer.getPixelRatio();
    if (scale !== 1) {
      this.renderer.setPixelRatio(pr * scale);
      this.composer.setPixelRatio(pr * scale);
      this.renderer.setSize(this.size.w, this.size.h, false);
      this.composer.setSize(this.size.w, this.size.h);
    }
    this.updateLabels();
    if (this.bloomOn) this.composer.render(); else this.renderer.render(this.scene, this.camera);
    const src = this.canvas;
    const k = src.width / this.size.w;          // device pixels per CSS pixel
    const W = this.size.w, H = this.size.h;
    // title and flight data go in bands above and below the picture, so they never hide the scene
    const hdr = overlay && opts.title !== false ? 58 : 0;
    const ftr = overlay && opts.data !== false ? 92 : 0;
    const out = document.createElement('canvas');
    out.width = src.width; out.height = Math.round((H + hdr + ftr) * k);
    const ctx = out.getContext('2d');
    ctx.drawImage(src, 0, Math.round(hdr * k));   // same task as the render: the buffer is still there
    if (scale !== 1) {
      this.renderer.setPixelRatio(pr);
      this.composer.setPixelRatio(pr);
      this.renderer.setSize(this.size.w, this.size.h, false);
      this.composer.setSize(this.size.w, this.size.h);
      this.needs = true;
    }
    ctx.scale(k, k);
    ctx.save(); ctx.translate(0, hdr);
    drawSceneLabels(ctx, this, opts);
    ctx.restore();
    if (hdr) await drawHeader(ctx, overlay, W, hdr);
    if (ftr) await drawFooter(ctx, overlay, W, hdr + H, ftr, !hdr);
    return new Promise((resolve) => out.toBlob((b) => resolve(b), 'image/png'));
  }
}

// ------------------------------------------------------------------ snapshot overlays

const UI_FONT = '-apple-system, BlinkMacSystemFont, "SF Pro Text", "Inter", "Segoe UI", sans-serif';
const NUM_FONT = '"SF Mono", ui-monospace, Menlo, Consolas, monospace';

function rrect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
}

function rgba(hex, a) {
  const c = new THREE.Color(hex);
  return `rgba(${Math.round(c.r * 255)},${Math.round(c.g * 255)},${Math.round(c.b * 255)},${a})`;
}

function spaced(ctx, text, x, y, spacing) {
  // canvas letterSpacing where supported, else plain
  if ('letterSpacing' in ctx) { ctx.letterSpacing = `${spacing}px`; ctx.fillText(text, x, y); ctx.letterSpacing = '0px'; return ctx.measureText(text).width + spacing * text.length; }
  ctx.fillText(text, x, y);
  return ctx.measureText(text).width;
}

function textWidth(ctx, text, spacing) {
  if ('letterSpacing' in ctx) { ctx.letterSpacing = `${spacing}px`; const w = ctx.measureText(text).width; ctx.letterSpacing = '0px'; return w; }
  return ctx.measureText(text).width;
}

function drawSceneLabels(ctx, sc, opts) {
  ctx.textBaseline = 'middle';
  // range ring labels and compass points
  if (opts.rings && sc.layers.rings) {
    for (const r of sc.rings || []) {
      if (!r.snap) continue;
      const compass = r.el.classList.contains('compass-label');
      ctx.font = compass ? `700 12px ${UI_FONT}` : `500 10.5px ${NUM_FONT}`;
      ctx.textAlign = 'center';
      ctx.shadowColor = 'rgba(0,0,0,.9)'; ctx.shadowBlur = 4;
      ctx.fillStyle = compass ? (r.el.textContent === 'N' ? '#ff5d6c' : 'rgba(255,255,255,.8)') : 'rgba(220,230,255,.75)';
      ctx.fillText(r.el.textContent, r.snap.x, r.snap.y);
      ctx.shadowBlur = 0;
    }
  }
  // event markers: stem, glow dot, pill (as the HTML labels look)
  if (opts.markers !== false && sc.layers.markers) {
    for (const m of sc.markers || []) {
      if (!m.snap) continue;
      const { x, y, anchor } = m.snap;
      const col = m.e.color;
      const g = ctx.createLinearGradient(0, y, 0, anchor);
      g.addColorStop(0, rgba(col, 0.9)); g.addColorStop(1, rgba(col, 0));
      ctx.strokeStyle = g; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(x + 0.5, y); ctx.lineTo(x + 0.5, anchor); ctx.stroke();
      const rg = ctx.createRadialGradient(x, anchor, 0, x, anchor, 9);
      rg.addColorStop(0, rgba(col, 1)); rg.addColorStop(0.35, rgba(col, 0.6)); rg.addColorStop(1, rgba(col, 0));
      ctx.fillStyle = rg; ctx.beginPath(); ctx.arc(x, anchor, 9, 0, 7); ctx.fill();
      ctx.font = `600 10.5px ${UI_FONT}`;
      const tw = textWidth(ctx, m.text, 0.6);
      ctx.font = `500 10.5px ${NUM_FONT}`;
      const vw = m.val ? ctx.measureText(m.val).width + 6 : 0;
      const pw = 7 + 7 + 6 + tw + vw + 9, ph = 20;
      const px = x - pw / 2, py = y - ph;
      ctx.shadowColor = 'rgba(0,0,0,.45)'; ctx.shadowBlur = 12; ctx.shadowOffsetY = 3;
      rrect(ctx, px, py, pw, ph, 10); ctx.fillStyle = 'rgba(8,12,24,.82)'; ctx.fill();
      ctx.shadowBlur = 0; ctx.shadowOffsetY = 0;
      ctx.strokeStyle = rgba(col, 0.55); ctx.lineWidth = 1; ctx.stroke();
      ctx.fillStyle = col; ctx.shadowColor = col; ctx.shadowBlur = 6;
      ctx.beginPath(); ctx.arc(px + 7 + 3.5, py + ph / 2, 3.5, 0, 7); ctx.fill(); ctx.shadowBlur = 0;
      ctx.textAlign = 'left';
      ctx.font = `600 10.5px ${UI_FONT}`; ctx.fillStyle = '#f3f6ff';
      spaced(ctx, m.text, px + 7 + 7 + 6, py + ph / 2 + 0.5, 0.6);
      if (m.val) { ctx.font = `500 10.5px ${NUM_FONT}`; ctx.fillStyle = '#8590b2'; ctx.fillText(m.val, px + 7 + 7 + 6 + tw + 6, py + ph / 2 + 0.5); }
    }
  }
}

function band(ctx, y, W, h, top) {
  const g = ctx.createLinearGradient(0, y, 0, y + h);
  g.addColorStop(0, top ? '#0b1122' : '#070b16'); g.addColorStop(1, top ? '#070b16' : '#04060d');
  ctx.fillStyle = g; ctx.fillRect(0, y, W, h);
  ctx.fillStyle = 'rgba(150,170,230,.16)';
  ctx.fillRect(0, top ? y + h - 1 : y, W, 1);
  // a thin brand-orange accent along the picture's edge
  const a = ctx.createLinearGradient(0, 0, W, 0);
  a.addColorStop(0, 'rgba(255,159,10,.0)'); a.addColorStop(0.5, 'rgba(255,159,10,.55)'); a.addColorStop(1, 'rgba(255,159,10,.0)');
  ctx.fillStyle = a; ctx.fillRect(0, top ? y + h - 1 : y, W, 1);
}

let logoImg = null;
async function logo() {
  if (!logoImg) {
    logoImg = new Image();
    logoImg.src = 'img/logo.svg';
    try { await logoImg.decode(); } catch (e) { /* drawn without it */ }
  }
  return logoImg.complete && logoImg.naturalWidth ? logoImg : null;
}

async function drawBrand(ctx, xRight, yMid) {
  const img = await logo();
  ctx.font = `600 12px ${UI_FONT}`; ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
  const text = 'SpaceNav Flight Viewer';
  ctx.fillStyle = 'rgba(243,246,255,.8)';
  ctx.fillText(text, xRight, yMid);
  if (img) {
    const tw = ctx.measureText(text).width, x = xRight - tw - 30, y = yMid - 11;
    ctx.save(); rrect(ctx, x, y, 22, 22, 6); ctx.clip(); ctx.drawImage(img, x, y, 22, 22); ctx.restore();
  }
}

async function drawHeader(ctx, ov, W, h) {
  band(ctx, 0, W, h, true);
  ctx.textBaseline = 'middle'; ctx.textAlign = 'left';
  ctx.font = `650 16px ${UI_FONT}`; ctx.fillStyle = '#f3f6ff';
  ctx.fillText(ov.title || '', 18, 22);
  ctx.font = `500 11.5px ${NUM_FONT}`; ctx.fillStyle = '#8590b2';
  ctx.fillText(ov.subtitle || '', 18, 41);
  await drawBrand(ctx, W - 18, h / 2);
}

async function drawFooter(ctx, ov, W, y0, h, brand) {
  band(ctx, y0, W, h, false);
  ctx.textBaseline = 'middle'; ctx.textAlign = 'left';
  const x0 = 18;
  // clock and phase
  ctx.font = `600 9.5px ${UI_FONT}`; ctx.fillStyle = '#8590b2';
  spaced(ctx, (ov.clockLabel || 'MISSION TIME').toUpperCase(), x0, y0 + 24, 2);
  ctx.font = `600 24px ${NUM_FONT}`; ctx.fillStyle = '#f3f6ff';
  ctx.fillText(ov.clock || '', x0, y0 + 50);
  const cw = ctx.measureText(ov.clock || '').width;
  let x = x0 + Math.max(cw, 150) + 16;
  if (ov.phase) {
    ctx.font = `700 10px ${UI_FONT}`;
    const pw = textWidth(ctx, ov.phase, 1.4) + 30, ph = 22, py = y0 + 39;
    const px = x0 + cw + 14;
    rrect(ctx, px, py, pw, ph, 11); ctx.fillStyle = 'rgba(255,255,255,.05)'; ctx.fill();
    ctx.strokeStyle = 'rgba(150,170,230,.22)'; ctx.lineWidth = 1; ctx.stroke();
    const pc = ov.phaseColor || '#7b88a8';
    ctx.fillStyle = pc; ctx.shadowColor = pc; ctx.shadowBlur = 8;
    ctx.beginPath(); ctx.arc(px + 12, py + ph / 2, 3.5, 0, 7); ctx.fill(); ctx.shadowBlur = 0;
    ctx.fillStyle = '#f3f6ff'; spaced(ctx, ov.phase, px + 21, py + ph / 2 + 0.5, 1.4);
    x = Math.max(x, px + pw + 22);
  }
  // metrics
  const n = (ov.metrics || []).length, gap = 8, by = y0 + 16, bh = h - 32;
  const room = W - x - (brand ? 220 : 16);
  const boxW = Math.max(96, Math.min(128, (room - gap * (n - 1)) / Math.max(1, n)));
  (ov.metrics || []).forEach((m, i) => {
    const bx = x + i * (boxW + gap);
    if (bx + boxW > W - (brand ? 220 : 16)) return;
    rrect(ctx, bx, by, boxW, bh, 11); ctx.fillStyle = 'rgba(255,255,255,.035)'; ctx.fill();
    ctx.strokeStyle = i === 0 ? 'rgba(255,159,10,.4)' : 'rgba(150,170,230,.14)'; ctx.lineWidth = 1; ctx.stroke();
    ctx.font = `600 9px ${UI_FONT}`; ctx.fillStyle = '#8590b2';
    spaced(ctx, m.label.toUpperCase(), bx + 11, by + 13, 1.6);
    ctx.font = `600 19px ${NUM_FONT}`; ctx.fillStyle = m.warn ? '#ff8e99' : '#ffffff';
    ctx.fillText(m.value, bx + 11, by + 32);
    const vw = ctx.measureText(m.value).width;
    ctx.font = `500 10.5px ${UI_FONT}`; ctx.fillStyle = '#8590b2';
    ctx.fillText(m.unit || '', bx + 11 + vw + 4, by + 33);
    ctx.font = `500 9.5px ${NUM_FONT}`; ctx.fillStyle = m.warn ? '#ff5d6c' : '#6d789a';
    ctx.fillText(m.sub || '', bx + 11, by + 49);
  });
  if (brand) await drawBrand(ctx, W - 18, y0 + h / 2);
}
