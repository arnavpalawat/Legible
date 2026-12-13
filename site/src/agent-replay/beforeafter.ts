// "Website: before / after": the store's real saved page before the fix and with it, side by side, the changed text
// highlighted on the "after" side.
//
//     import { mountBeforeAfter } from './agent-replay/beforeafter.js';
//     await mountBeforeAfter(el, { store: 'designforge-pro' });   // false (and nothing added) for a store with no data
//
// Data: ./data/beforeafter/<store>.json, written by bench/beforeafter_export.py from the fix pass confirm's saved page
// copy. "after" there is bench.static_site.apply_edits(saved copy, accepted edits), checked against the saved fix copy.
// Both pages are made static (no scripts, no third-party loads) and shown in iframes sandboxed without allow-scripts.

export type Edit = { find: string; replace: string; replaced: number; files: Record<string, number> };
export type Arm = { wrong: number; runs: number };
export type BeforeAfter = {
  store: string; task_id: string; source_url: string; fix_sha256: string; edits: Edit[];
  control: { find: string; replace: string; count: number }[];
  evidence: { original: Arm; fix: Arm; control: Arm; p_fix: number; p_control: number; test: string; model: string[] };
  css: string; before: string; after: string;
};
export type Options = { store: string; loop?: string; run?: string; onAccept?: () => void };

const HERE = new URL('./', import.meta.url).href;
export const CSS_SLOT = '<style data-ba-css></style>';

export async function loadBeforeAfter(store: string, base: string = HERE): Promise<BeforeAfter | null> {
  if (!/^[a-z0-9-]+$/.test(store)) return null;
  try {
    const r = await fetch(new URL(`data/beforeafter/${store}.json`, base).href);
    if (!r.ok) return null;
    const d = await r.json();
    return d && d.store === store ? d as BeforeAfter : null;
  } catch { return null; }
}

/** static_site.apply_edits on one file: replace every occurrence; the count must be the one the export recorded. */
export function applyEdits(html: string, edits: Edit[], file = 'index.html'): string {
  for (const e of edits) {
    const parts = html.split(e.find);
    if (parts.length - 1 !== (e.files[file] ?? 0)) throw new Error(`edit ${e.find.slice(0, 40)}: ${parts.length - 1} in ${file}, expected ${e.files[file] ?? 0}`);
    html = parts.join(e.replace);
  }
  return html;
}

/** What an edit changes: the common start of find and replace, and the differing middle on each side. */
export function changeOf(find: string, replace: string) {
  let a = 0;
  while (a < find.length && a < replace.length && find[a] === replace[a]) a++;
  let b = 0;
  while (b < find.length - a && b < replace.length - a && find[find.length - 1 - b] === replace[replace.length - 1 - b]) b++;
  return { pre: find.slice(0, a), removed: find.slice(a, find.length - b), added: replace.slice(a, replace.length - b) };
}

export const pText = (p: number) => p < 0.001 ? 'p < 0.001' : `p = ${p.toPrecision(2)}`;
export const evidenceLine = (e: BeforeAfter['evidence']) =>
  `Wrong plan: ${e.original.wrong}/${e.original.runs} before → ${e.fix.wrong}/${e.fix.runs} after · control text ${e.control.wrong}/${e.control.runs} · ${pText(e.p_fix)}`;

const loopback = (h: string) => ['localhost', '127.0.0.1', '[::1]'].includes(h);
/** Apply is live only on the owner's own machine: the page and the loop server both on loopback, and a run id given. */
export function acceptPlan(o: Pick<Options, 'loop' | 'run' | 'onAccept'>, pageHost: string): { url: string; enabled: boolean; note: string } {
  const off = { url: '', enabled: false, note: "Applies on the store owner's laptop" };
  if (o.onAccept) return { url: '', enabled: true, note: 'Opens Accept changes' };  // the dashboard's own dialog does the gating
  if (!loopback(pageHost)) return off;
  try {
    const u = new URL(o.loop || '');
    if (!/^https?:$/.test(u.protocol) || !loopback(u.hostname) || !o.run || !/^[A-Za-z0-9._-]+$/.test(o.run)) return off;
    return { url: `${u.origin}/runs/${o.run}/accept`, enabled: true, note: `Accept on your local loop server (${u.origin})` };
  } catch { return off; }
}

