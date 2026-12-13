// Nothing about any store is written into this page. It reads the report data served next to it:
// data/index.json lists the stores and data/<slug>/report.json is each store's report (web/build_data.py writes both).
// ?store=<slug> picks the store; otherwise the first one that has brain-model data.
// The shapes this page reads. Report data comes from web/build_data.py; a scan result from the scan API (src/scan.ts).
type Series = { seconds: number[]; [region: string]: number[] };
type Tribe = { seconds: number[]; stimulus?: string; regions: { name: string; values: number[] }[] };
type Step = { kind: string; text: string; note?: string; lit?: Record<string, number>; when?: number; sheets?: boolean };
type Shot = { kind: string; tags: [string, string]; before: string; after: string; text: string; note: string };
type Run = { ok: boolean; turns: number };
type Store = { slug: string; name: string; host?: string; brain?: boolean };
type Page = { series: Series | null; stimulus: string; story: Step[]; shots: Shot[]; stores: Store[]; runs: Run[];
              slug?: string | null; name?: string; mcp_url?: string; checkout?: string; price?: string };
type Job = { status: string; host?: string; url?: string; stage?: string; elapsed?: number; detail?: unknown; error?: string;
             result?: { url: string; host: string; tribe: Tribe | null; images: { before: string; after: string } | null } };

const get = async (path: string): Promise<any> => { const r = await fetch('data/' + path); if (!r.ok) throw new Error(`${path}: ${r.status}`); return r.json(); };
const median = (list: number[]): number | null => { const a = [...list].sort((x, y) => x - y), m = a.length >> 1; return a.length ? (a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2) : null; };
function brainStory(name: string, t: Tribe | null | undefined): { series: Series | null; stimulus: string; story: Step[] } {  // the series the scan scene plays, and one sentence each for its highest and lowest point
  const regions = (t?.regions || []).filter(r => r.values.length === t.seconds.length);
  const series: Series | null = regions.length ? { seconds: t.seconds, ...Object.fromEntries(regions.map(r => [r.name, r.values])) } : null;
  const points = regions.flatMap(r => r.values.map((v, i) => ({ v, i, name: r.name })));
  return { series, stimulus: t?.stimulus || '', story: !series ? [] : ([['highest', 1], ['lowest', -1]] as const).map(([word, sign]): Step => {
    const at = points.reduce((a, b) => (b.v - a.v) * sign > 0 ? b : a), region = at.name.split(' (')[0];
    return { kind: `${name} · predicted by the brain model`, lit: { [at.name]: sign }, when: at.i / Math.max(1, t.seconds.length - 1),
             text: `${region[0].toUpperCase()}${region.slice(1)} activity is predicted ${word} ${t.seconds[at.i]} seconds into the scroll.` };
  }) };
}
const gazeShot = (name: string, before: string, after: string): Shot => ({ kind: `${name} · predicted by the gaze model`, tags: ['The page', 'Predicted gaze'], before, after,
  text: 'The page as it is, and where an average visitor is predicted to look first.',
  note: 'Gaze is predicted by Foveacast for an average first look. It is not a recording of real visitors, and it does not predict clicks.' });
