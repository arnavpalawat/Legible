/* Ad test logger. Pseudonymous (a random id), first-party, no fingerprinting.
 *
 * What it sends (only to this site's own /_t/e and /_t/x): the server-issued random visitor
 * id and page-view id, the variant, and how the page was used:
 *   - summary (/_t/e): active time, time each page section was in view, deepest scroll,
 *     page height, window size rounded to 32 px, counts of "Add to cart" / "Checkout" / a few
 *     in-page links, the time and kind of the first step toward buying, and the time of the
 *     first interaction;
 *   - trace (/_t/x, batched every 2 s): pointer position sampled about 30 times a second
 *     while it moves (nothing when it rests), scroll position over time, each click or tap
 *     with the page section and the clicked element's own label (e.g. "button:Add to cart",
 *     never page text dumps), when the pointer enters and leaves each pack and call to
 *     action, and when the tab is hidden or shown. Coordinates are page-relative; the
 *     viewport-relative position is the page position minus the scroll position;
 *   - once per page view (/_t/m): campaign tags in the page address (utm_source, utm_medium,
 *     utm_campaign, utm_content, utm_term; only whether an ad click id is present, never the
 *     id), the referring site's host name, the screen size rounded to 32 px, and page-load
 *     timing (time to first byte, DOM ready, load);
 *   - session replay (/_t/r): an rrweb 2.4.0 recording of the page (its layout and changes,
 *     pointer, scroll, window size) with every form field masked, gzip-compressed, capped
 *     per page view. It is replayed only in our own analysis report.
 * What it never sends: keystrokes, text you type, form values (which colour or quantity you
 * pick), your cart, the URL or referrer, your user agent, screen, fonts, time zone, or
 * anything else about your device.
 * It sends nothing when the browser signals Global Privacy Control or Do Not Track,
 * or when the browser is automated (navigator.webdriver).
 * It also shows a small visible notice saying so.
 */