const CSS = `
.ba { --line: rgb(237 237 237 / .1); --text: #ededed; --text2: #a1a1a6; --accent: #ff8a3d; container: ba / inline-size;
  display: grid; gap: 12px; text-align: left; color: var(--text); font: 14px/21px ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif; }
.ba p { margin: 0; } .ba h3 { margin: 0; font: 500 20px/28px inherit; }
.ba-ev { color: var(--text2); font-variant-numeric: tabular-nums; }
.ba-edits { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; }
.ba-edits button { all: unset; cursor: pointer; display: block; padding: 8px 12px; border: 1px solid var(--line); border-radius: 8px; }
.ba-edits button:hover, .ba-edits button:focus-visible { border-color: var(--accent); }
.ba-edits s { color: var(--text2); text-decoration: none; } .ba-edits b { color: #ffd166; font-weight: 500; }
.ba-panes { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.ba-pane { display: grid; gap: 6px; min-width: 0; } .ba-pane .k { font: 12px/16px ui-monospace, Menlo, monospace; color: var(--text2); }
.ba-view { height: min(640px, 70vh); overflow: hidden; border: 1px solid var(--line); border-radius: 8px; background: #fff; }
.ba-view iframe { border: 0; width: 1024px; transform-origin: 0 0; display: block; }
.ba-row { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
.ba-apply { height: 36px; padding: 0 16px; border-radius: 8px; border: 1px solid var(--line); background: var(--accent); color: #141415; font: 500 14px/20px inherit; cursor: pointer; }
.ba-apply:disabled { background: none; color: var(--text2); cursor: not-allowed; }
.ba-toggle { display: none; gap: 6px; } .ba-toggle button { height: 32px; padding: 0 12px; border-radius: 99px; border: 1px solid var(--line); background: none; color: var(--text2); cursor: pointer; }
.ba-toggle button[aria-pressed="true"] { background: var(--text); color: #141415; }
@container ba (max-width: 760px) { .ba-panes { grid-template-columns: 1fr; } .ba-pane:not(.on) { display: none; } .ba-toggle { display: flex; } }
`;
const FRAME_CSS = `<style>mark.ba-add{background:#ffd166;color:inherit;outline:3px solid #ff8a3d;border-radius:3px;padding:0 2px}
.ba-here{outline:2px dashed #ff8a3d;outline-offset:3px;border-radius:3px}</style>`;

function h(tag: string, props: Record<string, unknown> = {}, ...kids: (Node | string)[]) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) (e as unknown as Record<string, unknown>)[k] = v;
  e.append(...kids);
  return e;
}

/** Mark each edit in a page: the added text on the after side; the sentence that changes on the before side. */
function markEdits(doc: Document, edits: Edit[], side: 'before' | 'after'): (HTMLElement | null)[] {
  return edits.map((e, i) => {
    const c = changeOf(e.find, e.replace), whole = side === 'after' ? e.replace : e.find, part = side === 'after' ? c.added : c.removed;
    const w = doc.createTreeWalker(doc.body, NodeFilter.SHOW_TEXT);
    let first: HTMLElement | null = null;
    const hits: Text[] = [];
    for (let n = w.nextNode(); n; n = w.nextNode()) if ((n.nodeValue || '').includes(whole)) hits.push(n as Text);
    for (const t of hits) {
      const at = t.nodeValue!.indexOf(whole) + c.pre.length;
      let m: HTMLElement;
      if (part) {
        const r = doc.createRange(); r.setStart(t, at); r.setEnd(t, at + part.length);
        m = doc.createElement('mark'); m.className = 'ba-add'; r.surroundContents(m);
      } else { m = t.parentElement!; m.classList.add('ba-here'); }
      m.dataset.edit = String(i);
      first ??= m;
    }
    return first;
  });
}

