// The rocket model (procedural: ogive nose, body tube, fins, nozzle), its
// exhaust flame, the parachute, and the smoke trail particles.
// Model space: nose along +Y, length 1 (scaled to the rocket's length).

import * as THREE from 'three';

function ogive(len, r, seg = 28) {
  const pts = [];
  const rho = (r * r + len * len) / (2 * r);
  for (let i = 0; i <= seg; i++) {
    const x = (i / seg) * len;                        // from the tip
    const y = Math.sqrt(Math.max(0, rho * rho - (len - x) ** 2)) + r - rho;
    pts.push(new THREE.Vector2(Math.max(0.0001, y), len - x));
  }
  return pts.reverse();
}

export function buildRocket(opts = {}) {
  const body = new THREE.Group();
  const white = new THREE.MeshPhysicalMaterial({ color: opts.color || '#f4f6fb', metalness: 0.1, roughness: 0.4, clearcoat: 0.3, clearcoatRoughness: 0.35 });
  const accent = new THREE.MeshPhysicalMaterial({ color: opts.accent || '#ff9f0a', metalness: 0.2, roughness: 0.35, clearcoat: 0.5, emissive: new THREE.Color(opts.accent || '#ff9f0a').multiplyScalar(0.08) });
  const dark = new THREE.MeshStandardMaterial({ color: '#1b2236', metalness: 0.7, roughness: 0.35 });
  const metal = new THREE.MeshStandardMaterial({ color: '#9aa3b5', metalness: 0.95, roughness: 0.25 });
  const R = 0.034;          // radius relative to length 1 (slender, ~15:1)
  const L = 1;
  const nose = 0.2, tube = L - nose;
  // body tube (with two accent bands)
  const segs = [[0, 0.06, dark], [0.06, 0.5, white], [0.5, 0.56, accent], [0.56, 0.74, white], [0.74, 0.76, dark], [0.76, tube, white]];
  for (const [a, b, m] of segs) {
    const g = new THREE.CylinderGeometry(R, R, b - a, 40, 1, true);
    const mesh = new THREE.Mesh(g, m);
    mesh.position.y = (a + b) / 2;
    body.add(mesh);
  }
  const noseG = new THREE.LatheGeometry(ogive(nose, R), 40);
  const noseM = new THREE.Mesh(noseG, accent);
  noseM.position.y = tube;
  body.add(noseM);
  // tip
  const tip = new THREE.Mesh(new THREE.SphereGeometry(R * 0.12, 12, 8), metal);
  tip.position.y = L - 0.002;
  body.add(tip);
  // fins: swept trapezoid, 4 of them
  const fs = new THREE.Shape();
  fs.moveTo(0, 0); fs.lineTo(0.09, -0.03); fs.lineTo(0.095, 0.02); fs.lineTo(0, 0.17); fs.closePath();
  const finG = new THREE.ExtrudeGeometry(fs, { depth: 0.006, bevelEnabled: true, bevelThickness: 0.0015, bevelSize: 0.0015, bevelSegments: 1 });
  finG.translate(0, 0, -0.003);
  for (let k = 0; k < 4; k++) {
    const fin = new THREE.Mesh(finG, k % 2 ? white : accent);
    fin.position.y = 0.035;
    fin.position.x = 0;
    const a = (k * Math.PI) / 2;
    fin.rotation.y = a;
    fin.translateX(R * 0.98);
    body.add(fin);
  }
  // nozzle
  const noz = new THREE.Mesh(new THREE.CylinderGeometry(R * 0.55, R * 0.8, 0.03, 24, 1, true), metal);
  noz.position.y = -0.012;
  body.add(noz);
  const bulk = new THREE.Mesh(new THREE.CircleGeometry(R * 0.98, 32), dark);
  bulk.rotation.x = Math.PI / 2; bulk.position.y = 0.0005;
  body.add(bulk);
  body.traverse((o) => { if (o.isMesh) { o.castShadow = true; } });
  return body;
}