function fromReport(R: any, stores: Store[], proof: any): Page {
  const name = R.store.name, brain = brainStory(name, R.human?.tribe);  // tribe is only present when the brain model ran on real data for this scan
  const sum = R.agent?.summary, turns = median((R.agent?.runs || []).map((r: any) => r.turns).filter(Number.isFinite));
  const runs: Run[] = (R.agent?.runs || []).map((r: any) => ({ ok: !!r.success, turns: r.turns }));
  if (sum?.runs) brain.story.push({ kind: `${name} · observed in benchmark runs`, sheets: true,
                                    note: runs.length ? 'Each moving light is one of those runs, making one hop per turn. The ones that stop short failed.' : '',
                                    text: `${sum.succeeded} of ${sum.runs} AI shopper runs succeeded${turns === null ? '' : `, in a median of ${turns} turns`}.` });
  const at = (file: string) => `data/${R.store.slug}/${file}`, im = R.images || {}, shots: Shot[] = [];
  if (im.screenshot && im.gaze) shots.push(gazeShot(name, at(im.screenshot), at(im.gaze)));
  if (proof?.images) shots.push({ kind: `${name} · observed in benchmark runs`, tags: ['Before the fix', 'After the fix'], before: at(proof.images.before), after: at(proof.images.after),
    text: `With "${proof.fix_text}" shown on the plan card, the AI shopper picked the wrong plan in ${proof.all.fix} of ${proof.all.runs} runs. Before the fix it was ${proof.all.original} of ${proof.all.runs}.`,
    note: `Task: "${proof.prompt}" Model: ${proof.model}.` });
  return { ...brain, shots, slug: R.store.slug, name, runs, stores, mcp_url: R.store.mcp_url, checkout: R.legible?.checkout, price: R.legible?.price };
}
// What a visitor may type in the box: yourstore.whop.site, whop.com/yourstore, or the bare whop.com route.
function storeOf(raw: string): { key: string; url: string } | null {
  const [host, route] = raw.trim().toLowerCase().replace(/^https?:\/\//, '').replace(/^www\./, '').replace(/[?#].*$/, '').split('/');
  if (/^[a-z0-9-]+\.whop\.site$/.test(host)) return { key: host, url: `https://${host}/` };
  const name = host === 'whop.com' ? route : route === undefined ? host : '';
  return /^[a-z0-9-]+$/.test(name || '') ? { key: name, url: `https://whop.com/${name}/` } : null;
}
const params = new URLSearchParams(location.search), scanId = params.get('scan');
let TRY: { api?: string; vizUrl?: string } | null = null, job: Job | null = null;  // the scan service's address, when one is deployed, and the scan this page was opened for
let D: Page;
try {
  const { stores } = await get('index.json');
  const reports: any[] = (await Promise.all(stores.map((st: Store) => get(st.slug + '/report.json').catch(() => null)))).filter(Boolean);
  const want = new URLSearchParams(location.search).get('store');
  const R = reports.find(r => r.store.slug === want) || reports.find(r => r.human?.tribe) || reports[0];
  if (!R) throw new Error('no store report');
  D = fromReport(R, stores.flatMap((st: Store) => { const r = reports.find(x => x.store.slug === st.slug); return r ? [{ ...st, brain: !!r.human?.tribe }] : []; }),
                 await get(R.store.slug + '/proof.json').catch(() => null));  // only a store with a confirmed fix has one
  TRY = await get('try.json').catch(() => null);
  if (scanId === 'preview') { job = { status: 'preview', host: 'yourstore.whop.site' }; document.body.classList.add('scanmode'); }  // the scanning screen on its own, to look at
  else if (scanId === 'new' && TRY?.api) {  // opened by the Scan button: this page starts the scan itself, so the click lands here at once
    const st = storeOf(new URLSearchParams(location.search).get('url') || '');
    job = st ? { status: 'starting', host: st.key, url: st.url } : { status: 'failed', detail: 'Paste a Whop store: yourstore.whop.site or whop.com/yourstore' };
    document.body.classList.add('scanmode');
  } else if (scanId && TRY?.api) {
    job = await fetch(`${TRY.api}/scan/${encodeURIComponent(scanId)}`).then(r => r.json() as Promise<Job>).catch(() => ({ status: 'failed' }));
    const res = job!.status === 'done' && job!.result;
    if (res) {  // a finished scan: the people side only, so no AI shopper step and no fixes
      const brain = brainStory(res.host, res.tribe);
      if (!brain.series) brain.story = [{ kind: `${res.host} · no result`, text: 'The brain model did not run for this scan, so there is nothing to show.' }];
      D = { ...D, ...brain, shots: res.images ? [gazeShot(res.host, res.images.before, res.images.after)] : [], slug: null, name: res.host, runs: [], mcp_url: D.mcp_url?.replace(/[^/]*$/, storeOf(res.url)?.key || res.host) };
      document.body.classList.add('scanresult');
    } else document.body.classList.add('scanmode');
  }
} catch (err) {
  console.error(err);
  document.body.classList.add('nodata');
  D = { series: null, stimulus: '', shots: [], stores: [], runs: [], story: [{ kind: 'No data', text: 'The report data did not load.' }] };
}
const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
const el = (tag: string, props: Record<string, unknown> = {}, ...kids: (Node | string | null)[]): HTMLElement => { const n = Object.assign(document.createElement(tag), props); n.append(...kids.filter((k): k is Node | string => k !== null && k !== '')); return n; };
const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;

// --- Demo tab: plays a recorded optimization run in the loop dashboard. Only where the dashboard has an address (try.json's
//     vizUrl, a local demo build) and a demo store is named (data/demo.json); the store is data, not page text. ---
get('demo.json').then(({ store, url }: { store?: string; url?: string }) => {
  const at = url || TRY?.vizUrl;  // a hosted copy of the dashboard, else the local one
  if (!store || !at) return;
  const viz = new URL(at, location.href);
  viz.search = '?demo=' + encodeURIComponent(store);
  const tab = $<HTMLAnchorElement>('demotab');
  tab.href = viz.href;
  tab.hidden = false;
}).catch(() => {});  // no demo.json: no tab
const clamp = (x: number) => Math.min(1, Math.max(0, x)), smooth = (x: number) => x * x * (3 - 2 * x);

// --- The story: one sentence per step, and what the network shows while that step is on screen ---
const steps = D.story.map(step => {
  const node = el('section', { className: 'step reveal' }, el('p', { className: 'label fade' }, step.kind), el('h2', {}, step.text), step.note ? el('p', { className: 'small fade', style: '--d: 3' }, step.note) : '');
  $('story').append(node);
  return { node, ...step };
});
const shots = D.shots.map(shot => {
  const frame = el('div', { className: 'cmp-frame fade', style: '--cut: 50%; --d: 3' }, el('div', {}, el('img', { src: shot.before, alt: shot.tags[0], loading: 'lazy' }), el('img', { src: shot.after, alt: shot.tags[1], loading: 'lazy' }), el('i')));
  const range = el('input', { type: 'range', min: 0, max: 100, value: 50, ariaLabel: `Slide from ${shot.tags[0]} to ${shot.tags[1]}` }) as HTMLInputElement;
  range.addEventListener('input', () => frame.style.setProperty('--cut', range.value + '%'));
  const node = el('section', { className: 'cmp reveal' }, el('p', { className: 'label fade' }, shot.kind), el('h2', {}, shot.text),
    el('label', { className: 'cmp-ctl fade', style: '--d: 2' }, el('span', {}, shot.tags[0]), range, el('span', {}, shot.tags[1])), frame, el('p', { className: 'small fade', style: '--d: 4' }, shot.note));
  $('shots').append(node);
  return node;
});
$('foot').append(
  el('p', {}, (D.series ? 'Brain-region activity is predicted by TRIBE v2 (CC BY-NC) for an average viewer; it is not a measurement of real visitors or an emotion.' +
                          (D.stimulus ? ` Its input was thin: ${D.stimulus}.` : '')
                        : 'No brain-model result is shown for this store: the model did not run on real data for its scan, so the brain stays uncoloured.') +
    ' The brain is an illustration: its points and signals are not real neurons, regions are placed approximately, and ACC and vmPFC sit on the inner surface.' +
    (job ? ' This scan covers the people side only: AI shoppers were not run on this store.'
         : ' AI shopper results are benchmark runs on this store; the sheets of points beside them are a shape, not a view inside any AI model.')),
  D.stores.length > 1 ? el('p', {}, 'Stores: ', ...D.stores.flatMap((st, i) => [i ? ' · ' : '', st.slug === D.slug ? st.name : el('a', { href: '?store=' + encodeURIComponent(st.slug) }, st.name)])) : '');

// --- Agent replay: "Watch an AI agent shop this store" button, only for stores with recorded runs ---
if (D.slug) import('./agent-replay/replay.js').then(m => m.mountAgentReplay($('foot'), { store: D.slug!, name: D.name })).catch(() => {});

// --- Scan helpers (hoisted so both the submit handler and the page-load scan path can use them) ---
const STAGE: Record<string, string> = { capture: 'Capturing the page and predicting gaze', brain: 'Running the brain model on the scroll', finish: 'Writing up the result' };
const clock = (sec: number) => `${Math.floor(sec / 60)}:${String(Math.floor(sec % 60)).padStart(2, '0')}`;
const showScan = (j: Job) => {
  $('scanhost').textContent = j.host || 'This scan';
  if (j.status === 'preview') $('scanstage').textContent = 'A preview of the scanning screen. No scan is running.';
  else if (j.status === 'starting') $('scanstage').textContent = 'Starting the scan';
  else if (j.status === 'running') {
    $('scanstage').replaceChildren(el('b', {}, clock(j.elapsed || 0)), ' · ' + (STAGE[j.stage!] || 'Running'));
    $('scannote').textContent = 'A scan takes several minutes. You can leave: this address reopens it.';
  } else {
    $('scanlabel').textContent = 'Scan stopped';
    $('scanstage').textContent = typeof j.detail === 'string' ? j.detail : j.error || 'This scan could not be found or did not finish.';
    $('scannote').replaceChildren(el('a', { href: location.pathname }, 'Back to the report'));
  }
};
const pollScan = (id: string, wait = 5000) => setTimeout(async () => {
  const j = await fetch(`${TRY!.api}/scan/${encodeURIComponent(id)}`).then(r => r.json()).catch(() => null);
  if (j?.status === 'done') return location.replace(`?scan=${encodeURIComponent(id)}&play=1`);
  if (j) showScan(j);
  if (!j || j.status === 'running') pollScan(id);
}, wait);
const startScan = (host: string, url: string) => {
  fetch(TRY!.api + '/scan', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ url }) })
    .then(async r => ({ ok: r.ok, j: await r.json().catch(() => null) }), () => ({ ok: false, j: null }))
    .then(({ ok, j }) => {
      if (!ok || !j?.id) return showScan({ status: 'failed', host, detail: typeof j?.detail === 'string' ? j.detail : 'The scan service did not answer. Try again in a minute.' });
      history.replaceState(null, '', '?scan=' + encodeURIComponent(j.id));
      pollScan(j.id, 0);
    });
};

