/* Ad test logger. Pseudonymous (a random id), first-party, no fingerprinting.
 *
 * What it sends (only to this site's own /_t/e): the server-issued random visitor id
 * and page-view id, the variant, active time, time each page section was in view,
 * the deepest scroll position, the page height, the window size rounded to 32 px,
 * and counts of "Add to cart" / "Checkout" / a few in-page link clicks.
 * What it never sends: text you type, form values, your cart, the URL or referrer,
 * your user agent, screen, fonts, time zone, or anything else about your device.
 * It sends nothing when the browser signals Global Privacy Control or Do Not Track,
 * or when the browser is automated (navigator.webdriver).
 * It also shows a small visible notice saying so.
 */
(function () {
  "use strict";
  var el = document.getElementById("adtest-config");
  if (!el) return;
  var C;
  try { C = JSON.parse(el.textContent || "{}"); } catch (e) { return; }

  var optedOut = navigator.globalPrivacyControl === true || navigator.doNotTrack === "1" ||
    window.doNotTrack === "1";
  var automated = navigator.webdriver === true;
  var active = !!C.collect && !optedOut && !automated;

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
      ? "Design study: this page records scroll and clicks under a random ID. No name, email or IP address is stored. "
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
  var T0 = Date.now();
  var S = {
    active_ms: 0, max_y: 0, doc_h: 0,
    band_ms: units.map(function () { return 0; }),
    cta: [], cta_first_ms: -1, cta_band: -1, checkout: 0,
    aux: (C.aux || []).map(function () { return 0; }),
    anchors_found: 0
  };
  var seq = 0, dirty = true, lastInput = Date.now(), lastTick = Date.now();
  var IDLE_MS = 30000, TICK_MS = 250, SEND_MS = 5000;

  function bucket(x) { return Math.max(0, Math.round(x / 32) * 32); }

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
    var now = Date.now(), dt = Math.min(now - lastTick, 2000);
    lastTick = now;
    var vh = window.innerHeight || 0, y = window.scrollY || window.pageYOffset || 0;
    var de = document.documentElement;
    S.doc_h = Math.max(de ? de.scrollHeight : 0, document.body ? document.body.scrollHeight : 0);
    if (y + vh > S.max_y) { S.max_y = Math.round(y + vh); dirty = true; }
    if (document.visibilityState !== "visible" || now - lastInput > IDLE_MS) return;
    S.active_ms += dt;
    var found = 0;
    for (var i = 0; i < units.length; i++) {
      var r = unitRect(units[i]);
      if (r.found) found |= (1 << i);
      var h = r.bottom - r.top;
      if (h <= 0) continue;
      var vis = Math.min(r.bottom, y + vh) - Math.max(r.top, y);
      if (vis > 0 && vis / Math.min(h, vh) >= 0.5) S.band_ms[i] += dt;
    }
    S.anchors_found = found;
    dirty = true;
  }

  function bandAt(pageY) {
    for (var i = 0; i < units.length; i++) {
      var r = unitRect(units[i]);
      if (pageY >= r.top && pageY < r.bottom) return i;
    }
    return -1;
  }

  function payload(final) {
    var now = Date.now();
    return JSON.stringify({
      v: 1, vid: C.vid, pv: C.pv, variant: C.variant, forced: !!C.forced, iat: C.iat,
      build: C.build, sig: C.sig, seq: seq,
      t_ms: Math.min(now - T0, 7200000), active_ms: Math.min(S.active_ms, now - T0, 7200000),
      max_y: Math.min(S.max_y, 200000), doc_h: Math.min(S.doc_h, 200000),
      vw: bucket(window.innerWidth || 0), vh: bucket(window.innerHeight || 0),
      band_ms: S.band_ms.map(function (x) { return Math.min(x, now - T0, 7200000); }),
      anchors_found: S.anchors_found,
      cta: S.cta, cta_first_ms: S.cta_first_ms, cta_band: S.cta_band,
      checkout: S.checkout, aux: S.aux, final: !!final
    });
  }

  function send(final) {
    if (!dirty && !final) return;
    tick();
    seq += 1;
    dirty = false;
    var body = payload(final);
    try {
      if (navigator.sendBeacon && navigator.sendBeacon(C.endpoint, new Blob([body], { type: "text/plain" }))) return;
    } catch (e) { /* fall through */ }
    try { fetch(C.endpoint, { method: "POST", body: body, keepalive: true, credentials: "omit" }); } catch (e) { }
  }

  function onInput() { lastInput = Date.now(); }
  ["scroll", "wheel", "touchstart", "pointerdown", "mousemove", "keydown"].forEach(function (t) {
    window.addEventListener(t, onInput, { passive: true, capture: true });
  });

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
    var hit = false;
    var ci = matchCta(t);
    if (ci >= 0 && ci < Math.min(8, C.cta.max || 8)) {
      while (S.cta.length <= ci) S.cta.push(0);
      if (S.cta[ci] < 1000) S.cta[ci] += 1;
      if (S.cta_first_ms < 0) {
        S.cta_first_ms = Math.min(Date.now() - T0, 7200000);
        S.cta_band = bandAt(e.pageY);
      }
      hit = true;
    }
    if (C.checkout && C.checkout.sel && t.closest(C.checkout.sel) && S.checkout < 1000) {
      S.checkout += 1; hit = true;
    }
    (C.aux || []).forEach(function (a, i) {
      if (a.sel && t.closest(a.sel) && S.aux[i] < 1000) { S.aux[i] += 1; hit = true; }
    });
    if (hit) { dirty = true; send(false); }
  }, true);

  setInterval(tick, TICK_MS);
  setInterval(function () { send(false); }, SEND_MS);
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "hidden") send(true);
  });
  window.addEventListener("pagehide", function () { send(true); });
  tick();
})();
