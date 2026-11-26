// The ground under the flight: satellite imagery draped over real terrain
// (Esri World Imagery + AWS Terrarium elevation, fetched through the viewer's
// tile cache), or a stylised grid when there is no position or no network.

import * as THREE from 'three';
import { TOKEN } from '../api.js';

const EARTH_C = 40075016.686;
const TILE = 256;

function tileXY(lat, lon, z) {
  const n = 2 ** z;
  const x = ((lon + 180) / 360) * n;
  const y = ((1 - Math.asinh(Math.tan((lat * Math.PI) / 180)) / Math.PI) / 2) * n;
  return { x, y };
}

function loadImage(url) {
  return new Promise((resolve) => {
    const img = new Image();
    img.crossOrigin = 'anonymous';
    img.onload = () => resolve(img);
    img.onerror = () => resolve(null);
    img.src = url;
  });
}

const tileUrl = (layer, z, x, y) => `/tiles/${layer}/${z}/${x}/${y}?token=${encodeURIComponent(TOKEN)}`;

// A square of tiles at zoom z covering [-R, R]^2 metres around the origin,
// stitched into one canvas. Returns null if every tile failed.
async function stitch(layer, origin, R, z, maxTiles, onTile) {
  const { lat, lon } = origin;
  const mPerTile = (EARTH_C * Math.cos((lat * Math.PI) / 180)) / 2 ** z;
  const c = tileXY(lat, lon, z);
  const half = R / mPerTile;
  const x0 = Math.floor(c.x - half), x1 = Math.floor(c.x + half), y0 = Math.floor(c.y - half), y1 = Math.floor(c.y + half);
  const nx = x1 - x0 + 1, ny = y1 - y0 + 1;
  if (nx * ny > maxTiles) return null;
  const canvas = document.createElement('canvas');
  canvas.width = nx * TILE; canvas.height = ny * TILE;
  const ctx = canvas.getContext('2d', { willReadFrequently: layer === 'terrain' });
  if (layer !== 'terrain') { ctx.fillStyle = '#20283a'; ctx.fillRect(0, 0, canvas.width, canvas.height); }
  let ok = 0;
  const jobs = [];
  for (let ty = y0; ty <= y1; ty++) for (let tx = x0; tx <= x1; tx++) {
    jobs.push(loadImage(tileUrl(layer, z, tx, ty)).then((img) => {
      if (img) { ctx.drawImage(img, (tx - x0) * TILE, (ty - y0) * TILE); ok++; }
      onTile && onTile();
    }));
  }
  await Promise.all(jobs);
  if (!ok) return null;
  return { canvas, z, x0, y0, nx, ny, ok, total: nx * ny };
}

// Elevation (m) at lat/lon from a stitched terrarium canvas.
function elevationSampler(st) {
  if (!st) return null;
  const { canvas, z, x0, y0 } = st;
  const data = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
  const W = canvas.width, H = canvas.height;
  const at = (px, py) => {
    px = Math.max(0, Math.min(W - 1, px)); py = Math.max(0, Math.min(H - 1, py));
    const i = (py * W + px) * 4;
    return data[i] * 256 + data[i + 1] + data[i + 2] / 256 - 32768;
  };
  return (lat, lon) => {
    const t = tileXY(lat, lon, z);
    const fx = (t.x - x0) * TILE - 0.5, fy = (t.y - y0) * TILE - 0.5;
    const ix = Math.floor(fx), iy = Math.floor(fy), ax = fx - ix, ay = fy - iy;
    const h00 = at(ix, iy), h10 = at(ix + 1, iy), h01 = at(ix, iy + 1), h11 = at(ix + 1, iy + 1);
    return (h00 * (1 - ax) + h10 * ax) * (1 - ay) + (h01 * (1 - ax) + h11 * ax) * ay;
  };
}

function chooseZoom(lat, R, maxTilesAcross, maxZ) {
  for (let z = maxZ; z >= 1; z--) {
    const m = (EARTH_C * Math.cos((lat * Math.PI) / 180)) / 2 ** z;
    if ((2 * R) / m + 1 <= maxTilesAcross) return z;
  }
  return 1;
}