// --- Agent-ready ---
if (D.checkout) { $('buy').textContent = `Get Legible for your store${D.price ? ', ' + D.price : ''} on Whop`; $<HTMLAnchorElement>('buy').href = D.checkout; } else $('buy').remove();
if (D.slug && D.mcp_url) $('mcp').replaceChildren("This store's MCP server: ", el('code', {}, D.mcp_url)); else $('mcp').remove();
const say = (text: string) => { $('live').textContent = text; };
if (TRY?.api || TRY?.vizUrl) {
  // --- Typing animation: cycles through example Whop URLs when the input is idle ---
  const DEMO_URLS = ['yourstore.whop.site', 'whop.com/designforge', 'glowup-fitness.whop.site', 'whop.com/codementor', 'cryptovault.whop.site'];
  const demoEl = $('typedemo'), storeInput = $<HTMLInputElement>('store');
  let demoIdx = 0, demoPos = 0, demoDeleting = false, demoTimer: ReturnType<typeof setTimeout> | null = null, demoActive = true;
  const textSpan = document.createTextNode('');
  demoEl.insertBefore(textSpan, demoEl.firstChild);
  function demoTick() {
    if (!demoActive) return;
    const word = DEMO_URLS[demoIdx];
    if (!demoDeleting) {
      demoPos++;
      textSpan.textContent = word.slice(0, demoPos);
      if (demoPos >= word.length) { demoDeleting = true; demoTimer = setTimeout(demoTick, 1500); }
      else demoTimer = setTimeout(demoTick, 60);
    } else {
      demoPos--;
      textSpan.textContent = word.slice(0, demoPos);
      if (demoPos <= 0) { demoDeleting = false; demoIdx = (demoIdx + 1) % DEMO_URLS.length; demoTimer = setTimeout(demoTick, 300); }
      else demoTimer = setTimeout(demoTick, 30);
    }
  }
  function demoShow() { demoEl.hidden = false; demoActive = true; demoTick(); }
  function demoHide() { demoEl.hidden = true; demoActive = false; if (demoTimer) { clearTimeout(demoTimer); demoTimer = null; } }
  storeInput.addEventListener('focus', demoHide);
  storeInput.addEventListener('blur', () => { if (!storeInput.value) { demoPos = 0; textSpan.textContent = ''; demoShow(); } });
  storeInput.addEventListener('input', () => { if (storeInput.value) demoHide(); });
  demoTick();

  // --- Submit: scan in-page instead of opening a new tab ---
  $('try').addEventListener('submit', e => {
    e.preventDefault();
    const st = storeOf($<HTMLInputElement>('store').value);
    if (!st) return say('Paste a Whop store: yourstore.whop.site or whop.com/yourstore');
    // A local demo: the loop dashboard (viz/ + loop/server.py) scans the store in its own tab.
    if (TRY?.vizUrl) return void window.open(TRY.vizUrl + encodeURIComponent(st.url), '_blank', 'noopener');
    demoHide();
    job = { status: 'starting', host: st.key, url: st.url };
    document.body.classList.add('scanmode');
    $('scan').hidden = false;
    showScan(job);
    history.replaceState(null, '', '?scan=new&url=' + encodeURIComponent(st.url));
    startScan(st.key, st.url);
  });
  // Pasting a store address starts the scan; the paste lands in the box first.
  $('store').addEventListener('paste', () => setTimeout(() => storeOf($<HTMLInputElement>('store').value) && $<HTMLFormElement>('try').requestSubmit()));
} else $('try').remove();

// --- Scanning: this page was opened for a scan that is still running. ---
const SCAN = document.body.classList.contains('scanmode');
if (SCAN) {
  $('scan').hidden = false; showScan(job!);
  if (job!.status === 'running') pollScan(scanId!);
  if (job!.status === 'starting') startScan(job!.host!, job!.url!);
}

// --- The network: ten thousand points in the shape of a brain, drawn in 3D behind the whole page (WebGL, no library).
//     Scrolling takes it apart into the brain model's four region groups and plays the scan: each group is tinted and
//     fires by its predicted activity. Later chapters move it aside, and for the AI shoppers it re-forms into sheets.
//     The points and signals are an illustration; only tint and firing rate come from the scan. ---
const xv = $('top'), pin = $('pin'), cv = $<HTMLCanvasElement>('net'), lead = $<HTMLCanvasElement>('lead'), pen = lead.getContext('2d')!;
const gl = cv.getContext('webgl', { alpha: false, antialias: true });
const T = D.series?.seconds, names = D.series ? Object.keys(D.series).filter(k => k !== 'seconds') : [];
const peak = Math.max(1, ...names.flatMap(k => D.series[k].map(Math.abs)));
// The region groups, in label order top to bottom. Each shows the series whose name starts with its key.
const REG = ['fronto-parietal', 'lateral prefrontal', 'visual', 'orbitofrontal'].map(key => ({ name: names.find(n => n.startsWith(key)), v: 0, at: null }));
// heat: each region group's predicted activity right now (+1 well above its average, -1 well below), which sets its colour,
// its brightness and how busy its signals are. It follows the scan's own timeline: playing on a loop by itself, scrubbed by
// the scroll inside the scan scene (scrub), or held at one moment by a story step (hold, when), with em as each group's emphasis.
const S: { stuck?: boolean; [k: string]: any } = { q: 0, live: 0, run: 0, morph: 0, turn: 0, cx: 0, cy: 0, s: 1, dim: 1, tags: 0, heat: [0, 0, 0, 0], scan: 0, scrub: 0, hold: 0, when: 0, em: [1, 1, 1, 1] };  // the scene, set from the scroll by scene()
xv.classList.toggle('still', !D.series);

