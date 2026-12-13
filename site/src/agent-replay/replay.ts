// "Watch an AI agent shop this store": an animated replay of real recorded agent runs, in a dialog over any page.
//
//     import { mountAgentReplay } from './agent-replay/replay.js';
//     mountAgentReplay(document.getElementById('somewhere'), { store: 'designforge-pro', name: 'DesignForge Pro' });
//
// Self-contained: its CSS, data (./data/<store>.json and images) and the MCP checkout card (./card-*.html) sit next to
// this file; build.ts in this folder puts them in a site folder. A store with no data file gets no button.
//
// Everything shown comes from data/<store>.json, which bench/replay_export.py builds from recorded runs:
// - Web page: the AI shopper's own browser steps on the store page, before and after the fix. Each caption is the tool
//   it called and the Playwright code it ran; the highlight is that element's box on an image of the same page copy the
//   run used (rendered on Modal). The run's own final answer decides the ending.
// - Store MCP: first how an agent finds the store's MCP from its website (the footer link, /agents.md and
//   /.well-known/ai-catalog.json that whopsite/agent_ready.py adds, with the real agents.md text; labelled as what
//   agent_ready adds when the live site doesn't have it), then the recorded MCP run, one card per tool call, ending in
//   the MCP server's own checkout card (mcp/src/checkout-card-html.ts) fed the recorded tool result.
// The playback is paced for reading. The recorded time, steps and tokens are shown as numbers beside it.

type Box = [number, number, number, number];
type Frame = { src: string; w: number; h: number };
type RunMeta = { model: string; date: string; repeat: number; seconds: number; input_tokens: number; output_tokens: number;
                 steps: number; plan_line: string; checkout: string; ok: boolean };
type WebStep = { tool: string; action: string; say?: string; revealed?: string[]; url?: string; frame: number; box?: Box; whole?: boolean };
type WebRun = { variant: string; run: RunMeta; steps: WebStep[]; tally: { runs: number; wrong: number }; final: string; frames: Frame[]; end_frame: number };
type McpStep = { tool: string; args: Record<string, unknown>; say: string; summary: string[]; result?: string };
type Card = { kind: string; tool: string; arguments: Record<string, unknown>; result: string; meta: Record<string, string> };
type Discover = { site_url: string; endpoint: string; label: string; agents_md: { url: string; served_from: string; text: string };
                  ai_catalog: { url: string; text: string }; live: { checked: string; footer_link: boolean; agents_md: boolean; ai_catalog: boolean };
                  frames?: Frame[]; box?: Box | null };
type McpRun = { run: RunMeta; steps: McpStep[]; final: string; card: Card | null; tally: { runs: number; wrong: number }; endpoint: string; discover?: Discover };
type BiltStep = { server: string; tool: string; args: Record<string, unknown>; say: string; summary: string[]; masked?: boolean };
/** A recorded Bilt-channel run (bench/replay_bilt_export.py): store MCP + Bilt Member MCP, member values hidden. */
export type BiltRun = { label: string; task_id: string; store: string; store_name: string; prompt: string; plan: { plan_id: string; title: string; price: string };
                        run: RunMeta; tally: { runs: number; wrong: number }; steps: BiltStep[]; final: string; card: Card | null; pay: { store: string; plan_id: string } };
export type Replay = { store: string; task_id: string; prompt: string; right: { plan_id: string; price: string; title: string; why: string };
                       web: { before: WebRun; after: WebRun }; mcp: McpRun; pay: { store: string; plan_id: string } };
export type Options = { store: string; name?: string; open?: boolean; payBase?: string; label?: string; tab?: string };  // tab: 'before' | 'after' | 'mcp', the tab the player opens on (default 'before')

const HERE = new URL('./', import.meta.url).href;
export const tokens = (n: number) => Math.round(n).toLocaleString('en-US');
export const secs = (s: number) => `${s.toFixed(1)} s`;
export const runLabel = (r: RunMeta) => `Replay of a real run: ${r.model}, ${r.date}`;
export const payHref = (p: { store: string; plan_id: string }, base = 'https://legibleperi.netlify.app') =>
  `${base.replace(/\/+$/, '')}/pay/${encodeURIComponent(p.store)}/${encodeURIComponent(p.plan_id)}`;