export class Ground {
  constructor(scene, renderer, onChange) {
    this.scene = scene;
    this.renderer = renderer;
    this.onChange = onChange;
    this.group = new THREE.Group();
    scene.add(this.group);
    this.height = () => 0;
    this.exag = 1;
    this.meshes = [];
    this.status = 'none';
    this.sunDir = new THREE.Vector3(0, 1, 0);
    this.day = 1;
    this.expComp = 1;
  }

  // expComp undoes the renderer's exposure so the photo keeps its own brightness
  setSun(dir, day, expComp) {
    this.sunDir.copy(dir); this.day = day; this.expComp = expComp;
    for (const m of this.mats || []) { m.uniforms.uSun.value.copy(dir); m.uniforms.uDay.value = day; m.uniforms.uExp.value = expComp; }
  }

  dispose() {
    for (const m of this.meshes) { m.geometry.dispose(); if (m.material.uniforms && m.material.uniforms.map) m.material.uniforms.map.value.dispose(); m.material.dispose(); this.group.remove(m); }
    this.meshes = [];
    this.mats = [];
    if (this.grid) { this.group.remove(this.grid); this.grid.geometry.dispose(); this.grid.material.dispose(); this.grid = null; }
  }

  // origin: {lat, lon, kLat, kLon, hasPos}; R: radius of the detailed area (m)
  async build(origin, R, opts) {
    this.dispose();
    this.origin = origin;
    this.R = R;
    this.exag = opts.terrainScale || 1;
    this.buildGrid(R * 10);
    this.height = () => 0;
    if (!origin.hasPos || opts.imagery === 'none') { this.status = origin.hasPos ? 'grid' : 'no-position'; this.onChange(); return; }
    const token = (this.buildToken = Math.random());
    const q = opts.quality || 'high';
    const segIn = q === 'low' ? 96 : q === 'medium' ? 160 : 224;
    const layer = opts.imagery === 'topo' ? 'topo' : 'satellite';
    const lat = origin.lat;
    const zIn = chooseZoom(lat, R, q === 'low' ? 8 : 12, layer === 'topo' ? 16 : 17);
    const zOut = Math.max(1, zIn - 3);
    const zeIn = Math.min(13, Math.max(1, zIn - 2));
    const zeOut = Math.max(1, Math.min(11, zOut - 1));
    this.status = 'loading';
    this.onChange();
    const [img, imgOut, elIn, elOut] = await Promise.all([
      stitch(layer, origin, R, zIn, 196),
      stitch(layer, origin, R * 8, zOut, 196),
      opts.terrain ? stitch('terrain', origin, R, zeIn, 36) : null,
      opts.terrain ? stitch('terrain', origin, R * 8, zeOut, 36) : null,
    ]);
    if (token !== this.buildToken) return;
    if (!img) { this.status = 'offline'; this.onChange(); return; }
    const hIn = elevationSampler(elIn), hOut = elevationSampler(elOut) || hIn;
    const base = hIn ? hIn(origin.lat, origin.lon) : 0;
    this.baseElevation = base;
    const ex = this.exag;
    const toLatLon = (e, n) => ({ lat: origin.lat + n / origin.kLat, lon: origin.lon + e / origin.kLon });
    const heightFn = (sampler) => (e, n) => { if (!sampler) return 0; const p = toLatLon(e, n); return (sampler(p.lat, p.lon) - base) * ex; };
    this.height = (e, n) => {
      const p = toLatLon(e, n);
      const inside = Math.abs(e) < R * 0.98 && Math.abs(n) < R * 0.98;
      const s = inside ? hIn : hOut;
      return s ? (s(p.lat, p.lon) - base) * ex : 0;
    };
    const outer = imgOut ? this.makeMesh(imgOut, origin, R * 8, q === 'low' ? 64 : 110, heightFn(hOut), -1.5, false) : null;
    const inner = this.makeMesh(img, origin, R, segIn, heightFn(hIn), 0, true);
    if (outer) { this.group.add(outer); this.meshes.push(outer); }
    this.group.add(inner); this.meshes.push(inner);
    if (this.grid) this.grid.visible = false;
    this.status = 'map';
    this.layer = layer;
    this.onChange();
  }