// Points: a few ellipsoids, sampled on their surface (some inside). x is front, y is up, z is the viewer's side.
const LAYERS = 6, SIDE = 41, PER = SIDE * SIDE, N = LAYERS * PER;  // 10,086 points, which also fill six sheets of 41 x 41
const rand = (a => () => { a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; })(11);
const SHAPES = [  // centre, radii, share of the points, the side of the middle it keeps to
  { c: [0, .06, .37], r: [1, .6, .4], share: .367, side: 1, hemi: true }, { c: [0, .06, -.37], r: [1, .6, .4], share: .367, side: -1, hemi: true },
  { c: [.2, -.34, .52], r: [.52, .2, .22], share: .065, side: 1 }, { c: [.2, -.34, -.52], r: [.52, .2, .22], share: .065, side: -1 },  // temporal lobes
  { c: [-.62, -.5, 0], r: [.32, .2, .48], share: .107, side: 0, part: 'cerebellum' }, { c: [-.3, -.74, 0], r: [.09, .3, .09], share: .029, side: 0, part: 'stem' },
];
const inside = (o, p) => p.reduce((sum, v, j) => sum + ((v - o.c[j]) / o.r[j]) ** 2, 0) < .9;
const pts = [], groups = [];  // a point is [x, y, z, region or -1, group]; a group moves as one piece
for (const s of SHAPES) for (let made = 0, tries = 0, n = Math.round(N * s.share); made < n && tries < n * 30; tries++) {
  const d = [rand() * 2 - 1, rand() * 2 - 1, rand() * 2 - 1], len = Math.hypot(...d);
  if (len > 1 || len < .2) continue;
  const deep = s.hemi && rand() < .16, k = (deep ? .3 + rand() * .55 : 1 - rand() * .05) / len;
  const p = d.map((v, j) => s.c[j] + v * k * s.r[j]);
  if (s.hemi && p[1] < s.c[1] - .3) p[1] = s.c[1] - .3 + (p[1] - s.c[1] + .3) * .4;  // flat underside
  if (s.side && p[2] * s.side < .04) continue;                                       // the gap between the hemispheres
  if (!deep && SHAPES.some(o => o !== s && inside(o, p))) continue;
  const up = p[1] - s.c[1];  // approximate placement: back is visual, front splits into upper and lower, the top band is fronto-parietal
  const region = !s.hemi ? -1 : p[0] < -.58 ? 2 : p[0] > .42 ? (up > -.02 ? 1 : 3) : up > .2 ? 0 : -1;
  const name = region >= 0 ? region + ':' + s.side : s.part || 'rest' + s.side;
  let g = groups.findIndex(x => x.name === name);
  if (g < 0) g = groups.push({ name, region, sum: [0, 0, 0], n: 0 }) - 1;
  groups[g].n++; p.forEach((v, j) => groups[g].sum[j] += v);
  pts.push([...p, region, g]); made++;
}
while (pts.length < N) pts.push([...pts[Math.floor(rand() * pts.length)]]);  // rounding, or a shape that ran out of tries
pts.length = N;
groups.forEach(g => {  // each piece leaves along the line from the middle of the brain through its own middle
  g.c = g.sum.map(v => v / g.n);
  const len = Math.hypot(...g.c) || 1;
  g.off = g.name.startsWith('rest') ? [0, 0, Math.sign(g.c[2]) * .08] : g.c.map(v => v / len * (g.region >= 0 ? .34 : .2));
});
const regOf = pts.map(p => p[3]), grpOf = pts.map(p => p[4]), waitOf = pts.map(() => rand());

// The second shape: the same points as six flat sheets, back to front. Each point goes to a nearby place in its sheet.
const NT = new Float32Array(N * 3), cellOf = new Int32Array(N), atCell = new Int32Array(N);
const byFront = pts.map((_, i) => i).sort((a, b) => pts[a][0] - pts[b][0]);
for (let L = 0; L < LAYERS; L++) {
  const sheet = byFront.slice(L * PER, (L + 1) * PER).sort((a, b) => pts[a][1] - pts[b][1]);
  for (let r = 0; r < SIDE; r++) sheet.slice(r * SIDE, (r + 1) * SIDE).sort((a, b) => pts[a][2] - pts[b][2]).forEach((i, c) => {
    NT.set([(L - (LAYERS - 1) / 2) * .4, (r / (SIDE - 1) - .5) * 1.24, (c / (SIDE - 1) - .5) * 1.24], i * 3);
    cellOf[i] = L * PER + r * SIDE + c; atCell[cellOf[i]] = i;
  });
}
// Links. Brain: every point to its three nearest (found through a grid of buckets). Sheets: along each sheet and on to the next.
const slot = (x, y, z) => Math.floor(x * 10) + 32 + (Math.floor(y * 10) + 32) * 64 + (Math.floor(z * 10) + 32) * 4096, buckets = new Map();
pts.forEach((p, i) => { const k = slot(p[0], p[1], p[2]); buckets.has(k) ? buckets.get(k).push(i) : buckets.set(k, [i]); });
const near = pts.map(() => []), linked = new Set(), within = [], across = [], sheets = [];
pts.forEach((a, i) => {
  const best = [[.01, -1], [.01, -1], [.01, -1]];
  for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) for (let dz = -1; dz <= 1; dz++)
    for (const j of buckets.get(slot(a[0] + dx * .1, a[1] + dy * .1, a[2] + dz * .1)) || []) {
      const d = (a[0] - pts[j][0]) ** 2 + (a[1] - pts[j][1]) ** 2 + (a[2] - pts[j][2]) ** 2;
      if (j !== i && d < best[2][0]) { best[2] = [d, j]; best.sort((u, v) => u[0] - v[0]); }
    }
  for (const [, j] of best) {
    const key = Math.min(i, j) * N + Math.max(i, j);
    if (j < 0 || linked.has(key)) continue;
    linked.add(key); near[i].push(j); near[j].push(i);
    (grpOf[i] === grpOf[j] ? within : across).push(i, j);  // links between two pieces stretch thin when the brain comes apart
  }
});
for (let k = 0; k < N; k++) {
  if (k + PER < N) sheets.push(atCell[k], atCell[k + PER]);
  if (k % PER + SIDE < PER) sheets.push(atCell[k], atCell[k + SIDE]);
  if (k % SIDE + 1 < SIDE) sheets.push(atCell[k], atCell[k + 1]);
}

