// Brain point-cloud geometry and WebGL shaders, extracted from site/src/app.ts.
// Pure functions — no DOM, no GL calls, no React.

export const LAYERS = 6, SIDE = 41, PER = SIDE * SIDE, N = LAYERS * PER; // 10,086 points
export const NUM_PULSES = 400;

export const GREY  = [176, 176, 184];
export const WHITE = [226, 226, 232];
export const HOT   = [255, 138, 61];
export const COLD  = [96, 150, 255];

export const clamp = (x: number) => Math.min(1, Math.max(0, x));
export const blend = (a: number[], b: number[], u: number) => a.map((v, j) => v + (b[j] - v) * u);

export function makeRand(seed: number) {
  return () => {
    seed = seed + 0x6D2B79F5 | 0;
    let t = Math.imul(seed ^ seed >>> 15, 1 | seed);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
    return ((t ^ t >>> 14) >>> 0) / 4294967296;
  };
}

// The region keys the TRIBE data uses, in label order. A TRIBE region name matches if it startsWith the key.
export const REG_KEYS = ['fronto-parietal', 'lateral prefrontal', 'visual', 'orbitofrontal'];

interface Shape {
  c: number[]; r: number[]; share: number; side: number;
  hemi?: boolean; part?: string;
}
interface Group { name: string; region: number; sum: number[]; n: number; c?: number[]; off?: number[] }

export interface Brain {
  pts: number[][];      // [x, y, z, region, group] per point
  groups: Group[];
  regOf: number[];      // region index per point (-1 for unclassified)
  grpOf: number[];      // group index per point
  waitOf: number[];     // random phase per point
  near: number[][];     // 3 nearest neighbors per point
  within: number[];     // link pairs within same group
  across: number[];     // link pairs across groups
}

export function generateBrain(): Brain {
  const rand = makeRand(11);
  const SHAPES: Shape[] = [
    { c: [0, .06, .37], r: [1, .6, .4], share: .367, side: 1, hemi: true },
    { c: [0, .06, -.37], r: [1, .6, .4], share: .367, side: -1, hemi: true },
    { c: [.2, -.34, .52], r: [.52, .2, .22], share: .065, side: 1 },
    { c: [.2, -.34, -.52], r: [.52, .2, .22], share: .065, side: -1 },
    { c: [-.62, -.5, 0], r: [.32, .2, .48], share: .107, side: 0, part: 'cerebellum' },
    { c: [-.3, -.74, 0], r: [.09, .3, .09], share: .029, side: 0, part: 'stem' },
  ];
  const inside = (o: Shape, p: number[]) => p.reduce((sum, v, j) => sum + ((v - o.c[j]) / o.r[j]) ** 2, 0) < .9;
  const pts: number[][] = [], groups: Group[] = [];

  for (const s of SHAPES) {
    for (let made = 0, tries = 0, n = Math.round(N * s.share); made < n && tries < n * 30; tries++) {
      const d = [rand() * 2 - 1, rand() * 2 - 1, rand() * 2 - 1], len = Math.hypot(...d);
      if (len > 1 || len < .2) continue;
      const deep = s.hemi && rand() < .16, k = (deep ? .3 + rand() * .55 : 1 - rand() * .05) / len;
      const p = d.map((v, j) => s.c[j] + v * k * s.r[j]);
      if (s.hemi && p[1] < s.c[1] - .3) p[1] = s.c[1] - .3 + (p[1] - s.c[1] + .3) * .4;
      if (s.side && p[2] * s.side < .04) continue;
      if (!deep && SHAPES.some(o => o !== s && inside(o, p))) continue;
      const up = p[1] - s.c[1];
      const region = !s.hemi ? -1 : p[0] < -.58 ? 2 : p[0] > .42 ? (up > -.02 ? 1 : 3) : up > .2 ? 0 : -1;
      const name = region >= 0 ? region + ':' + s.side : s.part || 'rest' + s.side;
      let g = groups.findIndex(x => x.name === name);
      if (g < 0) g = groups.push({ name, region, sum: [0, 0, 0], n: 0 }) - 1;
      groups[g].n++; p.forEach((v, j) => groups[g].sum[j] += v);
      pts.push([...p, region, g]); made++;
    }
  }
  while (pts.length < N) pts.push([...pts[Math.floor(rand() * pts.length)]]);
  pts.length = N;

  groups.forEach(g => {
    g.c = g.sum.map(v => v / g.n);
    const len = Math.hypot(...g.c!) || 1;
    g.off = g.name.startsWith('rest') ? [0, 0, Math.sign(g.c![2]) * .08] : g.c!.map(v => v / len * (g.region >= 0 ? .34 : .2));
  });

  const regOf = pts.map(p => p[3]), grpOf = pts.map(p => p[4]), waitOf = pts.map(() => rand());

  // Neighbor search via spatial buckets
  const slot = (x: number, y: number, z: number) => Math.floor(x * 10) + 32 + (Math.floor(y * 10) + 32) * 64 + (Math.floor(z * 10) + 32) * 4096;
  const buckets = new Map<number, number[]>();
  pts.forEach((p, i) => { const k = slot(p[0], p[1], p[2]); buckets.has(k) ? buckets.get(k)!.push(i) : buckets.set(k, [i]); });

  const near: number[][] = pts.map(() => []), linked = new Set<number>(), within: number[] = [], across: number[] = [];
  pts.forEach((a, i) => {
    const best: [number, number][] = [[.01, -1], [.01, -1], [.01, -1]];
    for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) for (let dz = -1; dz <= 1; dz++)
      for (const j of buckets.get(slot(a[0] + dx * .1, a[1] + dy * .1, a[2] + dz * .1)) || []) {
        const d = (a[0] - pts[j][0]) ** 2 + (a[1] - pts[j][1]) ** 2 + (a[2] - pts[j][2]) ** 2;
        if (j !== i && d < best[2][0]) { best[2] = [d, j]; best.sort((u, v) => u[0] - v[0]); }
      }
    for (const [, j] of best) {
      const key = Math.min(i, j) * N + Math.max(i, j);
      if (j < 0 || linked.has(key)) continue;
      linked.add(key); near[i].push(j); near[j].push(i);
      (grpOf[i] === grpOf[j] ? within : across).push(i, j);
    }
  });

  return { pts, groups, regOf, grpOf, waitOf, near, within, across };
}