  makeMesh(st, origin, R, seg, hf, dy, top) {
    const geo = new THREE.PlaneGeometry(2 * R, 2 * R, seg, seg);
    geo.rotateX(-Math.PI / 2);   // XZ plane, +Y up; z = -north
    const pos = geo.attributes.position, uv = geo.attributes.uv;
    for (let i = 0; i < pos.count; i++) {
      const e = pos.getX(i), n = -pos.getZ(i);
      pos.setY(i, hf(e, n) + dy);
      const lat = origin.lat + n / origin.kLat, lon = origin.lon + e / origin.kLon;
      const t = tileXY(lat, lon, st.z);
      uv.setXY(i, (t.x - st.x0) / st.nx, 1 - (t.y - st.y0) / st.ny);
    }
    geo.computeVertexNormals();
    const tex = new THREE.CanvasTexture(st.canvas);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.anisotropy = this.renderer.capabilities.getMaxAnisotropy();
    tex.generateMipmaps = true;
    tex.minFilter = THREE.LinearMipmapLinearFilter;
    // Satellite photos already contain real light and shadow, so they're shown
    // as they are (no tone mapping, no sky reflections) with a gentle
    // hillshade from the actual sun on top to bring out the relief.
    const mat = new THREE.ShaderMaterial({
      transparent: top, fog: true,
      polygonOffset: top, polygonOffsetFactor: top ? -2 : 0, polygonOffsetUnits: top ? -2 : 0,
      uniforms: { map: { value: tex }, uSun: { value: this.sunDir.clone() }, uDay: { value: this.day }, uExp: { value: this.expComp }, uEdge: { value: top ? 1 : 0 }, uR: { value: R }, ...THREE.UniformsLib.fog },
      vertexShader: `
        varying vec2 vUv; varying vec3 vN; varying vec2 vXZ;
        #include <common>
        #include <logdepthbuf_pars_vertex>
        #include <fog_pars_vertex>
        void main() {
          vUv = uv; vN = normal; vXZ = position.xz;
          vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
          gl_Position = projectionMatrix * mvPosition;
          #include <logdepthbuf_vertex>
          #include <fog_vertex>
        }`,
      fragmentShader: `
        uniform sampler2D map; uniform vec3 uSun; uniform float uDay, uEdge, uR, uExp;
        varying vec2 vUv; varying vec3 vN; varying vec2 vXZ;
        #include <common>
        #include <logdepthbuf_pars_fragment>
        #include <fog_pars_fragment>
        void main() {
          #include <logdepthbuf_fragment>
          vec4 c = texture2D(map, vUv);
          float rel = dot(normalize(vN), uSun) - max(uSun.y, 0.05);
          float shade = clamp(1.0 + 1.6 * rel, 0.55, 1.35);
          vec3 col = c.rgb * shade * mix(0.18, 1.0, uDay) * uExp;
          float a = 1.0;
          if (uEdge > 0.5) { float e = max(abs(vXZ.x), abs(vXZ.y)) / uR; a = 1.0 - smoothstep(0.8, 0.995, e); }
          gl_FragColor = vec4(col, a);
          #include <fog_fragment>
          #include <tonemapping_fragment>
          #include <colorspace_fragment>
        }`,
    });
    this.mats = this.mats || [];
    this.mats.push(mat);
    const mesh = new THREE.Mesh(geo, mat);
    mesh.receiveShadow = true;
    // The detailed map is transparent (its edges fade out), so three.js would
    // draw it with the other transparent things: after the faint path and the
    // ground track, painting over them. Draw the ground before everything.
    mesh.renderOrder = top ? -19 : -20;
    return mesh;
  }