// Signals hop from point to point. A region above its average fires more and faster; one below it, less.
const level = r => r < 0 ? .3 : clamp(.5 + .5 * S.heat[r]);
const pulses = Array.from({ length: 700 }, () => ({ a: 0, b: 0, t: 1, life: 0, speed: 2 })), sparks = new Float32Array(pulses.length * 14);
// On the sheets each moving light is one real benchmark run. It makes one hop per turn the run took: a run that succeeded
// crosses to the far sheet, one that failed stops short and goes grey. All runs replay together on a loop.
const HOP = .45, RUNS = D.runs.slice(0, 40).map(run => {
  const turns = Math.max(1, Math.min(12, Math.round(run.turns) || 1)), far = run.ok ? LAYERS - 1 : LAYERS - 3;
  let r = 5 + Math.floor(rand() * (SIDE - 10)), c = 5 + Math.floor(rand() * (SIDE - 10));
  const path = [atCell[r * SIDE + c]];
  for (let k = 1; k <= turns; k++) {
    r = Math.max(0, Math.min(SIDE - 1, r + Math.round((rand() - .5) * 9))); c = Math.max(0, Math.min(SIDE - 1, c + Math.round((rand() - .5) * 9)));
    path.push(atCell[Math.round(k / turns * far) * PER + r * SIDE + c]);
  }
  return { path, turns, ok: run.ok };
}), CYCLE = Math.max(1, ...RUNS.map(run => run.turns)) * HOP + RUNS.length * .2 + 2.6;
function showRuns(t) {
  sparks.fill(0);
  let n = 0;
  RUNS.forEach((run, which) => {
    const tau = (t + 1000 - which * .2) % CYCLE, h = tau / HOP, fade = clamp((CYCLE - tau) / .8), dead = h >= run.turns && !run.ok;
    const c = (dead ? GREY : HOT).map(x => x / 255);
    for (let k = 0; k < run.turns; k++, n++) {
      if (h < k) continue;
      const u = Math.min(1, h - k), lead = u < 1 || k === run.turns - 1;  // the light itself, or where the run ended
      whereIs(run.path[k]); const a = [...spot]; whereIs(run.path[k + 1]);
      sparks.set([...a, ...c, .55 * fade, ...a.map((x, j) => x + (spot[j] - x) * u), ...c, (lead ? (dead ? .6 : 1) : .55) * fade], n * 14);
    }
  });
}
function hop(pl) {
  let next = [];
  if (S.morph > .5) {  // as sheets, signals run forward from sheet to sheet
    if (pl.life-- > 0 && cellOf[pl.b] + PER < N) pl.a = pl.b;
    else { pl.a = atCell[Math.floor(Math.random() * PER)]; pl.life = LAYERS; }
    next = [atCell[cellOf[pl.a] + PER]]; pl.speed = 1.2 + Math.random();
  } else {
    const whole = S.q < .5;  // once apart, a signal stays inside its piece
    if (pl.life-- > 0) next = near[pl.b].filter(j => j !== pl.a && (whole || grpOf[j] === grpOf[pl.b]));
    if (next.length) pl.a = pl.b;
    else for (let tries = 0; tries < 12 && !next.length; tries++) {
      const i = Math.floor(Math.random() * N);
      if (Math.random() < .1 + .9 * level(regOf[i])) { pl.a = i; pl.life = 4 + Math.random() * 8; next = near[i].filter(j => whole || grpOf[j] === grpOf[i]); }
    }
    pl.speed = 1.4 + 2.2 * level(regOf[pl.a]);
  }
  if (!next.length) return pl.t = 1;
  pl.b = next[Math.floor(Math.random() * next.length)]; pl.t = 0;
}
const spot = [0, 0, 0];
function whereIs(i) {  // a point's place right now, before the view turns it: the same sum the shader does
  const off = groups[grpOf[i]].off;
  let m = clamp(S.morph * 1.6 - waitOf[i] * .6); m = m * m * (3 - 2 * m);
  for (let j = 0; j < 3; j++) { const b = pts[i][j] + off[j] * S.q; spot[j] = b + (NT[i * 3 + j] - b) * m; }
}

// One label per predicted series: the region's name, tied to its group by a line.
const tags: { name: string; node: HTMLElement; reg: any; x: number; y: number }[] = [];
if (D.series) {
  [...REG.filter(r => r.name).map(r => r.name), ...names.filter(n => !REG.some(r => r.name === n))].forEach(name => {
    const node = el('div', { className: 'xv-tag' }, el('i', {}, String(tags.length + 1).padStart(2, '0')), el('b', {}, name.split(' (')[0]));
    pin.append(node);
    tags.push({ name, node, reg: REG.find(r => r.name === name), x: 0, y: 0 });
  });
  $('bline').textContent = 'Predicted brain-region activity for an average viewer as this page scrolls. Orange is above a region\'s own average, blue below. A model\'s prediction, not a measurement.';
}

// Where the network sits while each step is on screen: centre (share of the width), size, shape (0 brain, 1 sheets),
// brightness, turn, and how far each region group is lit (f0-f3, +1 warm to -1 cool).
const FACING = [0, -.35, 1.45, -.35];  // the turn that brings each region group round to the viewer
const POSES: [HTMLElement, Record<string, number>][] = steps.map((step): [HTMLElement, Record<string, number>] => {
  const lit = Object.entries(step.lit || {}).map(([name, sign]) => [REG.findIndex(r => r.name === name), sign]).filter(([i]) => i >= 0);
  return [step.node, { x: .7, k: .92, morph: step.sheets ? 1 : 0, dim: step.sheets && D.runs.length ? .45 : 1,  // the sheets step back so the runs read
                       turn: step.sheets ? -.75 : lit.length ? FACING[lit[0][0]] : 0,
                       ...(lit.length ? { hold: 1, when: step.when, ...Object.fromEntries(REG.map((_, i) => ['e' + i, i === lit[0][0] ? 1 : .3])) }
                                      : { e0: 0, e1: 0, e2: 0, e3: 0 }) }];  // a brain step holds the scan at its moment; the sheets are not a brain
});
shots.forEach(node => POSES.push([node, { x: .5, k: 1.3, morph: 0, dim: .12, turn: 0 }]));  // the brain steps back behind the images
POSES.push([$('ready'), { x: .5, k: 1.3, morph: 0, dim: .3, turn: 0 }]);
const warmth = v => Math.sign(v) * Math.min(1, Math.abs(v) / peak) ** .7;
// The scroll sets the scene: the name leaves, the brain moves to the middle and comes apart, the scan plays,
// and then each step takes the network to its own pose.
function scene(p) {
  const W = innerWidth, H = innerHeight, wide = W > 880, out = smooth(clamp(p / .09)), mid = smooth(clamp(p / .16));
  S.run = D.series ? clamp((p - .48) / .52) : 0;
  const pose = { x: wide ? .6 - .16 * mid : .5, y: wide ? .43 + .04 * mid : .4, k: 1, morph: 0, dim: 1, turn: -.3 * S.run, hold: 0, when: S.when, scrub: smooth(clamp((p - .4) / .08)), e0: 1, e1: 1, e2: 1, e3: 1,
                 q: D.series ? smooth(clamp((p - .1) / .3)) : 0, live: D.series ? smooth(clamp((p - .26) / .12)) : 0 };
  for (const [node, to] of POSES) {  // a step takes over as its top edge climbs the screen
    if (!node.offsetParent) continue;  // a hidden step has no place on the page
    const u = smooth(clamp((H * .9 - node.getBoundingClientRect().top) / (H * .7)));
    const goal = { y: .5, q: 0, live: 0, hold: 0, when: pose.when, scrub: 0, e0: 1, e1: 1, e2: 1, e3: 1, ...to, ...(wide ? {} : node.id === 'ready' ? { x: .5, k: .9, dim: .22 } : { x: .5, y: .3, k: .9 }) };
    if (u) for (const key in goal) pose[key] += (goal[key] - pose[key]) * u;
  }
  if (SCAN) Object.assign(pose, { x: wide ? .66 : .5, y: wide ? .5 : .3, k: wide ? .7 : .62, morph: 0, dim: 1, turn: .25, q: 0, live: 0 });
  S.scan = SCAN ? 1 : 0;
  Object.assign(S, { q: pose.q, live: pose.live, morph: pose.morph, dim: pose.dim, turn: pose.turn, cx: W * pose.x, cy: H * pose.y,
                     scrub: pose.scrub, hold: pose.hold, when: pose.when, em: [pose.e0, pose.e1, pose.e2, pose.e3] });
  S.s = Math.min(W * (wide ? .24 : .4), H * (wide ? .36 : .22)) * (1 - .2 * S.q) * pose.k;
  $('hero').style.cssText = `opacity: ${1 - out}; transform: translateY(${-32 * out}px); visibility: ${out < 1 ? 'visible' : 'hidden'}`;
  if (D.series) {
    S.stuck = pin.getBoundingClientRect().top > -8;
    $('bline').classList.toggle('in', p > .1 && S.stuck);
    tags.forEach((tag, row) => {
      tag.y = wide ? H * .26 + row * H * .14 : H * .6 + (row >> 1) * 48;
      tag.node.style.transform = `translate(${wide ? 0 : 24 + (row & 1) * (W - 24) / 2}px, ${tag.y}px)`;
      tag.node.classList.toggle('on', S.live > .3 && S.stuck);
      tag.x = W - parseFloat(getComputedStyle(tag.node).right) - tag.node.offsetWidth - 12;
    });
  }
  if (calm) draw(performance.now());
}