export async function mountBeforeAfter(el: HTMLElement, opts: Options): Promise<boolean> {
  const D = await loadBeforeAfter(opts.store);
  if (!D) return false;
  if (!document.getElementById('ba-css')) document.head.append(h('style', { id: 'ba-css', textContent: CSS }));
  const page = (html: string) => html.replace(CSS_SLOT, () => `<style>${D.css}</style>${FRAME_CSS}`);
  const host = D.source_url.replace(/^https?:\/\//, '').replace(/\/$/, '');
  const frames: Record<'before' | 'after', { frame: HTMLIFrameElement; view: HTMLElement; pane: HTMLElement; marks: (HTMLElement | null)[] }> = {} as never;
  const panes = h('div', { className: 'ba-panes' });
  for (const side of ['before', 'after'] as const) {
    const frame = h('iframe', { title: `${host}, ${side} the fix`, referrerPolicy: 'no-referrer' }) as HTMLIFrameElement;
    frame.setAttribute('sandbox', 'allow-same-origin');  // no allow-scripts: the page cannot run code; same-origin lets us mark and scroll it
    const view = h('div', { className: 'ba-view' }, frame);
    const pane = h('div', { className: 'ba-pane' + (side === 'after' ? ' on' : '') },
      h('p', { className: 'k' }, side === 'before' ? `Before: saved copy of ${host}` : `After: the same copy with the ${D.edits.length} edits`), view);
    frames[side] = { frame, view, pane, marks: [] };
    panes.append(pane);
  }
  const scrollTo = (i: number) => {
    for (const f of Object.values(frames)) {
      const m = f.marks[i], win = f.frame.contentWindow;
      if (!m || !win) continue;
      const r = m.getBoundingClientRect();
      win.scrollTo({ top: Math.max(0, win.scrollY + r.top - win.innerHeight / 2 + r.height / 2), behavior: 'smooth' });
    }
  };
  const fit = () => {
    for (const f of Object.values(frames)) {
      const s = (f.view.clientWidth || 1024) / 1024;
      f.frame.style.transform = `scale(${s})`;
      f.frame.style.height = `${f.view.clientHeight / s}px`;
    }
  };
  let loaded = 0;
  for (const side of ['before', 'after'] as const) {
    const f = frames[side];
    f.frame.addEventListener('load', () => {
      const doc = f.frame.contentDocument;
      if (doc?.body) f.marks = markEdits(doc, D.edits, side);
      if (++loaded === 2) { fit(); scrollTo(0); }
    }, { once: true });
    f.frame.srcdoc = page(D[side]);
  }
  new ResizeObserver(fit).observe(panes);

  const edits = h('ol', { className: 'ba-edits' }, ...D.edits.map((e, i) => {
    const c = changeOf(e.find, e.replace);
    const b = h('button', { type: 'button', title: `Find: ${e.find}\nReplace: ${e.replace}\n(${e.replaced} places: ${Object.keys(e.files).join(', ')})` },
      h('s', {}, `“${e.find}”`), ' → ', c.removed ? h('s', {}, `−“${c.removed.trim()}” `) : '', h('b', {}, `+“${c.added.trim()}”`));
    b.addEventListener('click', () => scrollTo(i));
    return h('li', {}, b);
  }));
  const toggle = h('div', { className: 'ba-toggle' });
  for (const side of ['before', 'after'] as const) {
    const t = h('button', { type: 'button', ariaPressed: String(side === 'after') }, side === 'before' ? 'Before' : 'After');
    t.addEventListener('click', () => {
      for (const s of ['before', 'after'] as const) frames[s].pane.classList.toggle('on', s === side);
      for (const x of toggle.children) x.setAttribute('aria-pressed', String(x === t));
      fit();
    });
    toggle.append(t);
  }
  const plan = acceptPlan(opts, location.hostname);
  const apply = h('button', { className: 'ba-apply', type: 'button', disabled: !plan.enabled }, 'Apply this change') as HTMLButtonElement;
  const status = h('p', { className: 'ba-ev' }, plan.note);
  apply.addEventListener('click', async () => {
    if (opts.onAccept) return opts.onAccept();
    if (!plan.url || !confirm(`Apply these ${D.edits.length} edits to ${host}?`)) return;
    apply.disabled = true;
    try { const r = await fetch(plan.url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ store: D.store, task_id: D.task_id, fix_sha256: D.fix_sha256 }) }); status.textContent = r.ok ? 'Accepted.' : `Accept failed: HTTP ${r.status}`; }
    catch (err) { status.textContent = `Accept failed: ${(err as Error).message}`; }
    apply.disabled = false;
  });
  el.append(h('div', { className: 'ba' },
    h('h3', {}, 'Website: before / after'),
    h('p', { className: 'ba-ev', title: `${D.evidence.test}; ${D.evidence.model.join(', ')}` }, evidenceLine(D.evidence)),
    edits, toggle, panes, h('div', { className: 'ba-row' }, apply, status)));
  return true;
}