// ------------------------------------------------------------------ flame

export function buildFlame() {
  const g = new THREE.ConeGeometry(0.03, 1, 32, 16, true);
  g.rotateX(Math.PI);                 // apex down
  g.translate(0, -0.5, 0);            // base at the nozzle (y = 0), apex at y = -1
  const mat = new THREE.ShaderMaterial({
    // normal blending: additive washes out to white against a daylight sky
    transparent: true, depthWrite: false, blending: THREE.NormalBlending, side: THREE.DoubleSide,
    uniforms: { uTime: { value: 0 }, uPower: { value: 1 } },
    vertexShader: `
      varying vec2 vUv; varying float vY;
      uniform float uTime, uPower;
      #include <common>
      #include <logdepthbuf_pars_vertex>
      void main() {
        vUv = uv; vY = -position.y;   // 0 at the nozzle .. 1 at the end
        vec3 p = position;
        float w = 1.0 + 0.15 * sin(uTime * 60.0 + vY * 20.0) * vY;
        p.xz *= mix(1.0, 3.2, sqrt(vY)) * w;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(p, 1.0);
        #include <logdepthbuf_vertex>
      }`,
    fragmentShader: `
      varying vec2 vUv; varying float vY;
      uniform float uTime, uPower;
      #include <logdepthbuf_pars_fragment>
      float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
      float noise(vec2 p) { vec2 i = floor(p), f = fract(p); f = f*f*(3.0-2.0*f);
        return mix(mix(hash(i), hash(i+vec2(1,0)), f.x), mix(hash(i+vec2(0,1)), hash(i+vec2(1,1)), f.x), f.y); }
      void main() {
        #include <logdepthbuf_fragment>
        float n = noise(vec2(vUv.x * 9.0, vY * 6.0 - uTime * 28.0));
        vec3 hot = vec3(1.0, 0.9, 0.65), mid = vec3(1.0, 0.36, 0.03), cool = vec3(0.85, 0.1, 0.02);
        vec3 c = mix(hot, mid, smoothstep(0.0, 0.3, vY));
        c = mix(c, cool, smoothstep(0.3, 1.0, vY));
        float a = pow(1.0 - vY, 1.1) * (0.8 + 0.2 * n);
        // only the core goes past 1 (white-hot, catches the glow); the plume stays orange
        float hotCore = 1.0 + 0.9 * (1.0 - smoothstep(0.0, 0.18, vY)) * smoothstep(0.55, 1.0, sin(vUv.x * 3.14159));
        gl_FragColor = vec4(c * (1.05 - 0.35 * vY) * hotCore * (0.85 + 0.3 * n), clamp(a, 0.0, 1.0));
      }`,
  });
  const m = new THREE.Mesh(g, mat);
  m.renderOrder = 10;
  return m;
}

// ------------------------------------------------------------------ parachute

export function buildParachute(gores = 12) {
  const grp = new THREE.Group();
  const pts = [];
  for (let i = 0; i <= 16; i++) {
    const a = (i / 16) * (Math.PI / 2) * 0.92;
    pts.push(new THREE.Vector2(Math.sin(a), Math.cos(a) * 0.55));
  }
  const canopyG = new THREE.LatheGeometry(pts, gores * 4);
  const colors = [];
  const cA = new THREE.Color('#ff9f0a'), cB = new THREE.Color('#f4f6fb');
  const pos = canopyG.attributes.position;
  for (let i = 0; i < pos.count; i++) {
    const ang = Math.atan2(pos.getZ(i), pos.getX(i)) + Math.PI;
    const gore = Math.floor((ang / (2 * Math.PI)) * gores) % 2;
    const c = gore ? cA : cB;
    colors.push(c.r, c.g, c.b);
  }
  canopyG.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
  const canopy = new THREE.Mesh(canopyG, new THREE.MeshStandardMaterial({ vertexColors: true, side: THREE.DoubleSide, roughness: 0.85, metalness: 0, transparent: true, opacity: 0.97 }));
  canopy.position.y = 1.0;
  grp.add(canopy);
  // shroud lines from the skirt to the confluence point at the origin
  const lp = [];
  const rim = pts[pts.length - 1];
  for (let k = 0; k < gores; k++) {
    const a = (k / gores) * Math.PI * 2;
    lp.push(0, 0, 0, Math.cos(a) * rim.x, 1.0 + rim.y, Math.sin(a) * rim.x);
  }
  const lg = new THREE.BufferGeometry();
  lg.setAttribute('position', new THREE.Float32BufferAttribute(lp, 3));
  grp.add(new THREE.LineSegments(lg, new THREE.LineBasicMaterial({ color: '#d8deef', transparent: true, opacity: 0.6 })));
  return grp;
}