// Drawing happens on the graphics card: one buffer of points, drawn as dots and, through lists of pairs, as links.
const VIEW = `uniform vec2 uRes, uCentre; uniform vec4 uRot; uniform float uScale, uPoint, uAlpha; varying vec4 vCol;
  vec2 view(vec3 p) {  // turn, tilt, perspective; returns the scale and the depth
    float x1 = p.x * uRot.x + p.z * uRot.y, z1 = p.z * uRot.x - p.x * uRot.y, z2 = p.y * uRot.w + z1 * uRot.z, k = 4.2 / max(1., 4.2 - z2);
    vec2 at = (uCentre + vec2(x1, -(p.y * uRot.z - z1 * uRot.w)) * uScale * k) / uRes * 2. - 1.;
    gl_Position = vec4(at.x, -at.y, 0., 1.); return vec2(k, z2); }`;
// While a scan runs (uScan.x), the brain is cut into slices along its length and a plane of light (at uScan.y, moving
// in direction uScan.z) passes through them: points on the plane flare, the ones it has just passed glow and fade.
const POINTS = `attribute vec3 aBrain, aNet, aFrom, aOff, aMeta; uniform float uQ, uMorph, uAge, uSlab, uLight[5]; uniform vec3 uTint[5], uScan; ${VIEW}
  void main() {
    float e = 1. - pow(1. - clamp((uAge - aMeta.y * .9) / 1.6, 0., 1.), 4.);  // points fall into place on load
    float m = clamp(uMorph * 1.6 - aMeta.y * .6, 0., 1.); m = m * m * (3. - 2. * m);
    vec3 b = aBrain + aOff * uQ; b.x += floor(aBrain.x / uSlab + .5) * .16 * uScan.x;
    vec3 p = mix(mix(aFrom, b, e), aNet, m); vec2 v = view(p);
    float d = (p.x - uScan.y) * uScan.z, hit = exp(-d * d * 60.), glow = uScan.x * max(hit, d < 0. ? exp(d * 1.5) * .9 : 0.);
    float light = uLight[int(aMeta.x + .5)];  // a region far from its average burns brighter
    gl_PointSize = aMeta.z * v.x * uPoint * (1. + 1.4 * hit * uScan.x) * (.8 + .2 * light);
    vCol = vec4(mix(uTint[int(aMeta.x + .5)], vec3(1., .54, .24), glow), (.3 + .7 * clamp((v.y + 1.1) / 2.2, 0., 1.)) * uAlpha * light * mix(1., .3 + 1.5 * glow, uScan.x)); }`;
const SPARKS = `attribute vec3 aPos; attribute vec4 aCol; ${VIEW}
  void main() { vec2 v = view(aPos); gl_PointSize = 2.6 * v.x * uPoint; vCol = vec4(aCol.rgb, aCol.a * uAlpha); }`;
const INK = `precision mediump float; varying vec4 vCol; uniform float uRound;
  void main() { float a = 1.; if (uRound > .5) a = smoothstep(1., .3, length(gl_PointCoord - .5) * 2.); gl_FragColor = vec4(vCol.rgb, vCol.a * a); }`;
let dots, glints, pointBuf, sparkBuf, ringBuf, lists = [];
const reach = [0, 1, 2].map(j => pts.reduce((m, q) => Math.max(m, Math.abs(q[j])), 0));  // how far the brain goes along each axis
const ring = new Float32Array(64 * 14);  // the scanner: a hoop around the plane of light
const at = (pr, name) => pr[name] ??= gl.getUniformLocation(pr, name);
const set = (pr, name, ...v) => gl['uniform' + v.length + 'f'](at(pr, name), ...v);
function feed(pr, buf, stride, skip, fields) {
  gl.bindBuffer(gl.ARRAY_BUFFER, buf);
  for (const [name, size] of fields) { const a = gl.getAttribLocation(pr, name); gl.enableVertexAttribArray(a); gl.vertexAttribPointer(a, size, gl.FLOAT, false, stride * 4, skip * 4); skip += size; }
}
if (gl) {
  const program = vertex => {
    const pr = gl.createProgram();
    for (const [type, src] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, INK]]) {
      const sh = gl.createShader(type); gl.shaderSource(sh, src); gl.compileShader(sh);
      if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) console.error(gl.getShaderInfoLog(sh));
      gl.attachShader(pr, sh);
    }
    gl.linkProgram(pr); return pr;
  };
  dots = program(POINTS); glints = program(SPARKS);
  const data = new Float32Array(N * 15);  // per point: brain place, sheet place, where it starts, its piece's way out, then class, wait, size
  pts.forEach((p, i) => data.set([p[0], p[1], p[2], NT[i * 3], NT[i * 3 + 1], NT[i * 3 + 2], ...[0, 1, 2].map(j => p[j] * (1.6 + rand()) + rand() - .5),
                                   ...groups[p[4]].off, p[3] + 1, waitOf[i], .9 + rand()], i * 15));
  pointBuf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, pointBuf); gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
  sparkBuf = gl.createBuffer(); ringBuf = gl.createBuffer();
  lists = [within, across, sheets].map(pairs => {
    const buf = gl.createBuffer(); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, buf); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(pairs), gl.STATIC_DRAW);
    return [buf, pairs.length];
  });
  gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE);  // light adds up where points and signals overlap
} else cv.hidden = true;

