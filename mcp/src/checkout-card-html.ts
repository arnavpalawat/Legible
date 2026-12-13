// The checkout card's HTML (an MCP App view, see checkout-card.ts). One static document per kind: the only thing
// substituted is the kind itself, a fixed literal. Everything the card shows arrives at runtime from the host
// (ui/notifications/tool-input and tool-result) and is written with textContent, never as HTML, because plan and
// store names are creator-controlled Whop data. Links are only opened if they are https (or http on localhost for
// the local demo) and have the expected shape. The card never submits a payment: its buttons open Bilt's page or
// mount Whop's own checkout element, and the person pays there.
//
// Plain JS, no build step and no dependencies, written against the MCP Apps protocol (2026-01-26): JSON-RPC 2.0 over
// postMessage with the host window.
export type CardKind = "bilt" | "whop";

const PAGE = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>Checkout</title>
<style>
  :root {
    color-scheme: light;
    --bg: var(--color-background-primary, #ffffff);
    --bg2: var(--color-background-secondary, #f6f5f1);
    --ink: var(--color-text-primary, #1b1b19);
    --muted: var(--color-text-secondary, #6b6a64);
    --line: var(--color-border-primary, #e4e2da);
    --accent: #1b1b19; --accent-ink: #ffffff;
    --ok: #0b6b4f; --warn: #a3490b; --warn-bg: #fff6ef;
  }
  :root[data-theme="dark"] {
    color-scheme: dark;
    --bg: var(--color-background-primary, #1f1f1d);
    --bg2: var(--color-background-secondary, #2a2a27);
    --ink: var(--color-text-primary, #f2f1ec);
    --muted: var(--color-text-secondary, #a9a8a1);
    --line: var(--color-border-primary, #3a3a36);
    --accent: #f2f1ec; --accent-ink: #1b1b19;
    --ok: #4cc59a; --warn: #f0a26b; --warn-bg: #3a2a1e;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; background: transparent; }
  body { font: 14px/1.45 var(--font-sans, -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", sans-serif); color: var(--ink); }
  .card { background: var(--bg); border: 1px solid var(--line); border-radius: 14px; padding: 16px 18px; max-width: 560px; }
  .store { font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: .06em; margin: 0 0 2px; }
  .plan { font-size: 16px; font-weight: 650; margin: 0 0 10px; overflow-wrap: anywhere; }
  .env { display: inline-block; font-size: 11px; font-weight: 600; letter-spacing: .03em; padding: 2px 8px; border-radius: 99px; border: 1px solid var(--line); color: var(--muted); margin: 0 0 12px; }
  table { width: 100%; border-collapse: collapse; margin: 0 0 12px; }
  td { padding: 5px 0; vertical-align: top; }
  td.v { text-align: right; white-space: nowrap; padding-left: 12px; font-variant-numeric: tabular-nums; }
  tr.due td { border-top: 1px solid var(--line); padding-top: 9px; font-weight: 650; font-size: 15px; }
  tr.coupon td { color: var(--ok); }
  .small { font-size: 12px; color: var(--muted); }
  .btn { display: inline-flex; align-items: center; justify-content: center; gap: 6px; min-height: 40px; padding: 9px 16px; border-radius: 999px; border: 1px solid var(--accent); background: var(--accent); color: var(--accent-ink); font: inherit; font-weight: 600; text-decoration: none; cursor: pointer; }
  .btn.secondary { background: transparent; color: var(--ink); border-color: var(--line); }
  .btn:disabled { opacity: .5; cursor: default; }
  .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .status { margin: 12px 0 0; padding: 9px 12px; border-radius: 10px; background: var(--bg2); display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
  .status b.paid { color: var(--ok); }
  .verdict { margin: 10px 0 0; padding: 9px 12px; border-radius: 10px; background: var(--bg2); }
  .verdict.warn { background: var(--warn-bg); color: var(--warn); }
  .afford { margin: 12px 0 0; }
  .afford input { font: inherit; width: 9em; padding: 7px 10px; border-radius: 8px; border: 1px solid var(--line); background: var(--bg); color: var(--ink); }
  .err { color: var(--warn); overflow-wrap: anywhere; }
  .linktext { font: 12px ui-monospace, SFMono-Regular, Menlo, monospace; overflow-wrap: anywhere; user-select: all; margin: 6px 0 0; }
  #embed { margin: 12px 0 0; min-height: 0; }
  [hidden] { display: none !important; }
</style>
</head>
<body>
<div class="card" id="card">
  <p class="store" id="store"></p>
  <p class="plan" id="plan">Loading checkout…</p>
  <span class="env" id="env" hidden></span>
  <table id="lines" hidden><tbody id="tbody"></tbody></table>
  <p class="err" id="error" hidden></p>
  <div class="row" id="actions" hidden>
    <a class="btn" id="pay" href="#" target="_blank" rel="noopener noreferrer"></a>
  </div>
  <p class="small" id="paynote" hidden></p>
  <p class="linktext" id="linktext" hidden></p>
  <div id="embed" hidden></div>
  <div class="status" id="status" hidden>
    <span>Status: <b id="statustext">Not paid yet</b></span>
    <button class="btn secondary" id="refresh" type="button">Refresh</button>
  </div>
  <div class="afford" id="afford" hidden>
    <div class="small" style="margin:0 0 6px">Overdraft check (read-only): enter the available credit on your Bilt Card.</div>
    <div class="row">
      <input id="credit" inputmode="decimal" maxlength="16" placeholder="$1,250.00" aria-label="Available credit on your Bilt Card">
      <button class="btn secondary" id="check" type="button">Check</button>
    </div>
  </div>
  <div class="verdict" id="verdict" hidden></div>
</div>
<script>
(function () {
  "use strict";
  var KIND = "__KIND__";
  var PROTOCOL = "2026-01-26";
  var BILT_LINK_HOSTS = ["legibleperi.netlify.app"];
  var $ = function (id) { return document.getElementById(id); };
  var show = function (id, on) { $(id).hidden = !on; };
  var text = function (id, t) { $(id).textContent = t == null ? "" : String(t); };

  // ---- JSON-RPC over postMessage with the host (the parent window only) ----
  var nextId = 1, pending = {};
  function post(msg) { window.parent.postMessage(msg, "*"); }
  function request(method, params) {
    var id = nextId++;
    post({ jsonrpc: "2.0", id: id, method: method, params: params });
    return new Promise(function (resolve, reject) {
      pending[id] = { resolve: resolve, reject: reject };
      setTimeout(function () { if (pending[id]) { delete pending[id]; reject(new Error("timeout")); } }, 30000);
    });
  }
  function notify(method, params) { post({ jsonrpc: "2.0", method: method, params: params || {} }); }

  window.addEventListener("message", function (e) {
    if (e.source !== window.parent) return; // ignore frames we embed (Whop) and anything else
    var m = e.data;
    if (!m || typeof m !== "object" || m.jsonrpc !== "2.0") return;
    if (m.id != null && !m.method) {
      var p = pending[m.id];
      if (!p) return;
      delete pending[m.id];
      if (m.error) p.reject(new Error((m.error && m.error.message) || "error")); else p.resolve(m.result);
      return;
    }
    if (typeof m.method !== "string") return;
    if (m.id != null) { // a request from the host
      if (m.method === "ui/resource-teardown" || m.method === "ping") post({ jsonrpc: "2.0", id: m.id, result: {} });
      else post({ jsonrpc: "2.0", id: m.id, error: { code: -32601, message: "Method not found" } });
      return;
    }
    var params = m.params || {};
    if (m.method === "ui/notifications/tool-input") onInput(params.arguments || {});
    else if (m.method === "ui/notifications/tool-result") onResult(params);
    else if (m.method === "ui/notifications/host-context-changed") applyContext(params);
  });

  // ---- theme and size ----
  function applyContext(ctx) {
    if (!ctx || typeof ctx !== "object") return;
    if (ctx.theme === "dark" || ctx.theme === "light") document.documentElement.setAttribute("data-theme", ctx.theme);
    var vars = ctx.styles && ctx.styles.variables;
    if (vars && typeof vars === "object") {
      Object.keys(vars).forEach(function (k) {
        if (/^--[a-zA-Z0-9-]{1,64}$/.test(k) && typeof vars[k] === "string" && vars[k].length < 200) document.documentElement.style.setProperty(k, vars[k]);
      });
    }
  }
  var lastH = 0;
  function reportSize() {
    var h = Math.ceil(document.documentElement.getBoundingClientRect().height);
    if (h !== lastH) { lastH = h; notify("ui/notifications/size-changed", { width: Math.ceil(document.documentElement.scrollWidth), height: h }); }
  }
  if (window.ResizeObserver) new ResizeObserver(reportSize).observe(document.documentElement);

  // ---- data ----
  var input = {}, data = null, extra = {}, hostCaps = {}, link = null, polling = null, polls = 0;

  function parseResult(r) {
    var t = r && r.content && r.content[0] && r.content[0].type === "text" ? r.content[0].text : "";
    try { return { ok: !r.isError, data: JSON.parse(t), text: t }; } catch (_) { return { ok: false, data: null, text: t }; }
  }
  // Only links of the expected shape: https (http only on localhost, for the local demo), no credentials in the URL.
  function safeUrl(u, kind) {
    if (typeof u !== "string" || u.length > 4096) return null;
    var x; try { x = new URL(u); } catch (_) { return null; }
    var local = x.hostname === "localhost" || x.hostname === "127.0.0.1";
    if (!(x.protocol === "https:" || (x.protocol === "http:" && local)) || x.username || x.password) return null;
    // Bilt links are our own server's pay links: only on our deployed host (or localhost for the demo), never a host
    // the result names, so a tampered result or a poisoned Host header can't point the button at a look-alike page.
    if (kind === "bilt" && (!(local || BILT_LINK_HOSTS.indexOf(x.hostname) >= 0) || !/\\/bilt-checkout\\/[A-Za-z0-9_-]+\\/?$/.test(x.pathname))) return null;
    if (kind === "whop" && !(x.hostname === "whop.com" || /\\.whop\\.com$/.test(x.hostname))) return null;
    return x.href;
  }
  function line(label, value, cls) {
    var tr = document.createElement("tr");
    if (cls) tr.className = cls;
    var a = document.createElement("td"), b = document.createElement("td");
    a.textContent = label; b.textContent = value; b.className = "v";
    tr.appendChild(a); tr.appendChild(b);
    $("tbody").appendChild(tr);
  }
  function fail(msg) { text("error", msg); show("error", true); reportSize(); }

  function onInput(args) { input = args && typeof args === "object" ? args : {}; }

  function onResult(r) {
    var meta = r && r._meta && r._meta["legible/checkout"];
    extra = meta && typeof meta === "object" ? meta : {};
    var p = parseResult(r || {});
    if (!p.ok || !p.data || typeof p.data !== "object") {
      text("plan", KIND === "bilt" ? "Pay with Bilt" : "Checkout");
      fail(p.text ? p.text.slice(0, 600) : "The checkout couldn't be created.");
      return;
    }
    data = p.data;
    render();
  }

  function couponLine(c) {
    if (!c || typeof c !== "object") return null;
    var off = String(c.amount_off || "");
    if (c.kind === "points" && c.points) return [Number(c.points).toLocaleString("en-US") + " Bilt points", "\\u2212" + off + " (demo points value)"];
    if (c.kind === "bilt_cash") return ["Bilt Cash coupon", "\\u2212" + off + " (demo; no Bilt Cash spent)"];
    return ["Coupon " + String(c.code || ""), "\\u2212" + off];
  }

  function render() {
    $("tbody").textContent = "";
    text("store", extra.store || "");
    show("store", !!extra.store);
    if (KIND === "bilt") renderBilt(); else renderWhop();
    reportSize();
  }

  function renderBilt() {
    text("plan", extra.plan || data.line_item || data.plan_id || "Pay with Bilt");
    var mock = /^MOCK/.test(String(data.environment || ""));
    text("env", mock ? "MOCK: no Bilt session" : "Bilt Checkout STAGING: test cards only");
    show("env", true);
    if (data.plan_price) line("Plan price", data.plan_price);
    if (data.first_payment) line("First payment", data.first_payment);
    var cl = couponLine(data.coupon);
    if (cl) line(cl[0], cl[1], "coupon");
    var pa = data.points_applied;
    if (pa && typeof pa === "object" && pa.points) {
      line(Number(pa.points).toLocaleString("en-US") + " Bilt points", "\\u2212" + String(pa.amount_off || "") + " (demo points value)", "coupon");
    }
    var ca = data.bilt_cash_applied;
    if (ca && typeof ca === "object" && ca.amount_off) {
      line("Bilt Cash", "\\u2212" + String(ca.amount_off) + " (demo, nothing deducted)", "coupon");
    }
    if (data.nothing_left_to_pay) {
      line("Due with Bilt", data.amount_due_with_bilt || "$0.00", "due");
      show("lines", true);
      setButton(safeUrl(data.checkout_url, "whop"), "Checkout on Whop",
        "The coupon covers the whole first payment, so no Bilt checkout was opened. Enter the code " +
        String((data.coupon && data.coupon.code) || "") + " at Whop's checkout. You pay; the assistant never does.");
      return;
    }
    line("Amount due", data.amount || "", "due");
    show("lines", true);
    link = safeUrl(data.checkout_link, "bilt");
    setButton(link, "Pay with Bilt (staging)",
      "Opens Bilt's own checkout page (staging, test cards only). You pay there; the assistant never pays." +
      (pa && pa.points ? " Points: demo value; not actually deducted from your Bilt account." : "") +
      (ca && ca.amount_off ? " Bilt Cash: demo; not actually deducted from your Bilt account." : "") +
      (data.link_expires_at ? " Link expires " + new Date(data.link_expires_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) + "." : ""));
    if (link && !mock) { setStatus(data.status || "OPEN", !!data.paid); show("status", true); }
    if (data.plan_id) show("afford", true);
  }

  function renderWhop() {
    text("plan", extra.plan || "Checkout on Whop");
    if (data.price) line("Price", data.price, "due");
    show("lines", !!data.price);
    var url = safeUrl(data.checkout_url, "whop");
    var plan = typeof input.plan_id === "string" && /^plan_[A-Za-z0-9]{1,40}$/.test(input.plan_id) ? input.plan_id
      : typeof extra.plan_id === "string" && /^plan_[A-Za-z0-9]{1,40}$/.test(extra.plan_id) ? extra.plan_id : null;
    setButton(url, "Checkout on Whop", "Opens Whop's checkout. You pay there; the assistant never pays.");
    if (plan && frameAllowed("https://cdn.whop.com")) embedWhop(plan, url);
  }

  function setButton(url, label, note) {
    var a = $("pay");
    a.textContent = label;
    if (!url) { fail("No usable checkout link came back. Ask the assistant for a new one."); return; }
    a.href = url;
    a.onclick = function (ev) { ev.preventDefault(); openLink(url); };
    show("actions", true);
    text("paynote", note); show("paynote", true);
  }

  function openLink(url) {
    request("ui/open-link", { url: url }).then(function (r) {
      if (r && r.isError) throw new Error("refused");
      if (KIND === "bilt" && url === link) startPolling();
    }).catch(function () {
      var w = null;
      try { w = window.open(url, "_blank", "noopener,noreferrer"); } catch (_) { w = null; }
      if (!w) { text("linktext", url); show("linktext", true); text("paynote", "Couldn't open it from here. Copy this link into your browser:"); reportSize(); }
      if (KIND === "bilt" && url === link) startPolling();
    });
  }

  // ---- Bilt status ----
  function setStatus(s, paid) {
    var b = $("statustext");
    b.className = paid ? "paid" : "";
    b.textContent = paid ? "Paid (Bilt reports COMPLETED; staging test payment)" : "Not paid yet (" + String(s || "unknown").slice(0, 40) + ")";
    if (paid) { show("refresh", false); stopPolling(); }
    reportSize();
  }
  function refresh() {
    if (!link) return Promise.resolve();
    $("refresh").disabled = true;
    return request("tools/call", { name: "bilt_checkout_status", arguments: { checkout_link: link } }).then(function (r) {
      var p = parseResult(r || {});
      if (p.ok && p.data) {
        setStatus(p.data.status, p.data.paid === true);
        if (/^(EXPIRED|CANCELED|CANCELLED|FAILED)$/.test(String(p.data.status))) stopPolling();
      } else {
        $("statustext").textContent = "Unknown: couldn't read it from Bilt";
        stopPolling();
      }
    }).catch(function () { $("statustext").textContent = "Unknown: couldn't read it from Bilt"; })
      .then(function () { $("refresh").disabled = false; reportSize(); });
  }
  function startPolling() {
    if (polling || !link) return;
    polls = 0;
    polling = setInterval(function () { if (++polls > 30) stopPolling(); else refresh(); }, 10000);
  }
  function stopPolling() { if (polling) clearInterval(polling); polling = null; }
  $("refresh").onclick = refresh;

  // ---- overdraft check (read-only, in the card) ----
  // Compares the amount due on THIS checkout (from our server's result, already net of the coupon) with the credit the
  // person types. Same rule and wording as check_affordability, which can't be called here: checkout_with_bilt has
  // already used the coupon up, so the tool would no longer count it.
  function cents(s) { // "$1,234", "1234.5" -> cents; anything else null
    var m = /^\\s*\\$?\\s*(\\d{1,3}(?:,\\d{3})+|\\d+)(?:\\.(\\d{1,2}))?\\s*$/.exec(String(s));
    if (!m) return null;
    var c = Number(m[1].replace(/,/g, "")) * 100 + Number((m[2] || "").padEnd(2, "0"));
    return Number.isSafeInteger(c) && c < 1e11 ? c : null;
  }
  function usd(c) { return "$" + (c / 100).toFixed(2); }
  $("check").onclick = function () {
    var el = $("verdict"), avail = cents($("credit").value), due = data ? cents(data.amount) : null;
    if (avail === null || due === null) { el.className = "verdict warn"; el.textContent = "Enter a dollar amount, e.g. $1,250."; }
    else if (due > avail) {
      el.className = "verdict warn";
      el.textContent = "Warning: this would put you over your available credit by " + usd(due - avail) + " (" + usd(due) + " due, " + usd(avail) + " available).";
    } else {
      el.className = "verdict";
      el.textContent = "OK: " + usd(due) + " fits within your " + usd(avail) + " available credit, leaving " + usd(avail - due) + ".";
    }
    show("verdict", true);
    reportSize();
  };

  // ---- Whop embedded checkout (Whop's own element; the person pays inside Whop's frame) ----
  function frameAllowed(origin) {
    var f = hostCaps && hostCaps.sandbox && hostCaps.sandbox.csp && hostCaps.sandbox.csp.frameDomains;
    if (!Array.isArray(f)) return true; // not reported: try, and keep the button on screen
    return f.some(function (d) { return d === origin || d === "https://*.whop.com"; });
  }
  function embedWhop(plan, url) {
    var box = $("embed"), done = false;
    var giveUp = function () {
      if (done) return; done = true;
      box.hidden = true; box.textContent = "";
      text("paynote", "Whop's checkout couldn't load inside this card. Use the button to open it on Whop. You pay there; the assistant never pays.");
      reportSize();
    };
    var timer = setTimeout(giveUp, 15000);
    var s = document.createElement("script");
    s.src = "https://cdn.whop.com/elements/amber/elements.js";
    s.async = true;
    s.onerror = giveUp;
    s.onload = function () {
      try {
        if (typeof window.WhopElements !== "function") return giveUp();
        var dark = document.documentElement.getAttribute("data-theme") === "dark";
        var whop = window.WhopElements({ locale: "en", appearance: { theme: { appearance: dark ? "dark" : "light", accentColor: "gray", grayColor: "gray" } } });
        var co = whop.checkout.create({
          plan: plan,
          onComplete: function (c) {
            if (c && c.result === "payment") { text("paynote", "Payment submitted on Whop. Whop confirms it by email."); reportSize(); }
          },
        });
        var el = co.create("checkout", {
          onReady: function () { if (done) return; done = true; clearTimeout(timer); text("paynote", "Whop's own checkout, below. You pay there; the assistant never pays. Or open it on Whop."); reportSize(); },
          onError: function () { clearTimeout(timer); giveUp(); },
        });
        box.hidden = false;
        el.mount(box);
        reportSize();
      } catch (_) { clearTimeout(timer); giveUp(); }
    };
    document.head.appendChild(s);
  }

  // ---- handshake ----
  request("ui/initialize", {
    protocolVersion: PROTOCOL,
    appCapabilities: {},
    clientInfo: { name: "legible-checkout-card", version: "1.0.0" },
  }).then(function (res) {
    hostCaps = (res && res.hostCapabilities) || {};
    applyContext(res && res.hostContext);
    notify("ui/notifications/initialized", {});
    reportSize();
  }).catch(function () { notify("ui/notifications/initialized", {}); });
})();
</script>
</body>
</html>
`;

export const cardHtml = (kind: CardKind) => PAGE.replace("__KIND__", kind === "bilt" ? "bilt" : "whop");