// ------------------------------------------------------------------ smoke

export function buildSmoke(points, wind) {
  // points: [{p: Vector3, t, seed}] emitted along the boost path
  const n = points.length;
  const pos = new Float32Array(n * 3), birth = new Float32Array(n), seed = new Float32Array(n);
  points.forEach((q, i) => { pos[3 * i] = q.p.x; pos[3 * i + 1] = q.p.y; pos[3 * i + 2] = q.p.z; birth[i] = q.t; seed[i] = q.seed; });
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  g.setAttribute('birth', new THREE.BufferAttribute(birth, 1));
  g.setAttribute('seed', new THREE.BufferAttribute(seed, 1));
  const mat = new THREE.ShaderMaterial({
    transparent: true, depthWrite: false,
    uniforms: {
      uTime: { value: -1e9 }, uWind: { value: wind || new THREE.Vector3() }, uScale: { value: 600 }, uLife: { value: 45 },
      uSun: { value: new THREE.Vector3(0, 1, 0) }, uSize: { value: 1 },
    },
    vertexShader: `
      attribute float birth; attribute float seed;
      uniform float uTime, uScale, uLife, uSize; uniform vec3 uWind;
      varying float vAge; varying float vSeed;
      #include <common>
      #include <logdepthbuf_pars_vertex>
      void main() {
        float age = uTime - birth;
        vAge = age / uLife; vSeed = seed;
        vec3 p = position + uWind * age + vec3(sin(seed * 40.0), 0.3 + 0.5 * fract(seed * 7.0), cos(seed * 33.0)) * sqrt(max(age, 0.0)) * 1.6 * uSize;
        vec4 mv = modelViewMatrix * vec4(p, 1.0);
        gl_Position = projectionMatrix * mv;
        float s = (1.5 + age * 1.1) * uSize * (0.6 + 0.8 * fract(seed * 13.0));
        gl_PointSize = (age < 0.0 || age > uLife) ? 0.0 : clamp(s * uScale / -mv.z, 0.0, 96.0);
        #include <logdepthbuf_vertex>
      }`,
    fragmentShader: `
      varying float vAge; varying float vSeed;
      uniform vec3 uSun;
      #include <logdepthbuf_pars_fragment>
      void main() {
        #include <logdepthbuf_fragment>
        vec2 c = gl_PointCoord - 0.5;
        float d = length(c);
        if (d > 0.5) discard;
        float soft = 1.0 - smoothstep(0.0, 0.5, d);
        float a = soft * smoothstep(0.0, 0.01, vAge) * (1.0 - smoothstep(0.25, 1.0, vAge)) * 0.2;
        vec3 young = vec3(1.0, 0.78, 0.5);
        vec3 smoke = mix(vec3(0.98, 0.98, 1.0), vec3(0.8, 0.82, 0.88), c.y + 0.5);
        vec3 col = mix(young, smoke, smoothstep(0.0, 0.015, vAge));
        gl_FragColor = vec4(col, a);
      }`,
  });
  const pts = new THREE.Points(g, mat);
  pts.frustumCulled = false;
  pts.renderOrder = 5;
  return pts;
}