// The view: a slow sway, the cursor's pull, and whatever the visitor has dragged it to.
const view = { yaw: 0, pitch: 0, toYaw: 0, toPitch: 0, mx: 0, my: 0, toMx: 0, toMy: 0 };
const GREY = [176, 176, 184], WHITE = [226, 226, 232], HOT = [255, 138, 61], COLD = [96, 150, 255];
const blend = (a, b, u) => a.map((v, j) => v + (b[j] - v) * u);
let rot = [1, 0, 1, 0], ox, oy, oz, born = null, last = 0, inked = false;
function place(x, y, z) {  // the shader's view() on the CPU, for the label lines; leaves ox, oy and oz (depth)
  const x1 = x * rot[0] + z * rot[1], z1 = z * rot[0] - x * rot[1];
  oz = y * rot[3] + z1 * rot[2];
  const k = 4.2 / Math.max(1, 4.2 - oz);
  ox = S.cx + x1 * S.s * k; oy = S.cy - (y * rot[2] - z1 * rot[3]) * S.s * k;
}
function draw(ms) {
  const t = ms / 1000, dt = Math.min(.05, t - last); last = t;
  if (born === null) born = t;
  const age = calm ? 9 : t - born, W = innerWidth, H = innerHeight;
  for (const k of ['yaw', 'pitch']) view[k] += (view['to' + k[0].toUpperCase() + k.slice(1)] - view[k]) * (calm ? 1 : .1);
  view.mx += (view.toMx - view.mx) * .05; view.my += (view.toMy - view.my) * .05;
  const yaw = -.55 + S.turn + (calm ? 0 : Math.sin(t * .3) * .14) + view.yaw + view.mx * .3, pitch = .16 + view.pitch + view.my * .2;
  rot = [Math.cos(yaw), Math.sin(yaw), Math.cos(pitch), Math.sin(pitch)];
  if (T) {  // where the scan's timeline is right now, and so what each region group shows
    const auto = calm ? S.run : 1 - Math.abs(t / (T.length * .8) % 2 - 1), base = auto + (S.run - auto) * S.scrub;
    const pos = (base + (S.when - base) * S.hold) * (T.length - 1), i0 = Math.min(T.length - 1, Math.floor(pos)), i1 = Math.min(T.length - 1, i0 + 1);
    const on = SCAN ? 0 : clamp((age - 2.4) / 1.4);  // the colours arrive once the points have settled
    REG.forEach((r, i) => { if (!r.name) return; const vals = D.series[r.name]; r.v = vals[i0] + (vals[i1] - vals[i0]) * (pos - i0); S.heat[i] = warmth(r.v) * S.em[i] * on; });
  }
  // Tint: grey at its average, warm above, cool below; a signal takes its region's tint.
  const tint = [GREY, ...S.heat.map(h => blend(GREY, h >= 0 ? HOT : COLD, Math.abs(h)))], lit = S.heat.some(h => Math.abs(h) > .02);
  const spark = r => r >= 0 && Math.abs(S.heat[r]) > .02 ? blend(WHITE, S.heat[r] > 0 ? HOT : COLD, Math.abs(S.heat[r])) : lit ? WHITE : HOT;  // orange only means "above average" while regions are lit

  if (gl) {
    const dpr = cv.width / W, wire = clamp((age - 1.1) / 1.2) * S.dim;
    gl.viewport(0, 0, cv.width, cv.height); gl.clearColor(20 / 255, 20 / 255, 21 / 255, 1); gl.clear(gl.COLOR_BUFFER_BIT);
    for (const pr of [dots, glints]) {
      gl.useProgram(pr);
      set(pr, 'uRes', W, H); set(pr, 'uCentre', S.cx, S.cy); set(pr, 'uRot', ...rot); set(pr, 'uScale', S.s); set(pr, 'uPoint', dpr * Math.max(.7, S.s / 280) * (pr === dots ? 1.7 : 1));
    }
    gl.useProgram(dots);
    feed(dots, pointBuf, 15, 0, [['aBrain', 3], ['aNet', 3], ['aFrom', 3], ['aOff', 3], ['aMeta', 3]]);
    const sweep = calm ? 0 : Math.sin(t * .8), plane = sweep * (reach[0] + .9), dir = calm || Math.cos(t * .8) >= 0 ? 1 : -1;
    set(dots, 'uQ', S.q); set(dots, 'uMorph', S.morph); set(dots, 'uAge', age); set(dots, 'uSlab', reach[0] / 4.5); set(dots, 'uScan', S.scan, plane, dir);
    gl.uniform3fv(at(dots, 'uTint'), new Float32Array(tint.flat().map(v => v / 255)));
    const lit01 = T && !SCAN ? 1 - S.morph : 0;  // only a brain with data is lit by it
    gl.uniform1fv(at(dots, 'uLight[0]'), new Float32Array([1 - .3 * lit01, ...S.heat.map(h => 1 + (1.15 * Math.abs(h) - .4) * lit01)]));
    set(dots, 'uRound', 0);
    [.2 * (1 - S.morph), .2 * (1 - S.morph) * (1 - .75 * S.q), .13 * S.morph].forEach((alpha, n) => {  // links inside a piece, between pieces, and the sheets'
      if (alpha * wire < .004) return;
      set(dots, 'uAlpha', alpha * wire); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, lists[n][0]); gl.drawElements(gl.LINES, lists[n][1], gl.UNSIGNED_SHORT, 0);
    });
    set(dots, 'uRound', 1); set(dots, 'uAlpha', .9 * S.dim); gl.drawArrays(gl.POINTS, 0, N);

    if (S.scan > .01) {
      for (let n = 0; n < 64; n++) for (let end = 0; end < 2; end++) {
        const a = (n + end) / 64 * 6.2832;
        ring.set([plane, Math.cos(a) * reach[1] * 1.25, Math.sin(a) * reach[2] * 1.25, 1, .54, .24, .55], (n * 2 + end) * 7);
      }
      gl.useProgram(glints); gl.bindBuffer(gl.ARRAY_BUFFER, ringBuf); gl.bufferData(gl.ARRAY_BUFFER, ring, gl.DYNAMIC_DRAW);
      set(glints, 'uAlpha', S.scan); feed(glints, ringBuf, 7, 0, [['aPos', 3], ['aCol', 4]]); set(glints, 'uRound', 0); gl.drawArrays(gl.LINES, 0, 128);
    }
    if (!calm && age > 2.6 && S.scan < .5) {  // the signals stop while the scanner runs
      const asRuns = S.morph > .5 && RUNS.length > 0;
      if (asRuns) showRuns(t);
      else pulses.forEach((pl, n) => {
        if (pl.t >= 1) hop(pl); else pl.t += dt * pl.speed;
        const u = Math.min(1, pl.t), v = Math.max(0, u - .45), c = (S.morph > .5 ? HOT : spark(regOf[pl.a])).map(x => x / 255);
        whereIs(pl.a); const a = [...spot]; whereIs(pl.b);
        sparks.set([...a.map((x, j) => x + (spot[j] - x) * v), ...c, 0, ...a.map((x, j) => x + (spot[j] - x) * u), ...c, .9], n * 14);  // tail, then head
      });
      gl.useProgram(glints); gl.bindBuffer(gl.ARRAY_BUFFER, sparkBuf); gl.bufferData(gl.ARRAY_BUFFER, sparks, gl.DYNAMIC_DRAW);
      set(glints, 'uAlpha', asRuns ? 1 : S.dim); if (asRuns) set(glints, 'uPoint', dpr * Math.max(.7, S.s / 280) * 2.6);
      feed(glints, sparkBuf, 7, 0, [['aPos', 3], ['aCol', 4]]); set(glints, 'uRound', 0); gl.drawArrays(gl.LINES, 0, pulses.length * 2);
      feed(glints, sparkBuf, 14, 7, [['aPos', 3], ['aCol', 4]]); set(glints, 'uRound', 1); gl.drawArrays(gl.POINTS, 0, pulses.length);  // heads only
    }
  }

  // A line from each label to its region group, on the side nearer the viewer (a number beside it on a narrow screen).
  S.tags += ((S.live > .3 && S.stuck ? 1 : 0) - S.tags) * (calm ? 1 : .12);
  if (S.tags > .01 || inked) pen.clearRect(0, 0, lead.clientWidth, lead.clientHeight);
  inked = S.tags > .01;
  if (inked) for (const tag of tags) {
    const r = tag.reg, index = REG.indexOf(r), top = pin.getBoundingClientRect().top;
    let best = null;
    for (const g of groups) if (g.region === index) { place(g.c[0] + g.off[0] * S.q, g.c[1] + g.off[1] * S.q, g.c[2] + g.off[2] * S.q); if (!best || oz > best[2]) best = [ox, oy - top, oz]; }
    if (!best) continue;
    r.at = r.at && !calm ? [r.at[0] + (best[0] - r.at[0]) * .2, r.at[1] + (best[1] - r.at[1]) * .2] : best;
    r.at[0] = Math.max(3, Math.min(lead.clientWidth - 3, r.at[0]));
    r.at[1] = Math.max(3, Math.min(lead.clientHeight - 3, r.at[1]));
    pen.globalAlpha = S.tags; pen.lineWidth = 1; pen.strokeStyle = '#85858b'; pen.fillStyle = '#ff8a3d';
    if (W > 880) { pen.beginPath(); pen.moveTo(r.at[0], r.at[1]); pen.lineTo(tag.x, tag.y + 15); pen.stroke(); }
    else { pen.font = '12px ui-monospace, Menlo, monospace'; pen.fillText(tag.node.firstChild.textContent, r.at[0] + 8, r.at[1] + 4); }
    pen.beginPath(); pen.arc(r.at[0], r.at[1], 3, 0, 6.3); pen.fill();
  }
}
function fit() {
  const dpr = Math.min(2, devicePixelRatio || 1);
  cv.width = innerWidth * dpr; cv.height = innerHeight * dpr;
  lead.width = pin.clientWidth * dpr; lead.height = pin.clientHeight * dpr; pen.setTransform(dpr, 0, 0, dpr, 0, 0);
}
if (!calm) requestAnimationFrame(function loop(ms) { draw(ms); requestAnimationFrame(loop); });
let grab = null;
pin.addEventListener('pointerdown', e => {
  if ((e.target as Element).closest('a')) return;
  grab = [e.clientX, e.clientY, view.toYaw, view.toPitch]; pin.classList.add('drag');
  if (e.pointerType === 'mouse') e.preventDefault();  // no text selection while turning
});
addEventListener('pointermove', e => {
  view.toMx = e.clientX / innerWidth - .5; view.toMy = e.clientY / innerHeight - .5;
  if (!grab) return;
  view.toYaw = grab[2] + (e.clientX - grab[0]) * .008; view.toPitch = Math.max(-.9, Math.min(.9, grab[3] + (e.clientY - grab[1]) * .006));
  if (calm) draw(performance.now());
});
for (const type of ['pointerup', 'pointercancel']) addEventListener(type, () => { grab = null; pin.classList.remove('drag'); });