  buildGrid(R) {
    const geo = new THREE.PlaneGeometry(2 * R, 2 * R, 1, 1);
    geo.rotateX(-Math.PI / 2);
    const mat = new THREE.ShaderMaterial({
      transparent: true, depthWrite: true, fog: true,
      uniforms: { uMinor: { value: 100 }, uMajor: { value: 1000 }, uFade: { value: R * 0.6 }, ...THREE.UniformsLib.fog },
      vertexShader: `
        varying vec3 vW;
        #include <common>
        #include <logdepthbuf_pars_vertex>
        #include <fog_pars_vertex>
        void main() {
          vec4 w = modelMatrix * vec4(position, 1.0);
          vW = w.xyz;
          vec4 mvPosition = viewMatrix * w;
          gl_Position = projectionMatrix * mvPosition;
          #include <logdepthbuf_vertex>
          #include <fog_vertex>
        }`,
      fragmentShader: `
        varying vec3 vW;
        uniform float uMinor, uMajor, uFade;
        #include <common>
        #include <logdepthbuf_pars_fragment>
        #include <fog_pars_fragment>
        float line(float s) {
          vec2 c = vW.xz / s;
          vec2 g = abs(fract(c - 0.5) - 0.5) / fwidth(c);
          return 1.0 - min(min(g.x, g.y), 1.0);
        }
        void main() {
          #include <logdepthbuf_fragment>
          float d = length(vW.xz);
          float minor = line(uMinor) * 0.35;
          float major = line(uMajor);
          vec3 base = mix(vec3(0.035, 0.05, 0.09), vec3(0.06, 0.08, 0.14), 1.0 - smoothstep(0.0, uFade, d));
          vec3 col = base + vec3(0.25, 0.33, 0.55) * minor * 0.35 + vec3(0.45, 0.55, 0.85) * major * 0.45;
          float glow = exp(-d / 600.0) * 0.12;
          col += vec3(1.0, 0.55, 0.1) * glow;
          gl_FragColor = vec4(col, 1.0);
          #include <fog_fragment>
          #include <colorspace_fragment>
        }`,
    });
    mat.extensions = { derivatives: true };
    this.grid = new THREE.Mesh(geo, mat);
    this.grid.position.y = -0.05;
    this.group.add(this.grid);
  }

  setGridScale(extent) {
    if (!this.grid) return;
    const minor = Math.pow(10, Math.floor(Math.log10(Math.max(10, extent / 8))));
    this.grid.material.uniforms.uMinor.value = minor;
    this.grid.material.uniforms.uMajor.value = minor * 10;
  }
}

// ------------------------------------------------------------------ sun position (NOAA approximation)

export function sunPosition(unix, lat, lon) {
  const d = new Date(unix * 1000);
  const jd = unix / 86400 + 2440587.5;
  const n = jd - 2451545.0;
  const L = (280.46 + 0.9856474 * n) % 360;
  const g = ((357.528 + 0.9856003 * n) % 360) * Math.PI / 180;
  const lambda = (L + 1.915 * Math.sin(g) + 0.02 * Math.sin(2 * g)) * Math.PI / 180;
  const eps = (23.439 - 0.0000004 * n) * Math.PI / 180;
  const ra = Math.atan2(Math.cos(eps) * Math.sin(lambda), Math.cos(lambda));
  const dec = Math.asin(Math.sin(eps) * Math.sin(lambda));
  const gmst = (18.697374558 + 24.06570982441908 * n) % 24;
  const lst = (gmst * 15 + lon) * Math.PI / 180;
  const ha = lst - ra;
  const phi = lat * Math.PI / 180;
  const el = Math.asin(Math.sin(phi) * Math.sin(dec) + Math.cos(phi) * Math.cos(dec) * Math.cos(ha));
  const az = Math.atan2(-Math.sin(ha), Math.tan(dec) * Math.cos(phi) - Math.sin(phi) * Math.cos(ha));
  void d;
  return { elevation: el * 180 / Math.PI, azimuth: ((az * 180 / Math.PI) + 360) % 360 };
}
