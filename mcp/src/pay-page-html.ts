// The public pay page (pay-page.ts): plan and price, then "How do you want to pay?" with two equal options.
// Static: the page reads everything from /pay/<store>/<plan>/info and writes it with textContent (plan and store names
// are creator-controlled). Whop: Whop's own checkout element, or Whop's page. Bilt: an optional demo-points field,
// then a STAGING checkout link the person opens and pays on Bilt's own page. Bilt's checkout page sends
// X-Frame-Options: DENY, so it can't be shown inside this page. Nothing on this page pays or submits a payment.
export const PAY_PAGE = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta name="robots" content="noindex">
<title>Checkout</title>
<style>
  :root { color-scheme: light dark; --bg: #f6f5f1; --panel: #fff; --ink: #1b1b19; --muted: #6b6a64; --line: #e4e2da; --ok: #0b6b4f; --warn: #a3490b; --warn-bg: #fff6ef; --accent: #1b1b19; --accent-ink: #fff; }
  @media (prefers-color-scheme: dark) { :root { --bg: #161615; --panel: #1f1f1d; --ink: #f2f1ec; --muted: #a9a8a1; --line: #3a3a36; --ok: #4cc59a; --warn: #f0a26b; --warn-bg: #3a2a1e; --accent: #f2f1ec; --accent-ink: #1b1b19; } }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--ink); font: 15px/1.5 -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", sans-serif; }
  main { max-width: 560px; margin: 0 auto; padding: 40px 20px 80px; }
  .panel { background: var(--panel); border: 1px solid var(--line); border-radius: 14px; padding: 22px; }
  .store { font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: .06em; margin: 0; }
  h1 { font-size: 22px; margin: 2px 0 6px; overflow-wrap: anywhere; }
  .price { font-size: 32px; font-weight: 650; margin: 0; font-variant-numeric: tabular-nums; }
  h2 { font-size: 16px; margin: 24px 0 12px; }
  .choices { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
  .choice { font: inherit; text-align: left; cursor: pointer; padding: 16px; border-radius: 12px; border: 1px solid var(--line); background: var(--panel); color: var(--ink); min-height: 92px; }
  .choice:hover, .choice[aria-pressed="true"] { border-color: var(--ink); }
  .choice b { display: block; font-size: 15px; }
  .choice span { display: block; font-size: 12px; color: var(--muted); margin-top: 4px; }
  @media (max-width: 460px) { .choices { grid-template-columns: 1fr; } }
  .btn { display: inline-flex; align-items: center; justify-content: center; min-height: 42px; padding: 9px 18px; border-radius: 999px; border: 1px solid var(--accent); background: var(--accent); color: var(--accent-ink); font: inherit; font-weight: 600; text-decoration: none; cursor: pointer; }
  .btn.secondary { background: transparent; color: var(--ink); border-color: var(--line); }
  .btn:disabled { opacity: .5; cursor: default; }
  .small { font-size: 12px; color: var(--muted); }
  label { display: block; font-weight: 600; margin: 0 0 4px; }
  input { font: inherit; width: 10em; padding: 8px 10px; border-radius: 8px; border: 1px solid var(--line); background: var(--panel); color: var(--ink); }
  table { width: 100%; border-collapse: collapse; margin: 14px 0; }
  td { padding: 5px 0; } td.v { text-align: right; font-variant-numeric: tabular-nums; }
  tr.due td { border-top: 1px solid var(--line); padding-top: 9px; font-weight: 650; }
  tr.coupon td { color: var(--ok); }
  .status { margin: 14px 0 0; padding: 10px 12px; border-radius: 10px; background: var(--bg); }
  .status b.paid { color: var(--ok); }
  .err { color: var(--warn); background: var(--warn-bg); padding: 9px 12px; border-radius: 10px; overflow-wrap: anywhere; }
  .env { display: inline-block; font-size: 11px; font-weight: 600; padding: 2px 8px; border-radius: 99px; border: 1px solid var(--line); color: var(--muted); }
  section { margin-top: 18px; }
  [hidden] { display: none !important; }
</style>
</head>
<body>
<main>
  <div class="panel">
    <p class="store" id="store"></p>
    <h1 id="plan">Loading…</h1>
    <p class="price" id="price"></p>
    <p class="err" id="loaderr" hidden></p>

    <div id="chooser" hidden>
      <h2>How do you want to pay?</h2>
      <div class="choices">
        <button class="choice" type="button" id="pick-whop" aria-pressed="false"><b>Pay with Whop</b><span>Card, Apple Pay and more, on Whop's checkout</span></button>
        <button class="choice" type="button" id="pick-bilt" aria-pressed="false"><b>Pay with Bilt (staging)</b><span>Bilt Checkout staging: test cards only, no real money</span></button>
      </div>
    </div>

    <section id="whop" hidden>
      <div id="whopembed"></div>
      <p class="small" id="whopnote">Loading Whop's checkout…</p>
      <a class="btn secondary" id="whoplink" href="#" target="_blank" rel="noopener noreferrer">Open the checkout on Whop</a>
    </section>

    <section id="bilt" hidden>
      <p><span class="env">Bilt Checkout STAGING: test cards only, no real money moves</span></p>
      <div id="pointsbox" hidden>
        <label for="points">Use Bilt points (optional)</label>
        <input id="points" inputmode="numeric" maxlength="6" placeholder="0" aria-describedby="pointshelp">
        <p class="small" id="pointshelp"></p>
      </div>
      <p><button class="btn" type="button" id="continue">Continue to Bilt</button></p>
      <p class="err" id="bilterr" hidden></p>
      <div id="summary" hidden>
        <table><tbody id="lines"></tbody></table>
        <a class="btn" id="biltlink" href="#" target="_blank" rel="noopener noreferrer">Pay with Bilt (staging)</a>
        <p class="small">Opens Bilt's own checkout page in a new tab. You pay there; nothing is paid until you do. Demo: the payee is Bilt's test merchant, so this doesn't start a Whop membership.</p>
        <div class="status"><span>Status: <b id="status">Not paid yet</b></span> <button class="btn secondary" type="button" id="refresh">Refresh</button></div>
      </div>
    </section>
  </div>
</main>
<script>
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var BASE = location.pathname.replace(/\\/+$/, "");
  var info = null, link = null, timer = null, polls = 0, whopLoaded = false;

  function getJSON(path, opts) {
    return fetch(BASE + path, Object.assign({ credentials: "same-origin", cache: "no-store" }, opts || {})).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (b) { return { ok: r.ok, body: b || {} }; });
    });
  }
  function safeLink(u, kind) {
    try {
      var x = new URL(u, location.href);
      if (x.protocol !== "https:" && !(x.protocol === "http:" && /^(localhost|127\\.0\\.0\\.1)$/.test(x.hostname))) return null;
      if (x.username || x.password) return null;
      if (kind === "bilt" && (x.origin !== location.origin || !/\\/bilt-checkout\\/[A-Za-z0-9_-]+\\/?$/.test(x.pathname))) return null;
      if (kind === "whop" && !(x.hostname === "whop.com" || /\\.whop\\.com$/.test(x.hostname))) return null;
      return x.href;
    } catch (_) { return null; }
  }
  function line(label, value, cls) {
    var tr = document.createElement("tr"); if (cls) tr.className = cls;
    var a = document.createElement("td"), b = document.createElement("td");
    a.textContent = label; b.textContent = value; b.className = "v";
    tr.appendChild(a); tr.appendChild(b); $("lines").appendChild(tr);
  }

  getJSON("/info").then(function (r) {
    if (!r.ok) { $("plan").textContent = "Checkout"; $("loaderr").textContent = r.body.error || "This checkout isn't available."; $("loaderr").hidden = false; return; }
    info = r.body;
    document.title = "Checkout: " + info.plan;
    $("store").textContent = info.store || "";
    $("plan").textContent = info.plan || "";
    $("price").textContent = info.price || "";
    var w = safeLink(info.checkout_url, "whop");
    if (w) $("whoplink").href = w; else $("whoplink").hidden = true;
    if (!info.bilt) { $("pick-bilt").disabled = true; $("pick-bilt").querySelector("span").textContent = "Not offered by this store"; }
    if (info.points) {
      $("pointsbox").hidden = false;
      $("points").placeholder = "0 to " + Number(info.max_points).toLocaleString("en-US");
      $("pointshelp").textContent = "Demo points value (" + info.cents_per_point + " cents per point); not checked against your Bilt balance, and no points are spent. Up to " +
        Number(info.max_points).toLocaleString("en-US") + " points.";
    }
    $("chooser").hidden = false;
  }).catch(function () { $("loaderr").textContent = "Couldn't load this checkout. Reload to try again."; $("loaderr").hidden = false; });

  function pick(which) {
    $("pick-whop").setAttribute("aria-pressed", String(which === "whop"));
    $("pick-bilt").setAttribute("aria-pressed", String(which === "bilt"));
    $("whop").hidden = which !== "whop";
    $("bilt").hidden = which !== "bilt";
    if (which === "whop") loadWhop();
  }
  $("pick-whop").onclick = function () { pick("whop"); };
  $("pick-bilt").onclick = function () { pick("bilt"); };

  // Whop's own checkout element: the person pays inside Whop's frame. If it can't load, the link opens Whop's page.
  function loadWhop() {
    if (whopLoaded || !info) return;
    whopLoaded = true;
    var done = false;
    var giveUp = function () { if (done) return; done = true; $("whopembed").textContent = ""; $("whopnote").textContent = "Whop's checkout couldn't load here. Open it on Whop instead."; };
    var t = setTimeout(giveUp, 15000);
    var s = document.createElement("script");
    s.src = "https://cdn.whop.com/elements/amber/elements.js"; s.async = true; s.onerror = giveUp;
    s.onload = function () {
      try {
        var dark = window.matchMedia && matchMedia("(prefers-color-scheme: dark)").matches;
        var whop = window.WhopElements({ locale: "en", appearance: { theme: { appearance: dark ? "dark" : "light", accentColor: "gray", grayColor: "gray" } } });
        var co = whop.checkout.create({ plan: info.plan_id, onComplete: function (c) { if (c && c.result === "payment") $("whopnote").textContent = "Payment done on Whop. Whop confirms it by email."; } });
        co.create("checkout", {
          onReady: function () { if (done) return; done = true; clearTimeout(t); $("whopnote").textContent = "Whop's own checkout. You pay here, on Whop."; },
          onError: function () { clearTimeout(t); giveUp(); },
        }).mount($("whopembed"));
      } catch (_) { clearTimeout(t); giveUp(); }
    };
    document.head.appendChild(s);
  }

  // Bilt: the server opens a staging checkout (with the points coupon, if any) and returns our pay link.
  $("continue").onclick = function () {
    var raw = String($("points").value || "").trim();
    if (raw && !/^\\d{1,6}$/.test(raw)) { showErr("Points must be a whole number."); return; }
    $("continue").disabled = true; $("bilterr").hidden = true;
    getJSON("/bilt", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ points: raw ? Number(raw) : 0 }) })
      .then(function (r) {
        if (!r.ok) { showErr(r.body.error || "Bilt Checkout didn't open."); $("continue").disabled = false; return; }
        var d = r.body;
        link = safeLink(d.checkout_link, "bilt");
        if (!link) { showErr("No usable checkout link came back."); $("continue").disabled = false; return; }
        $("lines").textContent = "";
        if (d.first_payment) line("First payment", d.first_payment);
        if (d.coupon) line(d.coupon.kind === "points" && d.coupon.points ? Number(d.coupon.points).toLocaleString("en-US") + " Bilt points" : "Coupon",
          "\\u2212" + d.coupon.amount_off + (d.coupon.kind === "points" ? " (demo points value)" : ""), "coupon");
        line("Amount due", d.amount, "due");
        $("biltlink").href = link;
        $("summary").hidden = false;
        $("continue").hidden = true; $("pointsbox").hidden = true;
      }).catch(function () { showErr("Couldn't reach the server. Try again."); $("continue").disabled = false; });
  };
  function showErr(t) { $("bilterr").textContent = t; $("bilterr").hidden = false; }

  $("biltlink").onclick = function () { startPolling(); }; // the link itself opens Bilt's page; the person pays there
  function refresh() {
    if (!link) return;
    getJSON("/status?link=" + encodeURIComponent(link)).then(function (r) {
      var b = $("status");
      if (!r.ok) { b.className = ""; b.textContent = "Unknown (" + String(r.body.error || "couldn't read it").slice(0, 120) + ")"; stopPolling(); return; }
      if (r.body.paid === true) { b.className = "paid"; b.textContent = "Paid (Bilt reports COMPLETED; staging test payment)"; stopPolling(); }
      else { b.className = ""; b.textContent = "Not paid yet (" + String(r.body.status || "unknown").slice(0, 40) + ")"; }
    }).catch(function () {});
  }
  function startPolling() { if (timer) return; polls = 0; timer = setInterval(function () { if (++polls > 30) stopPolling(); else refresh(); }, 10000); }
  function stopPolling() { if (timer) clearInterval(timer); timer = null; }
  $("refresh").onclick = refresh;
})();
</script>
</body>
</html>
`;