// Build the per-point attribute buffer: [x, y, z, offX, offY, offZ, region+1, wait, size]
export function buildPointBuffer(brain: Brain): Float32Array {
  const data = new Float32Array(N * 9);
  const rand = makeRand(42);
  brain.pts.forEach((p, i) => {
    const g = brain.groups[p[4]];
    data.set([p[0], p[1], p[2], g.off![0], g.off![1], g.off![2], p[3] + 1, brain.waitOf[i], .9 + rand()], i * 9);
  });
  return data;
}

// Build link index arrays for WebGL ELEMENT_ARRAY_BUFFER
export function buildLinkIndices(brain: Brain): { within: Uint16Array; across: Uint16Array } {
  return { within: new Uint16Array(brain.within), across: new Uint16Array(brain.across) };
}

// --- Shader sources (simplified from site/src/app.ts, dropping morph/scan/age) ---

const VIEW = `
  uniform vec2 uRes, uCentre;
  uniform vec4 uRot;
  uniform float uScale, uPoint, uAlpha;
  varying vec4 vCol;
  vec2 view(vec3 p) {
    float x1 = p.x * uRot.x + p.z * uRot.y;
    float z1 = p.z * uRot.x - p.x * uRot.y;
    float z2 = p.y * uRot.w + z1 * uRot.z;
    float k = 4.2 / max(1., 4.2 - z2);
    vec2 at = (uCentre + vec2(x1, -(p.y * uRot.z - z1 * uRot.w)) * uScale * k) / uRes * 2. - 1.;
    gl_Position = vec4(at.x, -at.y, 0., 1.);
    return vec2(k, z2);
  }`;

export const VERT_POINTS = `
  attribute vec3 aBrain, aOff, aMeta;
  uniform float uQ, uLight[5];
  uniform vec3 uTint[5];
  ${VIEW}
  void main() {
    vec3 p = aBrain + aOff * uQ;
    vec2 v = view(p);
    float light = uLight[int(aMeta.x + .5)];
    gl_PointSize = aMeta.z * v.x * uPoint * (.8 + .2 * light);
    vCol = vec4(uTint[int(aMeta.x + .5)],
      (.3 + .7 * clamp((v.y + 1.1) / 2.2, 0., 1.)) * uAlpha * light);
  }`;

export const VERT_SPARKS = `
  attribute vec3 aPos;
  attribute vec4 aCol;
  ${VIEW}
  void main() {
    vec2 v = view(aPos);
    gl_PointSize = 2.6 * v.x * uPoint;
    vCol = vec4(aCol.rgb, aCol.a * uAlpha);
  }`;

export const FRAG_INK = `
  precision mediump float;
  varying vec4 vCol;
  uniform float uRound;
  void main() {
    float a = 1.;
    if (uRound > .5) a = smoothstep(1., .3, length(gl_PointCoord - .5) * 2.);
    gl_FragColor = vec4(vCol.rgb, vCol.a * a);
  }`;