(function () {
  "use strict";
  // Two ways to run: on our own copy, the server injects the config (#adtest-config); on the store owner's
  // deployed A or B site, one tag loads this file:
  //   <script src="<collector>/_t/tracker.js" data-variant="a" data-endpoint="<collector>" defer></script>
  // and the config (a signed page-view token for that site's variant only) is fetched from the collector.
  // The visitor id comes back signed; it is kept in this site's own localStorage, never in a cookie.
  var me = document.currentScript;
  var ext = me && me.getAttribute("data-endpoint");
  if (ext) {
    var variant = me.getAttribute("data-variant") || "";
    var KEY = "adtest_vt", vt = "";
    try { vt = localStorage.getItem(KEY) || ""; } catch (e) { }
    var base = ext.replace(/\/+$/, "");
    fetch(base + "/_t/cfg?v=" + encodeURIComponent(variant) + (vt ? "&vt=" + encodeURIComponent(vt) : ""),
          { credentials: "omit" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (C) {
        if (!C) return;
        try { if (C.vt) localStorage.setItem(KEY, C.vt); } catch (e) { }
        if (window.rrweb) { run(C); return; }
        var rs = document.createElement("script");
        rs.src = base + "/_t/rrweb.js";
        rs.onload = rs.onerror = function () { run(C); };
        document.head.appendChild(rs);
      }, function () { });
    return;
  }
  var el = document.getElementById("adtest-config");
  if (!el) return;
  var C0;
  try { C0 = JSON.parse(el.textContent || "{}"); } catch (e) { return; }
  run(C0);

  function run(C) {

  var optedOut = navigator.globalPrivacyControl === true || navigator.doNotTrack === "1" ||
    window.doNotTrack === "1";
  var automated = navigator.webdriver === true;
  // Only the landing page is studied: a visit that starts on another route (e.g. /checkout)
  // records nothing.
  var onLandingAtLoad = location.pathname === (C.landing || "/");
  var active = !!C.collect && !optedOut && !automated && onLandingAtLoad;

  // ---------------------------------------------------------------- notice
  function notice() {
    if (!C.collect || document.getElementById("adtest-notice")) return;
    var box = document.createElement("div");
    box.id = "adtest-notice";
    box.setAttribute("role", "note");
    // bottom-left and below the store's own overlays (cart scrim z 20, drawer z 30),
    // so it never covers the cart or its buttons
    box.style.cssText = "position:fixed;left:12px;bottom:12px;z-index:10;max-width:300px;" +
      "background:#fff;color:#222;border:1px solid #bbb;border-radius:6px;padding:8px 10px;" +
      "font:12px/1.4 system-ui,-apple-system,Segoe UI,sans-serif;box-shadow:0 2px 8px rgba(0,0,0,.15)";
    var msg = document.createElement("span");
    msg.textContent = active
      ? "Design study: this page records scrolling, pointer movement and clicks under a random ID. " +
        "No typing, name, email or IP address is stored. "
      : "Design study page. Your browser asked not to be measured, so nothing is recorded. ";
    var more = document.createElement("a");
    more.href = C.privacy || "/_t/privacy";
    more.textContent = "Details";
    more.style.color = "#225";
    more.setAttribute("data-adtest-ignore", "1");
    // No dismiss button: it stays visible, and an extra button here would be picked
    // up by the human scan as the hero's call to action.
    box.appendChild(msg); box.appendChild(more);
    document.body.appendChild(box);
  }
  if (document.readyState === "complete") setTimeout(notice, 0);
  else window.addEventListener("load", function () { setTimeout(notice, 0); });

  if (!active) return;

  // ---------------------------------------------------------------- state
  var units = C.units || [];
  var FIRST = C.first_step || [];
  var HOVER = C.hover || [];
  var T0 = Date.now();
  var MAX_T = 7200000;
  function now() { return Math.min(Date.now() - T0, MAX_T); }
  var S = {
    active_ms: 0, max_y: 0, doc_h: 0,
    band_ms: units.map(function () { return 0; }),
    cta: [], cta_first_ms: -1, cta_band: -1, checkout: 0,
    aux: (C.aux || []).map(function () { return 0; }),
    anchors_found: 0, fs_ms: -1, fs_kind: -1, fi_ms: -1, fs_mask: 0,
    order: [], exit_band: -1, seen_ms: units.map(function () { return 0; })
  };
  var seq = 0, dirty = true, lastInput = Date.now(), lastTick = Date.now();
  var IDLE_MS = 30000, TICK_MS = 250, SEND_MS = 5000;
  // The store is a single-page app: "Checkout" changes the URL without a page load. Measure
  // the landing page only; once the URL leaves it, stop timing sections and tracing positions
  // (they would belong to a different page), but keep the counts already made.
  var LAND = location.pathname, lastUnits = null;
  function onLanding() { return location.pathname === LAND; }

  function bucket(x) { return Math.max(0, Math.round(x / 32) * 32); }
  function scrollY() { return Math.max(0, Math.round(window.scrollY || window.pageYOffset || 0)); }
  function clampPx(x) { return Math.max(0, Math.min(200000, Math.round(x))); }

  function unitRect(u) {
    if (u.sel) {
      var n = document.querySelector(u.sel);
      if (n) {
        var r = n.getBoundingClientRect();
        var y = window.scrollY || window.pageYOffset || 0;
        return { top: r.top + y, bottom: r.bottom + y, found: true };
      }
    }
    return { top: u.top, bottom: u.bottom, found: false };
  }

  function tick() {
    var t = Date.now(), dt = Math.min(t - lastTick, 2000);
    lastTick = t;
    if (!onLanding()) return;
    var vh = window.innerHeight || 0, y = window.scrollY || window.pageYOffset || 0;
    var de = document.documentElement;
    S.doc_h = Math.max(de ? de.scrollHeight : 0, document.body ? document.body.scrollHeight : 0);
    if (y + vh > S.max_y) { S.max_y = Math.round(y + vh); dirty = true; }
    if (document.visibilityState !== "visible" || t - lastInput > IDLE_MS) return;
    S.active_ms += dt;
    var found = 0;
    for (var i = 0; i < units.length; i++) {
      var r = unitRect(units[i]);
      if (r.found) found |= (1 << i);
      var h = r.bottom - r.top;
      if (h <= 0) continue;
      var vis = Math.min(r.bottom, y + vh) - Math.max(r.top, y);
      if (vis > 0 && vis / Math.min(h, vh) >= 0.5) {
        S.band_ms[i] += dt;
        S.seen_ms[i] += dt;
        // "viewed" = in view for at least 1 s; the order sections were first viewed in
        if (S.seen_ms[i] >= 1000 && S.order.indexOf(i) < 0) S.order.push(i);
      }
    }
    S.exit_band = bandAt(y + vh / 2);  // the section at the middle of the screen
    S.anchors_found |= found;  // sections ever found on the landing page
    dirty = true;
  }

  function bandAt(pageY) {
    for (var i = 0; i < units.length; i++) {
      var r = unitRect(units[i]);
      if (pageY >= r.top && pageY < r.bottom) return i;
    }
    return -1;
  }

  function post(url, body) {
    try {
      if (navigator.sendBeacon && navigator.sendBeacon(url, new Blob([body], { type: "text/plain" }))) return;
    } catch (e) { /* fall through */ }
    try { fetch(url, { method: "POST", body: body, keepalive: true, credentials: "omit" }); } catch (e) { }
  }

  function ids() {
    return { v: 1, vid: C.vid, pv: C.pv, variant: C.variant, forced: !!C.forced, iat: C.iat,
             build: C.build, sig: C.sig };
  }

  function send(final) {
    if (!dirty && !final) return;
    tick();
    seq += 1;
    dirty = false;
    var t = now(), o = ids();
    o.seq = seq; o.t_ms = t; o.active_ms = Math.min(S.active_ms, t);
    o.max_y = Math.min(S.max_y, 200000); o.doc_h = Math.min(S.doc_h, 200000);
    o.vw = bucket(window.innerWidth || 0); o.vh = bucket(window.innerHeight || 0);
    o.band_ms = S.band_ms.map(function (x) { return Math.min(x, t); });
    o.anchors_found = S.anchors_found;
    o.cta = S.cta; o.cta_first_ms = S.cta_first_ms; o.cta_band = S.cta_band;
    o.checkout = S.checkout; o.aux = S.aux; o.final = !!final;
    o.fs_ms = S.fs_ms; o.fs_kind = S.fs_kind; o.fi_ms = S.fi_ms; o.fs_mask = S.fs_mask;
    o.order = S.order.slice(); o.exit_band = S.exit_band;
    post(C.endpoint, JSON.stringify(o));
  }

  // ---------------------------------------------------------------- trace
  var TR = { m: [], s: [], c: [], h: [], vis: [], seq: 0 };
  var lastM = null, lastS = null;        // last absolute sample in the current batch
  var px = -1, py = -1, pTarget = null;  // latest pointer position (page px) and target
  var sampled = { x: -1, y: -1 }, lastMove = 0, sampler = null;
  var hovered = HOVER.map(function () { return -1; });  // enter time, or -1
  var lastScroll = -1, scrollTimer = null;

  function pushM(t, x, y) {
    if (TR.m.length >= 3 * 1150 || !onLanding()) return;
    if (!lastM) TR.m.push(t, x, y); else TR.m.push(t - lastM[0], x - lastM[1], y - lastM[2]);
    lastM = [t, x, y];
  }
  function pushS(t, y) {
    if (TR.s.length >= 2 * 1150 || !onLanding()) return;
    if (!lastS) TR.s.push(t, y); else TR.s.push(t - lastS[0], y - lastS[1]);
    lastS = [t, y];
  }

  function hoverEl(h) {
    var all = document.querySelectorAll(h.sel);
    return all[h.nth || 0] || null;
  }
  function updateHover(target, t) {
    for (var i = 0; i < HOVER.length; i++) {
      var n = target ? hoverEl(HOVER[i]) : null;
      var inside = !!(n && target && n.contains(target));
      if (inside && hovered[i] < 0) hovered[i] = t;
      else if (!inside && hovered[i] >= 0) {
        if (TR.h.length < 100) TR.h.push([hovered[i], t, i]);
        hovered[i] = -1;
      }
    }
  }
  function closeHovers(t) { updateHover(null, t); }

  function sample() {
    var t = Date.now();
    if (px >= 0 && (px !== sampled.x || py !== sampled.y)) {
      pushM(now(), px, py);
      sampled.x = px; sampled.y = py;
    }
    if (t - lastMove > 1000) { clearInterval(sampler); sampler = null; }  // idle: stop sampling
  }

  function onPointerMove(e) {
    px = clampPx(e.pageX); py = clampPx(e.pageY);
    pTarget = e.target;
    lastMove = Date.now();
    updateHover(pTarget, now());
    if (!sampler) { sample(); sampler = setInterval(sample, 33); }
  }
  window.addEventListener("pointermove", onPointerMove, { passive: true, capture: true });
  document.addEventListener("pointerleave", function () { closeHovers(now()); }, true);
  document.documentElement.addEventListener("mouseleave", function () { closeHovers(now()); });

  function recordScroll() {
    scrollTimer = null;
    var y = scrollY();
    if (y !== lastScroll) { pushS(now(), y); lastScroll = y; }
  }
  window.addEventListener("scroll", function () {
    if (!scrollTimer) scrollTimer = setTimeout(recordScroll, 100);  // at most 10 per second
  }, { passive: true });

  function sendTrace(final) {
    var t = now();
    if (final) closeHovers(t);
    if (!TR.m.length && !TR.s.length && !TR.c.length && !TR.h.length && !TR.vis.length && !final) return;
    TR.seq += 1;
    var o = ids();
    o.kind = "trace"; o.seq = TR.seq; o.t_ms = t;
    o.vw = bucket(window.innerWidth || 0); o.vh = bucket(window.innerHeight || 0);
    var de = document.documentElement;
    o.doc_h = Math.min(200000, Math.max(de ? de.scrollHeight : 0, document.body ? document.body.scrollHeight : 0));
    if (onLanding() || !lastUnits) {
      lastUnits = units.map(function (u) {
        var r = unitRect(u);
        return r.found ? [clampPx(r.top), clampPx(r.bottom)] : [-1, -1];
      });
    }
    o.units = lastUnits;
    o.m = TR.m; o.s = TR.s; o.c = TR.c; o.h = TR.h; o.vis = TR.vis; o.final = !!final;
    TR.m = []; TR.s = []; TR.c = []; TR.h = []; TR.vis = [];
    lastM = null; lastS = null;
    post(C.trace_endpoint || "/_t/x", JSON.stringify(o));
  }

  // ---------------------------------------------------------------- labels
  var INTERACTIVE = "a,button,select,input,textarea,summary,label,[role=button]";
  function clean(s) { return (s || "").replace(/\s+/g, " ").trim().slice(0, 40); }
  function labelFor(t) {
    var n = t.closest ? t.closest(INTERACTIVE) : null;
    if (!n) return (t.tagName || "").toLowerCase().slice(0, 20);
    var tag = n.tagName.toLowerCase(), text = "";
    if (tag === "select" || tag === "input" || tag === "textarea") {
      // the field's label, never its value
      var lab = n.id ? document.querySelector('label[for="' + (window.CSS && CSS.escape ? CSS.escape(n.id) : n.id) + '"]') : null;
      text = clean(n.getAttribute("aria-label") || (lab && lab.textContent) || n.getAttribute("name") || "");
    } else {
      text = clean(n.getAttribute("aria-label") || n.textContent);
    }
    var card = n.closest && n.closest(".card");
    var h3 = card && card.querySelector("h3");
    var where = h3 ? clean(h3.textContent) + " > " : "";
    return (where + tag + ":" + text).slice(0, 60);
  }
  function firstStepOf(t) {
    if (!t.closest) return -1;
    for (var i = 0; i < FIRST.length; i++) if (FIRST[i].sel && t.closest(FIRST[i].sel)) return i;
    return -1;
  }

  // ---------------------------------------------------------------- input
  function onInput() { lastInput = Date.now(); }
  ["scroll", "wheel", "touchstart", "pointerdown", "mousemove", "keydown"].forEach(function (t) {
    window.addEventListener(t, onInput, { passive: true, capture: true });
  });
  // first interaction: a deliberate act (scroll, click/tap, key), not a pointer drifting in
  ["scroll", "wheel", "pointerdown", "keydown", "touchstart"].forEach(function (t) {
    window.addEventListener(t, function () {
      if (S.fi_ms < 0) { S.fi_ms = now(); dirty = true; }
    }, { passive: true, capture: true });
  });

  function firstStep(t, kind) {
    if (kind < 0) return false;
    var bit = 1 << kind, changed = !(S.fs_mask & bit);
    S.fs_mask |= bit;
    if (S.fs_ms < 0) { S.fs_ms = t; S.fs_kind = kind; }
    if (changed) dirty = true;
    return changed;
  }

  function matchCta(t) {
    if (!C.cta || !C.cta.sel || !t.closest) return -1;
    var n = t.closest(C.cta.sel);
    if (!n) return -1;
    var want = (C.cta.text || "").toLowerCase();
    if (want && (n.textContent || "").trim().toLowerCase().indexOf(want) !== 0) return -1;
    var all = document.querySelectorAll(C.cta.sel), k = 0;
    for (var i = 0; i < all.length; i++) {
      if (want && (all[i].textContent || "").trim().toLowerCase().indexOf(want) !== 0) continue;
      if (all[i] === n) return k;
      k++;
    }
    return -1;
  }

  document.addEventListener("click", function (e) {
    var t = e.target;
    if (!t || !t.closest || t.closest("[data-adtest-ignore]") || t.closest("#adtest-notice")) return;
    if (!onLanding()) return;  // clicks on the store's checkout page aren't landing-page clicks
    var tm = now(), hit = false;
    var x = clampPx(e.pageX), y = clampPx(e.pageY);
    var fs = firstStepOf(t);
    var ptype = e.pointerType === "touch" ? 1 : (e.pointerType === "pen" ? 2 : 0);
    if (TR.c.length < 50) TR.c.push([tm, x, y, bandAt(e.pageY), fs, ptype, labelFor(t)]);
    if (firstStep(tm, fs)) hit = true;
    var ci = matchCta(t);
    if (ci >= 0 && ci < Math.min(8, C.cta.max || 8)) {
      while (S.cta.length <= ci) S.cta.push(0);
      if (S.cta[ci] < 1000) S.cta[ci] += 1;
      if (S.cta_first_ms < 0) { S.cta_first_ms = tm; S.cta_band = bandAt(e.pageY); }
      hit = true;
    }
    if (C.checkout && C.checkout.sel && t.closest(C.checkout.sel) && S.checkout < 1000) {
      S.checkout += 1; hit = true;
    }
    (C.aux || []).forEach(function (a, i) {
      if (a.sel && t.closest(a.sel) && S.aux[i] < 1000) { S.aux[i] += 1; hit = true; }
    });
    if (hit) { dirty = true; send(false); sendTrace(false); }
  }, true);
  // choosing a colour or quantity by keyboard also counts as the first step (the value is never read)
  document.addEventListener("change", function (e) {
    var t = e.target;
    if (t && t.closest && firstStep(now(), firstStepOf(t))) send(false);
  }, true);

  document.addEventListener("visibilitychange", function () {
    var hidden = document.visibilityState === "hidden";
    if (TR.vis.length < 50) TR.vis.push([now(), hidden ? 0 : 1]);
    if (hidden) { send(true); sendTrace(true); flushReplay(true); }
  });
  window.addEventListener("pagehide", function () { send(true); sendTrace(true); flushReplay(true); });

  // ---------------------------------------------------------------- meta (once)
  function sendMeta() {
    var q = new URLSearchParams(location.search), o = ids(), nav = [-1, -1, -1];
    o.kind = "meta";
    o.utm = {};
    ["source", "medium", "campaign", "content", "term"].forEach(function (k) {
      o.utm[k] = (q.get("utm_" + k) || "").replace(/[^\x20-\x7e]/g, "").slice(0, 100);
    });
    o.click_id = !!(q.get("gclid") || q.get("fbclid") || q.get("msclkid") || q.get("ttclid"));
    var ref = "";
    try {
      var r = document.referrer ? new URL(document.referrer) : null;
      if (r && r.host !== location.host) ref = r.host.toLowerCase().replace(/[^a-z0-9.:-]/g, "").slice(0, 100);
    } catch (e) { }
    o.ref_host = ref;
    o.screen_w = bucket((window.screen && screen.width) || 0);
    o.screen_h = bucket((window.screen && screen.height) || 0);
    try {
      var n = performance.getEntriesByType("navigation")[0];
      if (n) {
        var f = function (x) { return x > 0 ? Math.min(600000, Math.round(x)) : -1; };
        nav = [f(n.responseStart), f(n.domContentLoadedEventEnd), f(n.loadEventEnd)];
      }
    } catch (e) { }
    o.nav = nav;
    post(C.meta_endpoint || "/_t/m", JSON.stringify(o));
  }
  if (document.readyState === "complete") setTimeout(sendMeta, 300);
  else window.addEventListener("load", function () { setTimeout(sendMeta, 300); });

  // ---------------------------------------------------------------- replay (rrweb)
  var RR = { buf: [], seq: 0, bytes: 0, max: C.replay_max_bytes || 4194304, stop: null, busy: false };
  function gzip(text) {
    if (!window.CompressionStream) return Promise.resolve(null);
    var cs = new CompressionStream("gzip");
    var out = new Blob([text]).stream().pipeThrough(cs);
    return new Response(out).arrayBuffer();
  }
  function flushReplay(final) {
    if (!RR.buf.length || RR.bytes >= RR.max) return;
    var batch = RR.buf; RR.buf = [];
    RR.seq += 1;
    var h = ids();
    h.kind = "rr"; h.seq = RR.seq; h.t_ms = now();
    var text = JSON.stringify(batch);
    function ship(body, enc) {
      h.enc = enc;
      var blob = new Blob([JSON.stringify(h) + "\n", body]);
      if (blob.size > 512 * 1024) return;  // one oversized batch (a huge snapshot): skip it
      RR.bytes += blob.size;
      if (RR.bytes >= RR.max && RR.stop) { RR.stop(); RR.stop = null; }  // per-session cap
      if (final && navigator.sendBeacon && navigator.sendBeacon(C.replay_endpoint || "/_t/r", blob)) return;
      try { fetch(C.replay_endpoint || "/_t/r", { method: "POST", body: blob, keepalive: blob.size < 60000, credentials: "omit" }); } catch (e) { }
    }
    if (final) { ship(text, "json"); return; }  // the page is going away: no time to compress
    gzip(text).then(function (gz) { ship(gz || text, gz ? "gzip" : "json"); },
                    function () { ship(text, "json"); });
  }
  try {
    if (window.rrweb && rrweb.record) {
      RR.stop = rrweb.record({
        emit: function (e) {
          // the recording's page address keeps only the path and utm_* tags (no ad click ids)
          if (e && e.type === 4 && e.data && e.data.href) {
            try {
              var u = new URL(e.data.href), keep = new URLSearchParams();
              u.searchParams.forEach(function (v, k) { if (/^utm_|^v$/.test(k)) keep.set(k, v); });
              e.data.href = u.origin + u.pathname + (keep.toString() ? "?" + keep.toString() : "");
            } catch (err) { e.data.href = location.origin + location.pathname; }
          }
          RR.buf.push(e);
          if (RR.buf.length >= 300) flushReplay(false);
        },
        maskAllInputs: true,           // form fields are recorded as *** (never their values)
        recordCanvas: false, collectFonts: false, inlineImages: false,
        sampling: { mousemove: 50, scroll: 150, input: "last" },
        blockSelector: "#adtest-notice"
      });
    }
  } catch (e) { RR.stop = null; }

  setInterval(tick, TICK_MS);
  setInterval(function () { send(false); }, SEND_MS);
  setInterval(function () { sendTrace(false); }, 2000);
  setInterval(function () { flushReplay(false); }, 5000);
  pushS(0, scrollY()); lastScroll = scrollY();
  tick();
  }
})();