// --- Scroll: the progress bar and the scene ---
let queued = false;
function onScroll() {
  if (queued) return;
  queued = true;
  requestAnimationFrame(() => {
    queued = false;
    const vh = innerHeight;
    $('bar').style.transform = `scaleX(${clamp(scrollY / (document.documentElement.scrollHeight - vh))})`;
    scene(D.series ? clamp(-xv.getBoundingClientRect().top / Math.max(1, xv.offsetHeight - vh) / .94) : 0);
  });
}
addEventListener('scroll', onScroll, { passive: true });
if (params.get('play') && D.series && !calm && !SCAN) {
  history.replaceState(null, '', '?scan=' + encodeURIComponent(scanId));  // a reload or a shared link does not replay
  let mine = true; const t0 = performance.now();
  for (const type of ['wheel', 'touchstart', 'keydown', 'pointerdown']) addEventListener(type, () => { mine = false; }, { once: true, passive: true });
  requestAnimationFrame(function roll(now) {
    const u = clamp((now - t0 - 2600) / 11000);
    scrollTo({ top: (xv.offsetHeight - innerHeight) * .94 * u, behavior: 'instant' });
    if (mine && u < 1) requestAnimationFrame(roll);
  });
}
addEventListener('resize', () => { fit(); onScroll(); });
fit(); onScroll();

// --- Reveals: headings split into words; each block animates once when it scrolls into view ---
document.querySelectorAll('h2:not(#scanhost)').forEach(h => h.replaceChildren(...h.textContent.split(' ').flatMap((word, i) =>
  [el('span', { className: 'w', style: `--i: ${i}` }, el('span', {}, word)), ' '])));
document.querySelectorAll('.head .label, .ready > .label').forEach((n, i) => { n.classList.add('fade'); (n as HTMLElement).style.setProperty('--d', String(i % 5 + 1)); });
const io = new IntersectionObserver(entries => entries.forEach(e => {
  if (!e.isIntersecting) return;
  io.unobserve(e.target);
  e.target.classList.add('in');
}), { threshold: .12 });
document.querySelectorAll('.reveal').forEach(n => io.observe(n));

// --- The gaze dot trails the cursor ---
if (!calm && matchMedia('(pointer: fine)').matches) {
  const dot = $('dot'), at = { x: 0, y: 0 }, to = { x: 0, y: 0 };
  addEventListener('pointermove', e => { to.x = e.clientX; to.y = e.clientY; dot.classList.add('live'); });
  (function follow() {
    at.x += (to.x - at.x) * .18; at.y += (to.y - at.y) * .18;
    dot.style.transform = `translate(${at.x + 14}px, ${at.y + 14}px)`;
    requestAnimationFrame(follow);
  })();
}

export {};  // a module: the page loads it with type="module" and it awaits at the top level