export const DEMO_POINTS = 'demo points value, Bilt staging, nothing deducted';
export const DEMO_CASH = 'demo, Bilt staging, nothing deducted';
/** The recorded card's link is the benchmark's dead mock link: the person's own Pay button goes to the live pay page instead. */
export const isRecordedMock = (u: string) => /\/bilt-checkout\/recorded-mock-link$/.test(u);
export const plain = (md: string) => md.replace(/\*\*(.+?)\*\*/g, '$1').replace(/^#+\s*/gm, '').replace(/^(CHECKOUT|PLAN):.*$/gm, '').trim();
export const shownUrl = (u = '') => /^http:\/\/127\.0\.0\.1/.test(u) ? 'saved copy of the store page' : u.replace(/^https?:\/\//, '');
/** A step in a few words: no parenthetical, no URL. The full text stays in its hover title. */
export const brief = (action: string) => action.replace(/\s*\([^)]*\)/g, '').replace(/, which opened .*$/, '').trim();
/** How long a beat stays on screen at 1x, in ms: long enough to read its caption and the agent's words. */
export const beatMs = (text: string, kind = '') => (kind === 'browser_snapshot' || kind === 'doc' ? 2800 : 2000) + Math.min(3200, text.length * 22);
/** Where the page image scrolls to (in image pixels) so a box sits in the middle of a view `view` tall. */
export const scrollFor = (box: Box | null | undefined, pageH: number, view: number) =>
  !box ? 0 : Math.max(0, Math.min(pageH - view, box[1] + box[3] / 2 - view / 2));
/** agents.md up to its install section: what an agent needs to connect. */
export const agentsHead = (md: string) => md.split(/\n## /)[0].trim();
/** One sentence on whether the store's live site has what agent_ready adds. */
export const liveShort = (d: Discover) => d.live.footer_link && d.live.agents_md && d.live.ai_catalog ? 'Live on the store\'s site' : 'Illustration: not on the live site yet';
export function liveNote(d: Discover): string {
  const on = [d.live.footer_link && 'the footer link', d.live.agents_md && '/agents.md', d.live.ai_catalog && '/.well-known/ai-catalog.json'].filter(Boolean);
  if (on.length === 3) return `Live on the store's site (checked ${d.live.checked}).`;
  return `What agent_ready adds: the store's live site does not have ${on.length ? 'all of this' : 'the footer link, /agents.md or /.well-known/ai-catalog.json'} yet ` +
    `(checked ${d.live.checked}). The agents.md text is the real one Legible's MCP serves for this store. The recorded run that follows was given the MCP address directly.`;
}
export const discoverBeats = (d: Discover | undefined, runEndpoint: string) => !d ? [] : [
  { tool: 'website', action: `Lands on ${shownUrl(d.site_url).replace(/\/$/, '')}` },
  { tool: 'website', action: `Finds the footer link “${d.label}”` },
  { tool: 'agents.md', action: `Reads the store's MCP address in /agents.md` },
  { tool: 'connect', action: `Connects to ${shownUrl(runEndpoint)}` },
];

const CSS = `
.rp-root { --bg: #141415; --card: #19191b; --raised: #232325; --line: rgb(237 237 237 / .08); --text: #ededed; --text2: #a1a1a6; --muted: #85858b;
  --accent: #ff8a3d; --ok: #4cc38a; --bad: #e5484d; --sans: ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif;
  --mono: ui-monospace, "SF Mono", Menlo, Consolas, monospace; --ease: cubic-bezier(.22, 1, .36, 1); }
.rp-open { margin-top: 8px; display: inline-flex; align-items: center; gap: 10px; height: 44px; padding: 0 20px; border: 1px solid var(--line); border-radius: 10px;
  background: var(--raised); color: var(--text); font: 500 15px/20px var(--sans); cursor: pointer; }
.rp-open:hover { border-color: rgb(237 237 237 / .28); } .rp-open i { width: 0; height: 0; border-left: 9px solid var(--accent); border-top: 6px solid transparent; border-bottom: 6px solid transparent; }
.rp-dlg { position: fixed; inset: 0; z-index: 50; display: grid; place-items: center; padding: 16px; background: rgb(8 8 9 / .74); backdrop-filter: blur(6px); }
.rp { width: min(1200px, 100%); max-height: calc(100vh - 32px); overflow: auto; background: var(--card); border: 1px solid var(--line); border-radius: 16px;
  padding: 20px 24px 24px; display: grid; gap: 14px; text-align: left; font: 14px/21px var(--sans); color: var(--text); }
.rp { animation: rp-in 400ms var(--ease); }
.rp [hidden] { display: none !important; } .rp p { margin: 0; } .rp h3 { margin: 0; font: 500 20px/28px var(--sans); letter-spacing: -.01em; } .rp .k { font: 12px/16px var(--mono); color: var(--muted); }
.rp-task { color: var(--text2); } .rp-sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
.rp-prog { height: 2px; border-radius: 1px; background: var(--line); overflow: hidden; } .rp-prog i { display: block; height: 100%; background: var(--accent); transition: width 600ms var(--ease); }
/* The one number to read: how many recorded runs got it wrong. */
.rp-tally { display: flex; align-items: baseline; gap: 12px; padding: 4px 0 8px; } .rp-tally b { font: 500 44px/48px var(--mono); font-variant-numeric: tabular-nums; }
.rp-tally span { color: var(--text2); } .rp-tally.bad b { color: var(--bad); } .rp-tally.ok b { color: var(--ok); } .rp-tally.pop b { animation: rp-pop 700ms var(--ease); }
@keyframes rp-pop { 0% { transform: scale(.6); opacity: 0; } 60% { transform: scale(1.12); opacity: 1; } 100% { transform: scale(1); } }
@keyframes rp-pulse { 0%, 100% { outline-color: rgb(255 138 61 / .55); outline-offset: 0; } 50% { outline-color: rgb(255 138 61 / 0); outline-offset: 10px; } }
.rp-go { justify-self: start; height: 38px; padding: 0 16px; border-radius: 99px; border: 0; background: var(--accent); color: #141415; font: 500 14px/20px var(--sans); cursor: pointer; animation: rp-pop 600ms var(--ease); }
.rp-top { display: flex; gap: 16px; align-items: start; justify-content: space-between; }
.rp-x { flex: none; width: 36px; height: 36px; border: 1px solid var(--line); border-radius: 8px; background: none; color: var(--text2); font-size: 20px; cursor: pointer; }
.rp-tabs { display: flex; flex-wrap: wrap; gap: 8px; } .rp-tabs button { height: 34px; padding: 0 14px; border-radius: 99px; border: 1px solid var(--line); background: none; color: var(--text2); font: 13px/18px var(--sans); cursor: pointer; }
.rp-tabs button[aria-pressed="true"] { background: var(--text); color: var(--bg); border-color: var(--text); }
.rp-tabs .gap { width: 1px; background: var(--line); margin: 0 4px; }
.rp-main { display: grid; grid-template-columns: minmax(0, 1.55fr) minmax(0, 1fr); gap: 20px; }
.rp-stage { border: 1px solid var(--line); border-radius: 12px; overflow: hidden; background: #0e0e0f; }
.rp-bar { display: flex; align-items: center; gap: 8px; padding: 8px 12px; border-bottom: 1px solid var(--line); font: 12px/16px var(--mono); color: var(--text2); }
.rp-bar b { flex: 1; min-width: 0; padding: 4px 10px; border-radius: 6px; background: var(--raised); font-weight: 400; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.rp-view { position: relative; height: min(60vh, 560px); overflow: hidden; background: #fff; }
.rp-page { position: absolute; inset: 0 0 auto 0; transition: transform 800ms var(--ease); } .rp-page img { display: block; width: 100%; }
.rp-hl { position: absolute; border: 2px solid var(--accent); border-radius: 8px; box-shadow: 0 0 0 9999px rgb(20 20 21 / .28); opacity: 0;
  transition: opacity 300ms var(--ease), left 800ms var(--ease), top 800ms var(--ease), width 800ms var(--ease), height 800ms var(--ease); pointer-events: none; }
.rp-hl.on { opacity: 1; outline: 2px solid transparent; animation: rp-pulse 1.6s ease-in-out infinite; } .rp-hl.whole { box-shadow: none; border-style: dashed; } .rp-hl.bad { border-color: var(--bad); } .rp-hl.good { border-color: var(--ok); }
.rp-cur { position: absolute; width: 22px; height: 22px; margin: -3px 0 0 -3px; transition: left 800ms var(--ease), top 800ms var(--ease); pointer-events: none; filter: drop-shadow(0 1px 2px rgb(0 0 0 / .5)); }
.rp-cur.click::after { content: ""; position: absolute; left: -11px; top: -11px; width: 28px; height: 28px; border-radius: 50%; border: 2px solid var(--accent); animation: rp-ring 700ms var(--ease) forwards; }
@keyframes rp-ring { from { transform: scale(.3); opacity: 1; } to { transform: scale(1.6); opacity: 0; } }
.rp-read { position: absolute; left: 0; right: 0; height: 3px; background: var(--accent); opacity: .7; top: 0; pointer-events: none; }
.rp-end { position: absolute; left: 12px; right: 12px; bottom: 12px; padding: 12px 16px; border-radius: 10px; background: var(--card); border: 1px solid var(--line); color: var(--text); display: grid; gap: 4px; }
.rp-end { animation: rp-pop 600ms var(--ease); transform-origin: 50% 100%; } .rp-end b { font-weight: 600; } .rp-end.bad { border-color: var(--bad); } .rp-end.bad b { color: var(--bad); } .rp-end.ok { border-color: var(--ok); } .rp-end.ok b { color: var(--ok); }
.rp-side { display: grid; align-content: start; gap: 12px; min-width: 0; }
.rp-stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; } .rp-stats div { padding: 8px 10px; border: 1px solid var(--line); border-radius: 10px; }
.rp-stats b { display: block; font: 500 17px/24px var(--mono); }
.rp-steps { margin: 0; padding: 0; list-style: none; display: grid; gap: 8px; max-height: min(42vh, 400px); overflow: auto; }
.rp-steps li { padding: 10px 12px; border: 1px solid var(--line); border-radius: 10px; color: var(--text2); }
.rp-steps li { display: flex; flex-wrap: wrap; gap: 0 10px; align-items: baseline; opacity: .55; transition: opacity 300ms var(--ease); } .rp-steps li > div { flex-basis: 100%; }
.rp-steps li.now { border-color: var(--accent); color: var(--text); opacity: 1; animation: rp-in 400ms var(--ease); }
.rp-steps li.how { border-style: dashed; }
.rp-say { margin-top: 6px; color: var(--text); font-style: italic; } .rp-say::before { content: "Agent: "; font-style: normal; color: var(--muted); }
.rp-rev { margin-top: 6px; font-size: 13px; } .rp-rev span { display: inline-block; margin: 2px 4px 0 0; padding: 1px 8px; border-radius: 99px; background: var(--raised); }
.rp-ctl { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; } .rp-ctl button, .rp-ctl select { height: 36px; padding: 0 14px; border-radius: 8px; border: 1px solid var(--line);
  background: var(--raised); color: var(--text); font: 13px/18px var(--sans); cursor: pointer; } .rp-ctl .play { background: var(--accent); color: #141415; border-color: var(--accent); min-width: 84px; font-weight: 500; }
.rp-ctl .grow { flex: 1; }
.rp-mcp, .rp-doc { height: min(60vh, 560px); overflow: auto; padding: 14px; display: grid; align-content: start; gap: 10px; background: var(--bg); }
.rp-doc pre { margin: 0; padding: 12px 14px; border-radius: 10px; background: var(--card); border: 1px solid var(--line); font: 12px/19px var(--mono); color: var(--text2); white-space: pre-wrap; overflow-wrap: anywhere; }
.rp-doc mark { background: rgb(255 138 61 / .18); color: var(--text); border-radius: 3px; outline: 1px solid rgb(255 138 61 / .5); }
.rp-doc mark.use { background: rgb(255 138 61 / .4); outline-color: var(--accent); }
.rp-call { border: 1px solid var(--line); border-radius: 10px; background: var(--card); animation: rp-in 400ms var(--ease); }
.rp-call header { padding: 8px 12px; border-bottom: 1px solid var(--line); font: 13px/18px var(--mono); overflow-wrap: anywhere; } .rp-call header b { color: var(--accent); font-weight: 500; }
.rp-call ul { margin: 0; padding: 8px 12px 10px 28px; font: 12px/18px var(--mono); color: var(--text2); overflow-wrap: anywhere; }
.rp-msg { padding: 10px 12px; border-radius: 10px; background: var(--raised); white-space: pre-wrap; animation: rp-in 400ms var(--ease); }
.rp-card { width: 100%; border: 0; height: 220px; background: transparent; animation: rp-in 400ms var(--ease); }
@keyframes rp-in { from { opacity: 0; transform: translateY(8px); } }
.rp-pay { padding: 14px 16px; border: 1px solid var(--line); border-radius: 12px; background: var(--card); display: grid; gap: 8px; animation: rp-in 400ms var(--ease); }
.rp-pay h4 { margin: 0; font: 500 16px/22px var(--sans); } .rp-pay .row { display: flex; flex-wrap: wrap; gap: 8px; }
.rp-pay a { display: inline-flex; align-items: center; height: 38px; padding: 0 16px; border-radius: 99px; border: 1px solid var(--line); color: var(--text); text-decoration: none; font-weight: 500; }
.rp-pay a:first-child { background: var(--text); color: var(--bg); border-color: var(--text); } .rp-pay a { transition: transform 160ms var(--ease); } .rp-pay a:hover { transform: translateY(-1px); }
.rp-cmp { width: 100%; border-collapse: collapse; font-size: 13px; } .rp-cmp th, .rp-cmp td { padding: 6px 8px; border-bottom: 1px solid var(--line); text-align: right; white-space: nowrap; }
.rp-cmp th:first-child, .rp-cmp td:first-child { text-align: left; white-space: normal; } .rp-cmp td { font-family: var(--mono); } .rp-cmp th { font-weight: 500; color: var(--text2); }
.rp-cmp tr.now td { color: var(--text); } .rp-cmp tr td { color: var(--text2); }
.rp-sw { display: inline-flex; gap: 4px; margin-left: 4px; } .rp-badge { display: inline-block; margin-right: 6px; padding: 0 6px; border-radius: 4px; background: var(--raised); color: var(--text2); font: 11px/18px var(--mono); }
.rp-badge.rec { color: var(--ok); } .rp-call.bilt header b { color: #8ab4ff; }
.rp .note { font-size: 12px; line-height: 18px; color: var(--muted); }
@media (max-width: 880px) { .rp { padding: 16px; } .rp-main { grid-template-columns: 1fr; } .rp-view, .rp-mcp, .rp-doc { height: 46vh; } .rp-steps { max-height: none; } }
@media (prefers-reduced-motion: reduce) { .rp, .rp-page, .rp-hl, .rp-cur, .rp-call, .rp-msg, .rp-card, .rp-pay, .rp-end, .rp-go, .rp-prog i, .rp-steps li, .rp-tally b { transition: none !important; animation: none !important; } }
`;

const h = (tag: string, props: Record<string, unknown> = {}, ...kids: (Node | string | null | false | undefined)[]): HTMLElement => {
  const n = Object.assign(document.createElement(tag), props);
  n.append(...kids.filter((k): k is Node | string => !!k));
  return n;
};
const CURSOR = '<svg viewBox="0 0 22 22" width="22" height="22"><path d="M3 2l15 9-6.5 1.6L8.4 19z" fill="#ff8a3d" stroke="#141415" stroke-width="1.4" stroke-linejoin="round"/></svg>';

/** Load a store's replay. null when the store has none. */
export async function loadReplay(store: string, base = HERE): Promise<Replay | null> {
  const idx = await fetch(new URL('data/index.json', base)).then(r => r.ok ? r.json() : null).catch(() => null);
  if (!idx?.stores?.includes(store)) return null;
  const R = await fetch(new URL(`data/${encodeURIComponent(store)}.json`, base)).then(r => r.ok ? r.json() : null).catch(() => null);
  return R?.web?.before?.steps?.length ? R as Replay : null;
}

/** Add the "Watch an AI agent shop this store" button to `el` if this store has a recorded replay. Resolves to an
 *  opener (call it to open the replay), or null when the store has no replay and nothing was added. */
export async function mountAgentReplay(el: HTMLElement, opts: Options): Promise<(() => void) | null> {
  const R = await loadReplay(opts.store);
  if (!R) return null;
  if (!document.getElementById('rp-css')) document.head.append(h('style', { id: 'rp-css', textContent: CSS }));
  const btn = h('button', { className: 'rp-open rp-root', type: 'button' }, h('i'), opts.label || 'Watch an AI agent shop this store');
  const show = () => open(R, opts, btn);
  btn.addEventListener('click', show);
  el.append(btn);
  if (opts.open) show();
  return show;
}

function open(R: Replay, opts: Options, opener: HTMLElement) {
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches, disc = R.mcp.discover;
  const D = discoverBeats(disc, R.mcp.endpoint), pay$ = opts.payBase;
  let mode: 'before' | 'after' | 'mcp' | 'ba' = (['before', 'after', 'mcp'] as const).find(k => k === opts.tab) ?? 'before', at = 0, playing = false, speed = 1, timer: ReturnType<typeof setTimeout> | undefined;
  const title = h('h3', {}, `Watch an AI agent shop ${opts.name || R.mcp.card?.meta?.store || 'this store'}`);
  const close = h('button', { className: 'rp-x', type: 'button', ariaLabel: 'Close' }, '×');
  const tab = (key: typeof mode, text: string) => { const b = h('button', { type: 'button' }, text); b.addEventListener('click', () => switchTo(key)); return [key, b] as const; };
  const tabs = [tab('before', 'Before the fix'), tab('after', 'After the fix'), tab('mcp', "Through the store's MCP"), tab('ba', 'Website: before / after')];
  // Pay with Whop (the recorded MCP run above) or Pay with Bilt (a recorded Bilt-channel run, loaded when picked).
  let payBy: 'whop' | 'bilt' = 'whop', B: BiltRun | null = null;
  const bilt = () => mode === 'mcp' && payBy === 'bilt' && !!B;
  const sw = (k: typeof payBy, text: string) => { const b = h('button', { type: 'button' }, text); b.addEventListener('click', () => switchPay(k)); return [k, b] as const; };
  const sws = [sw('whop', 'Pay with Whop'), sw('bilt', 'Pay with Bilt')];
  const swBox = h('span', { className: 'rp-sw', role: 'group', ariaLabel: 'Pay with' }, sws[0][1], sws[1][1]);
  // The 4th tab: the website before/after module (./beforeafter.js), if it is there. Hidden when it is not.
  const baBox = h('div', { hidden: true });
  let baMounted = false, baMod: { mountBeforeAfter: (el: HTMLElement, o: { store: string; onAccept?: () => void }) => unknown } | null = null;
  // Inside the loop dashboard's iframe, Apply asks the dashboard to open its Accept changes dialog (the dashboard
  // checks the sender's origin; the message carries no data).
  const inDashboard = window.parent !== window;
  tabs[3][1].hidden = true;
  import(new URL('beforeafter.js', HERE).href).then(m => { if (typeof m?.mountBeforeAfter === 'function') { baMod = m; tabs[3][1].hidden = false; } }).catch(() => {});
  const stage = h('div', { className: 'rp-stage' }), side = h('div', { className: 'rp-side' });
  const play = h('button', { className: 'play', type: 'button' }, 'Play') as HTMLButtonElement;
  const back = h('button', { type: 'button', ariaLabel: 'Previous step' }, '‹'), next = h('button', { type: 'button', ariaLabel: 'Next step' }, '›');
  const pace = h('select', { ariaLabel: 'Playback speed' }, ...[.5, 1, 2].map(v => h('option', { value: String(v), selected: v === 1 }, `${v}×`))) as HTMLSelectElement;
  const live = h('p', { className: 'rp-sr', ariaLive: 'polite' }), prog = h('i');
  const main = h('div', { className: 'rp-main' }, stage, side), ctl = h('div', { className: 'rp-ctl' }, back, play, next, h('span', { className: 'grow' }), pace);  // each step is read out; the bar shows how far the replay is
  const panel = h('div', { className: 'rp', role: 'dialog', ariaModal: 'true', ariaLabel: title.textContent },
    h('div', { className: 'rp-top' }, title, close),
    h('p', { className: 'rp-task' }, `“${R.prompt}”`),
    h('div', { className: 'rp-tabs' }, tabs[0][1], tabs[1][1], h('span', { className: 'gap' }), tabs[2][1], swBox, tabs[3][1]),
    h('div', { className: 'rp-prog' }, prog),
    main, baBox, ctl,
    live);
  if (parent !== window) close.hidden = true;  // framed by another page (the loop dashboard), which has its own way out
  const dlg = h('div', { className: 'rp-dlg rp-root' }, panel);
  document.body.append(dlg);
  const prevOverflow = document.documentElement.style.overflow;
  document.documentElement.style.overflow = 'hidden';

  // --- The page view: browser bar, page image, highlight and cursor ---
  const url = h('b'), img = h('img', { alt: '' }) as HTMLImageElement, page = h('div', { className: 'rp-page' }, img);
  const hl = h('div', { className: 'rp-hl' }), cur = h('div', { className: 'rp-cur', innerHTML: CURSOR }), read = h('div', { className: 'rp-read', hidden: true });
  const end = h('div', { className: 'rp-end', hidden: true }), view = h('div', { className: 'rp-view' }, page, read, end);
  page.append(hl, cur);
  const bar = h('div', { className: 'rp-bar' }, h('span', {}, '●  ●  ●'), url);
  const docBox = h('div', { className: 'rp-doc' }), mcpBox = h('div', { className: 'rp-mcp' });
  const show = (...kids: HTMLElement[]) => { if (stage.children.length !== kids.length || kids.some((k, i) => stage.children[i] !== k)) stage.replaceChildren(...kids); };

  const beats = () => mode === 'ba' ? 1 : bilt() ? B!.steps.length + 2 : mode === 'mcp' ? D.length + R.mcp.steps.length + 2 : R.web[mode].steps.length + 1;
  const run = () => bilt() ? B!.run : mode === 'mcp' || mode === 'ba' ? R.mcp.run : R.web[mode].run;

  function stats(step: string) {
    const r = run();
    return h('div', { className: 'rp-stats' },
      h('div', {}, h('span', { className: 'k' }, mode === 'mcp' ? 'Tool call' : 'Step'), h('b', {}, step)),
      h('div', {}, h('span', { className: 'k' }, 'Time'), h('b', {}, secs(r.seconds))),
      h('div', { title: `Tokens in / out: ${tokens(r.input_tokens)} / ${tokens(r.output_tokens)}` }, h('span', { className: 'k' }, 'Tokens'), h('b', {}, tokens(r.input_tokens + r.output_tokens))));
  }
  // The headline number for this tab, large; the full sentence is its hover title. It pops when the replay ends.
  function tally(done: boolean): HTMLElement {
    if (bilt()) return h('div', { className: `rp-tally ok${done ? ' pop' : ''}`, title: `${B!.tally.runs - B!.tally.wrong} of ${B!.tally.runs} recorded runs of this Bilt task ended at the Bilt checkout for ${B!.plan.title}. This replay is one of them.` },
      h('b', {}, String(B!.tally.runs - B!.tally.wrong)), h('span', {}, `of ${B!.tally.runs} recorded runs reached the Bilt checkout`));
    const t = mode === 'mcp' ? R.mcp.tally : R.web[mode].tally, right = mode === 'mcp';
    return h('div', { className: `rp-tally ${right || !t.wrong ? 'ok' : 'bad'}${done ? ' pop' : ''}`, title: tallyNote() },
      h('b', {}, String(right ? t.runs - t.wrong : t.wrong)), h('span', {}, right ? `of ${t.runs} runs chose ${R.right.title}` : `of ${t.runs} runs picked the wrong plan`));
  }
  function tallyNote(): string {
    if (mode === 'mcp') return `${R.mcp.tally.runs - R.mcp.tally.wrong} of ${R.mcp.tally.runs} recorded MCP runs of this task chose ${R.right.title}. This replay is the first of them.`;
    const t = R.web[mode].tally;
    return mode === 'before'
      ? `${t.wrong} of ${t.runs} runs on this page picked the wrong plan. This replay is the first of those ${t.wrong}, in run order; the other ${t.runs - t.wrong} picked ${R.right.title}.`
      : `${t.wrong} of ${t.runs} runs on the fixed page picked the wrong plan. This replay is the first run, in run order.`;
  }
  // After a replay that ended on the right plan: the store's checkout for that plan, for the person watching. It is the
  // live product, not part of the recording; the Whop link is the one the replayed run itself returned.
  function pay(): HTMLElement {
    let whop = mode === 'mcp' ? '' : R.web[mode].run.checkout;
    if (mode === 'mcp') try { whop = JSON.parse(R.mcp.card?.result || '{}').checkout_url || ''; } catch { whop = ''; }
    return h('div', { className: 'rp-pay' }, h('p', { className: 'k' }, 'Live checkout, not recorded'), h('h4', {}, `${R.right.title}, ${R.right.price}`),
      h('p', { className: 'note' }, 'You pay. Agents never pay.'),
      h('div', { className: 'row' },
        h('a', { href: /^https:\/\/whop\.com\//.test(whop) ? whop : payHref(R.pay, pay$), target: '_blank', rel: 'noopener' }, 'Pay with Whop'),
        h('a', { href: payHref(R.pay, pay$), target: '_blank', rel: 'noopener' }, 'Pay with Bilt (staging)')));
  }
  // Put the page image at `frame`, scrolled to `box`, with the highlight and the cursor on it.
  function showPage(frame: Frame, box: Box | null | undefined, o: { whole?: boolean; click?: boolean; scrollTo?: Box | null; text?: string; kind?: string } = {}) {
    show(bar, view);
    hl.classList.remove('bad', 'good');
    const k = view.clientWidth / frame.w, vh = view.clientHeight / k;
    const src = new URL('data/' + frame.src, HERE).href;
    if (img.src !== src) img.src = src;
    const y = scrollFor(o.scrollTo === undefined ? box : o.scrollTo, frame.h, vh);
    page.style.transform = `translateY(${-y * k}px)`;
    hl.classList.toggle('on', !!box || !!o.whole); hl.classList.toggle('whole', !box && !!o.whole);
    const b: Box = box ? [box[0] - 5, box[1] - 5, box[2] + 10, box[3] + 10] : (o.whole ? [6, y + 6, frame.w - 12, vh - 12] : [0, 0, 0, 0]);
    Object.assign(hl.style, { left: b[0] * k + 'px', top: b[1] * k + 'px', width: b[2] * k + 'px', height: b[3] * k + 'px' });
    const c = box ? [box[0] + box[2] / 2, box[1] + box[3] / 2] : [frame.w * .5, y + vh * .2];
    Object.assign(cur.style, { left: c[0] * k + 'px', top: c[1] * k + 'px' });
    cur.classList.remove('click');
    if (box && o.click && !calm) setTimeout(() => cur.classList.add('click'), 820);
    read.hidden = !o.whole || calm;
    if (!read.hidden) read.animate([{ top: '0%' }, { top: '100%' }], { duration: beatMs(o.text || '', o.kind) / speed * .9, easing: 'linear' });
  }

  function renderWeb() {
    const w = R.web[mode as 'before' | 'after'], last = at >= w.steps.length, s = w.steps[Math.min(at, w.steps.length - 1)];
    const frame = w.frames[last ? w.end_frame : s.frame] || w.frames[0];
    url.textContent = last ? shownUrl(w.run.checkout) || shownUrl(s.url) : shownUrl(s.url) + (s.url?.startsWith('http://127.0.0.1') ? (mode === 'before' ? ', before the fix' : ', with the fix') : '');
    const chosen = [...w.steps].reverse().find(x => x.box)?.box;  // the agent's last click: its choice
    showPage(frame, last ? chosen : s.box, { whole: !last && s.whole, click: !last && s.tool === 'browser_click', text: s.action, kind: s.tool });
    hl.classList.toggle('bad', last && !w.run.ok); hl.classList.toggle('good', last && w.run.ok);
    end.hidden = !last;
    end.className = 'rp-end ' + (w.run.ok ? 'ok' : 'bad');
    if (last && end.dataset.for !== mode) end.replaceChildren(h('p', {}, h('b', {}, w.run.ok ? 'Right plan. ' : 'Wrong plan. '), w.run.plan_line),
      w.run.ok ? '' : h('p', { className: 'note' }, `Right one: ${R.right.title} (${R.right.price})`));
    end.dataset.for = last ? mode : '';  // built once per ending, so a resize does not replay its entrance
    const items = w.steps.slice(0, Math.min(at + 1, w.steps.length)).map((st, i) => h('li', { className: i === at ? 'now' : '' },
      h('span', { className: 'k' }, String(i + 1).padStart(2, '0')), h('span', { title: `${st.tool}: ${st.action}` }, brief(st.action)),
      st.revealed?.length ? h('div', { className: 'rp-rev' }, ...st.revealed.map(t => h('span', {}, t))) : null,
      st.say ? h('div', { className: 'rp-say' }, st.say) : null));
    const list = h('ol', { className: 'rp-steps' }, ...items);
    const fixed = h('button', { className: 'rp-go', type: 'button' }, 'Now watch it after the fix →');
    fixed.addEventListener('click', () => switchTo('after'));
    side.replaceChildren(tally(last), stats(`${Math.min(at + 1, w.steps.length)} of ${w.steps.length}`), list, last ? (w.run.ok ? pay() : fixed) : '');
    list.lastElementChild?.scrollIntoView({ block: 'nearest' });
    live.textContent = last ? `Ended: ${w.run.ok ? 'right' : 'wrong'} plan, ${w.run.plan_line}` : `Step ${at + 1}: ${s.action}`;
  }

  function cardFrame(card: Card): HTMLElement {
    const f = h('iframe', { className: 'rp-card', title: "The store MCP's checkout card" }) as HTMLIFrameElement;
    f.setAttribute('sandbox', 'allow-scripts allow-popups allow-popups-to-escape-sandbox');  // an opaque origin, as in an MCP host
    // srcdoc, not src: some embedded browsers don't run scripts in a sandboxed frame loaded by URL.
    fetch(new URL(`card-${card.kind === 'bilt' ? 'bilt' : 'whop'}.html`, HERE)).then(r => r.ok ? r.text() : '').then(t => { if (t) f.srcdoc = t; }).catch(() => {});
    const send = (m: unknown) => f.contentWindow?.postMessage(m, '*');
    const onMsg = (e: MessageEvent) => {  // a minimal MCP Apps host: hand the card the recorded tool call and result
      if (e.source !== f.contentWindow) return;
      const m = e.data;
      if (!m || m.jsonrpc !== '2.0') return;
      if (m.method === 'ui/initialize' && m.id != null) {
        send({ jsonrpc: '2.0', id: m.id, result: { protocolVersion: m.params?.protocolVersion, hostInfo: { name: 'legible-replay', version: '1' },
               hostCapabilities: { openLinks: {}, sandbox: { csp: { frameDomains: [] } } }, hostContext: { theme: 'dark' } } });
      } else if (m.method === 'ui/notifications/initialized') {
        send({ jsonrpc: '2.0', method: 'ui/notifications/tool-input', params: { arguments: card.arguments } });
        send({ jsonrpc: '2.0', method: 'ui/notifications/tool-result', params: { content: [{ type: 'text', text: card.result }], _meta: { 'legible/checkout': card.meta } } });
      } else if (m.method === 'ui/notifications/size-changed' && m.params?.height) {
        f.style.height = Math.min(640, Math.max(80, m.params.height)) + 'px';
      } else if (m.method === 'ui/open-link' && m.id != null) {
        const u = String(m.params?.url || '');
        const to = isRecordedMock(u) && B ? payHref(B.pay, pay$) : u;  // the recorded Bilt card: the person's own Pay goes to the live pay page
        if (/^https:\/\/([a-z0-9-]+\.)*whop\.com\//.test(to) || to !== u) { window.open(to, '_blank', 'noopener'); send({ jsonrpc: '2.0', id: m.id, result: {} }); }
        else send({ jsonrpc: '2.0', id: m.id, result: { isError: true } });
      } else if (m.id != null) send({ jsonrpc: '2.0', id: m.id, error: { code: -32601, message: 'Not available in a replay' } });
    };
    addEventListener('message', onMsg);
    const off = () => removeEventListener('message', onMsg);
    offs.set(f, off);  // removed with the card (stepping back), or when the dialog closes or the tab switches
    cleanups.push(off);
    return f;
  }

  function renderDoc(d: Discover, connect: boolean) {
    show(bar, docBox);
    url.textContent = shownUrl(d.agents_md.url);
    const mark = (text: string) => text.split('\n').flatMap((ln, i) => {
      const hit = ln.includes(R.mcp.endpoint) || ln.includes(d.endpoint);
      const node: Node = hit ? h('mark', { className: connect && ln.includes(R.mcp.endpoint) ? 'use' : '' }, ln) : document.createTextNode(ln);
      return i ? [document.createTextNode('\n'), node] : [node];
    });
    const cat = d.ai_catalog.text.split('\n').filter(ln => /"(url|type|title|name)"/.test(ln)).join('\n');
    docBox.replaceChildren(h('p', { className: 'k' }, `${shownUrl(d.agents_md.url)}  (the text is served from ${shownUrl(d.agents_md.served_from)})`),
      h('pre', {}, ...mark(agentsHead(d.agents_md.text))),
      h('p', { className: 'k' }, `${shownUrl(d.ai_catalog.url)}  (excerpt)`), h('pre', {}, ...mark(cat)));
    docBox.querySelector(connect ? 'mark.use' : 'mark')?.scrollIntoView({ block: 'nearest' });
  }

  function renderMcp() {
    const m = R.mcp, n = m.steps.length, t = at - D.length;
    if (t < 0 && disc) {  // finding the MCP from the store's website
      if (at <= 1 && disc.frames?.length) {
        url.textContent = shownUrl(disc.site_url) + (disc.live.footer_link ? '' : ', with the link agent_ready adds');
        showPage(disc.frames[0], at === 1 ? disc.box : null, { click: at === 1 });
        end.hidden = true;
      } else renderDoc(disc, at === 3);
    } else {
      show(mcpBox);
      // Keyed: what is already on screen stays (an iframe moved in the page would reload), new items are appended.
      const want: [string, () => HTMLElement][] = [['ep', () => h('p', { className: 'k' }, `Store MCP server: ${m.endpoint}`)]];
      m.steps.slice(0, Math.min(t + 1, n)).forEach((st, i) => {
        if (st.say) want.push([`say${i}`, () => h('div', { className: 'rp-msg' }, st.say)]);
        want.push([`call${i}`, () => h('div', { className: 'rp-call' }, h('header', {}, h('b', {}, st.tool), `(${Object.keys(st.args).length ? JSON.stringify(st.args) : ''})`),
          h('ul', {}, ...st.summary.map(x => h('li', {}, x))))]);
      });
      if (t >= n && m.card) want.push(['card', () => cardFrame(m.card!)]);
      if (t >= n + 1) want.push(['final', () => h('div', { className: 'rp-msg' }, plain(m.final))]);
      const have = [...mcpBox.children] as HTMLElement[];
      let keep = 0;
      while (keep < have.length && keep < want.length && have[keep].dataset.key === want[keep][0]) keep++;
      have.slice(keep).forEach(x => { offs.get(x)?.(); x.remove(); });
      want.slice(keep).forEach(([key, make]) => { const x = make(); x.dataset.key = key; mcpBox.append(x); });
      mcpBox.scrollTo({ top: mcpBox.scrollHeight, behavior: calm ? 'auto' : 'smooth' });
    }
    const how = D.slice(0, Math.min(at + 1, D.length)).map((b, i) => h('li', { className: 'how' + (i === at ? ' now' : '') }, h('span', { className: 'k' }, 'illustration'), h('span', {}, b.action)));
    const calls = t < 0 ? [] : m.steps.slice(0, Math.min(t + 1, n)).map((st, i) => h('li', { className: i === t ? 'now' : '' },
      h('span', { className: 'k' }, String(i + 1).padStart(2, '0')), h('span', {}, st.tool)));
    const list = h('ol', { className: 'rp-steps' }, ...how, ...calls);
    const rows: [string, RunMeta, boolean][] = [['Before the fix', R.web.before.run, false], ['After the fix', R.web.after.run, false], ["Store's MCP", m.run, true]];
    const cmpNote = `Each row is one run's own recorded numbers (input tokens include cached input), not an average and not a speed benchmark. ` +
      `The web runs (${R.web.after.run.date}) used saved copies of the store page; the MCP run (${m.run.date}) used the live store MCP.`;
    side.replaceChildren(tally(t >= n + 1), stats(t < 0 ? `0 of ${n}` : `${Math.min(t + 1, n)} of ${n}`),
      disc && t < 0 ? h('p', { className: 'note', title: liveNote(disc) }, liveShort(disc)) : '', list,
      t >= 0 ? h('table', { className: 'rp-cmp', title: cmpNote }, h('thead', {}, h('tr', {}, ...['One run each', 'Steps', 'Time', 'Tokens', 'Plan'].map(x => h('th', {}, x)))),
        h('tbody', {}, ...rows.map(([x, r, now]) => h('tr', { className: now ? 'now' : '' }, h('td', {}, x), h('td', {}, String(r.steps)), h('td', {}, secs(r.seconds)),
          h('td', {}, tokens(r.input_tokens + r.output_tokens)), h('td', {}, r.ok ? 'right' : 'wrong'))))) : '',
      t >= n + 1 ? pay() : '');
    list.lastElementChild?.scrollIntoView({ block: 'nearest' });
    live.textContent = t < 0 ? D[at].action : t < n ? `Tool call ${t + 1}: ${m.steps[t].tool}` : t === n ? 'The checkout card' : 'The agent’s answer';
  }

  function renderBilt() {
    const b = B!, n = b.steps.length, t = at;
    show(mcpBox);
    const want: [string, () => HTMLElement][] = [['ep', () => h('p', { className: 'k' }, h('span', { className: 'rp-badge rec' }, b.label),
      `A Bilt benchmark run on ${b.store_name} (our own store), with two MCP servers: the store's and the Bilt Member MCP. The person asked: “${b.prompt}”`)]];
    b.steps.slice(0, Math.min(t + 1, n)).forEach((st, i) => {
      if (st.say) want.push([`say${i}`, () => h('div', { className: 'rp-msg' }, st.say)]);
      want.push([`call${i}`, () => h('div', { className: 'rp-call' + (st.server === 'bilt' ? ' bilt' : '') },
        h('header', {}, h('span', { className: 'rp-badge' }, st.server === 'bilt' ? 'Bilt Member MCP' : 'store MCP'), h('b', {}, st.tool), `(${Object.keys(st.args).length ? JSON.stringify(st.args) : ''})`),
        h('ul', {}, ...st.summary.map(x => h('li', {}, x))))]);
    });
    if (t >= n && b.card) {
      want.push(['cardnote', () => h('p', { className: 'note' }, `The checkout card, rendered inline from the recorded result. Points: ${DEMO_POINTS}. Bilt Cash: ${DEMO_CASH}.`)]);
      want.push(['card', () => cardFrame(b.card!)]);
    }
    if (t >= n + 1) want.push(['final', () => h('div', { className: 'rp-msg' }, plain(b.final))]);
    const have = [...mcpBox.children] as HTMLElement[];
    let keep = 0;
    while (keep < have.length && keep < want.length && have[keep].dataset.key === want[keep][0]) keep++;
    have.slice(keep).forEach(x => { offs.get(x)?.(); x.remove(); });
    want.slice(keep).forEach(([key, make]) => { const x = make(); x.dataset.key = key; mcpBox.append(x); });
    mcpBox.scrollTo({ top: mcpBox.scrollHeight, behavior: calm ? 'auto' : 'smooth' });
    const list = h('ol', { className: 'rp-steps' }, ...b.steps.slice(0, Math.min(t + 1, n)).map((st, i) => h('li', { className: i === t ? 'now' : '' },
      h('span', { className: 'k' }, String(i + 1).padStart(2, '0')), h('span', {}, st.tool), h('span', { className: 'k' }, st.server === 'bilt' ? 'Bilt' : 'store'))));
    const payBox = h('div', { className: 'rp-pay' }, h('p', { className: 'k' }, 'Live checkout, not recorded'), h('h4', {}, `${b.plan.title}, ${b.plan.price}`),
      h('p', { className: 'note' }, `You pay. Agents never pay. Opens the store's pay page: you pick the points (${DEMO_POINTS}) and pay on Bilt's own page.`),
      h('div', { className: 'row' }, h('a', { href: payHref(b.pay, pay$), target: '_blank', rel: 'noopener' }, 'Pay on Bilt')));
    side.replaceChildren(tally(t >= n + 1), stats(`${Math.min(t + 1, n)} of ${n}`),
      h('p', { className: 'note' }, `Recorded. A real member account: its points balance, Bilt Cash balance, credit and ids are hidden; shown is only what the agent derived. Points: ${DEMO_POINTS}. Bilt Cash: ${DEMO_CASH}.`),
      list, t >= n + 1 ? payBox : '');
    list.lastElementChild?.scrollIntoView({ block: 'nearest' });
    live.textContent = t < n ? `Tool call ${t + 1}: ${b.steps[t].tool}` : t === n ? 'The checkout card' : 'The agent’s answer';
  }

  function render() {
    tabs.forEach(([k, b]) => b.setAttribute('aria-pressed', String(k === mode)));
    sws.forEach(([k, b]) => b.setAttribute('aria-pressed', String(k === payBy)));
    swBox.hidden = mode !== 'mcp';
    main.hidden = ctl.hidden = mode === 'ba'; baBox.hidden = mode !== 'ba';
    if (mode === 'ba') {
      if (!baMounted && baMod) { baMounted = true; try { baMod.mountBeforeAfter(baBox, { store: R.store, onAccept: inDashboard ? () => window.parent.postMessage({ type: 'legible:accept' }, '*') : undefined }); } catch { tabs[3][1].hidden = true; } }
      return;
    }
    const illus = mode === 'mcp' && !bilt() && at < D.length;
    title.title = illus ? `How an agent would find the store's MCP with agent_ready on the site. Then: ${runLabel(run())}` : runLabel(run());
    prog.style.width = `${(at / Math.max(1, beats() - 1)) * 100}%`;
    if (bilt()) renderBilt(); else if (mode === 'mcp') renderMcp(); else renderWeb();
    play.textContent = playing ? 'Pause' : at >= beats() - 1 ? 'Replay' : 'Play';
  }
  function beatText(): [string, string] {
    if (bilt()) { const st = B!.steps[at]; return [st ? st.say + st.summary.join(' ') : '', '']; }
    if (mode === 'ba') return ['', ''];
    if (mode !== 'mcp') { const s = R.web[mode].steps[at]; return [s.action + (s.say || ''), s.tool]; }
    if (at < D.length) return [D[at].action, at >= 2 ? 'doc' : ''];
    const st = R.mcp.steps[at - D.length];
    return [st ? st.say + st.summary.join(' ') : '', ''];
  }
  function schedule() {
    clearTimeout(timer);
    if (!playing) return;
    if (at >= beats() - 1) { playing = false; render(); return; }
    const [text, kind] = beatText();
    timer = setTimeout(() => { at++; render(); schedule(); }, beatMs(text, kind) / speed);
  }
  const go = (i: number) => { at = Math.max(0, Math.min(beats() - 1, i)); render(); schedule(); };
  const cleanups: (() => void)[] = [], offs = new WeakMap<Element, () => void>();
  const cleanup = () => { while (cleanups.length) cleanups.pop()!(); };
  function switchTo(k: typeof mode) { mode = k; cleanup(); mcpBox.replaceChildren(); at = 0; if (k === 'ba') playing = false; render(); schedule(); }
  async function switchPay(k: typeof payBy) {
    if (k === 'bilt' && !B) {
      B = await fetch(new URL('data/bilt-mcp.json', HERE)).then(r => r.ok ? r.json() : null).catch(() => null);
      if (!B?.steps?.length) { B = null; sws[1][1].hidden = true; return; }
    }
    payBy = k; switchTo('mcp');
  }
  play.addEventListener('click', () => { if (!playing && at >= beats() - 1) at = 0; playing = !playing; render(); schedule(); });
  next.addEventListener('click', () => { playing = false; go(at + 1); });
  back.addEventListener('click', () => { playing = false; go(at - 1); });
  pace.addEventListener('change', () => { speed = Number(pace.value) || 1; schedule(); });
  const keys = (e: KeyboardEvent) => {
    if (e.key === 'Escape') shut();
    else if (e.key === 'ArrowRight') next.click();
    else if (e.key === 'ArrowLeft') back.click();
    else if (e.key === ' ' && !(e.target instanceof HTMLButtonElement || e.target instanceof HTMLSelectElement)) { e.preventDefault(); play.click(); }
  };
  const onResize = () => render();
  function shut() {
    clearTimeout(timer); cleanup(); removeEventListener('keydown', keys); removeEventListener('resize', onResize);
    dlg.remove(); document.documentElement.style.overflow = prevOverflow; opener.focus();
  }
  close.addEventListener('click', shut);
  dlg.addEventListener('click', e => { if (e.target === dlg) shut(); });
  addEventListener('keydown', keys);
  addEventListener('resize', onResize);
  img.addEventListener('load', () => { if (mode !== 'mcp' || at < 2) render(); });
  playing = !calm;
  render(); schedule();
  play.focus();
}
