"""The ad test's report page: predicted vs real, per visitor and in aggregate.

Written by ``adtest.analyze`` (or ``python -m adtest.report``) into ``adtest/data/report/``:

- **Predicted vs real:** for A and B side by side, Foveacast's predicted gaze (the scan's
  full-page overlay) next to where real visitors' pointers spent time on the same
  screenshot (desktop-width visitors only), and per section the predicted gaze share
  against the observed share of time on screen.
- **Sessions:** every included visitor's timeline, replayable: their pointer path, scroll
  window, clicks (with labels) and hovers drawn over their variant's screenshot next to the
  predicted gaze, plus the rrweb session recording (inputs masked) when there is one.
- **Funnel and numbers:** the funnel and session analytics from the analysis.

Pointer and scroll positions are mapped onto the scan's 1280 px screenshot section by
section: each visitor's own section boundaries (logged with every trace batch) are matched
to the scan's, so a visitor's position inside "packs" lands inside "packs" on the
screenshot even if their layout was taller or shorter. Phones lay the page out differently,
so their x positions are only approximate and they are left out of the aggregate heatmap.

Open it with a local web server (the replays load the page's styles and images from the
copy of the site in the report folder):

    .venv/bin/python -m http.server -d adtest/data/report 8000   # then http://localhost:8000
"""

from __future__ import annotations

import gzip
import json
import shutil
from pathlib import Path

from adtest.common import png_size

ROOT = Path(__file__).resolve().parent
MARK = ".adtest-report"
CELL = 16          # heatmap cell, screenshot px
MAX_POINTS = 6000  # per session, after mapping


def _decode(flat: list[int], width: int) -> list[list[int]]:
    out, cur = [], None
    for i in range(0, len(flat), width):
        row = flat[i:i + width]
        cur = row[:] if cur is None else [c + d for c, d in zip(cur, row)]
        out.append(cur[:])
    return out


def _mapper(visitor_units: list[list[int]] | None, scan_units: list[dict], x_scale: float):
    """(x, y) in the visitor's page -> (x, y) on the scan screenshot, piecewise by section."""
    anchors = [(0.0, 0.0)]
    if visitor_units:
        for (t, b), u in zip(visitor_units, scan_units):
            if t >= 0 and b > t:
                anchors += [(float(t), float(u["top_px"])), (float(b), float(u["bottom_px"]))]
    anchors.sort()
    mono = [anchors[0]]
    for a in anchors[1:]:
        if a[0] > mono[-1][0] and a[1] >= mono[-1][1]:
            mono.append(a)

    def f(x: float, y: float) -> tuple[int, int]:
        for (y0, s0), (y1, s1) in zip(mono, mono[1:]):
            if y <= y1:
                return round(x * x_scale), round(s0 + (y - y0) * (s1 - s0) / (y1 - y0))
        y0, s0 = mono[-1]
        return round(x * x_scale), round(s0 + (y - y0))
    return f


def _session(ev: dict, traces: list[dict], meta: dict | None, pred: dict, shot_w: int, rr: bool) -> dict:
    v = ev["variant"]
    scan_units = pred["predictions"]["per_variant"][v]["units"]
    kinds = [f["name"] for f in pred["logger"].get("first_step", [])]
    hover_names = [h["name"] for h in pred["logger"].get("hover", [])]
    units = [u["name"] for u in pred["units"]]
    vw = ev.get("vw") or 1280
    pointer, scroll, clicks, hovers, vis = [], [], [], [], []
    for t in traces:
        f = _mapper(t["units"], scan_units, shot_w / max(vw, 320))
        for tm, x, y in _decode(t["m"], 3):
            pointer.append([tm, *f(x, y)])
        for tm, y in _decode(t["s"], 2):
            scroll.append([tm, f(0, y)[1], f(0, y + (t.get("vh") or ev.get("vh") or 800))[1]])
        for c in t["c"]:
            clicks.append([c[0], *f(c[1], c[2]), c[6], kinds[c[4]] if c[4] >= 0 else None])
        hovers += [[h[0], h[1], hover_names[h[2]]] for h in t["h"]]
        vis += t["vis"]
    if len(pointer) > MAX_POINTS:
        step = len(pointer) / MAX_POINTS
        pointer = [pointer[int(i * step)] for i in range(MAX_POINTS)]
    m = meta or {}
    return {"pv": ev["pv"], "variant": v, "vw": vw, "vh": ev.get("vh"), "mobile": vw < 1024,
            "device": m.get("device"), "browser": m.get("browser"), "utm_source": (m.get("utm") or {}).get("source"),
            "ref_host": m.get("ref_host"), "returning": m.get("returning"),
            "t_ms": ev["t_ms"], "active_ms": ev["active_ms"],
            "first_step": kinds[ev["fs_kind"]] if ev.get("fs_kind", -1) >= 0 else None, "fs_ms": ev.get("fs_ms"),
            "add_to_cart": sum(ev["cta"]) > 0, "order": [units[i] for i in ev.get("order", [])],
            "exit": units[ev["exit_band"]] if ev.get("exit_band", -1) >= 0 else None,
            "band_ms": ev["band_ms"], "pointer": pointer, "scroll": scroll, "clicks": clicks,
            "hovers": sorted(hovers), "vis": vis, "rr": rr}


def _heat(sessions: list[dict], w: int, h: int) -> list[list[float]]:
    """Pointer dwell per CELL x CELL cell (time until the next sample, capped at 1 s),
    desktop-width sessions only; returned sparse and scaled to max 1."""
    grid: dict[tuple[int, int], float] = {}
    for s in sessions:
        if s["mobile"]:
            continue
        pts = s["pointer"]
        for (t0, x, y), nxt in zip(pts, pts[1:] + [None]):
            dt = min(1000, (nxt[0] - t0) if nxt else 200)
            if 0 <= x < w and 0 <= y < h:
                k = (x // CELL, y // CELL)
                grid[k] = grid.get(k, 0.0) + max(dt, 1)
    top = max(grid.values(), default=1.0)
    return [[cx, cy, round(val / top, 4)] for (cx, cy), val in grid.items()]


def _sections(pred: dict, groups: dict, res: dict) -> dict:
    """Per variant and section: predicted gaze share (7 s) vs observed share of time on screen."""
    pw = pred["predictions"]["primary_window"]
    out = {}
    for v in ("a", "b"):
        units = pred["predictions"]["per_variant"][v]["units"]
        g = [u["gaze_mean"][pw] or 0 for u in units]
        gs = sum(g) or 1
        evs = [ev for ev in groups.get(v, []) if sum(ev["band_ms"])]
        obs = [0.0] * len(units)
        for ev in evs:
            tot = sum(ev["band_ms"])
            for i, x in enumerate(ev["band_ms"]):
                obs[i] += x / tot / len(evs)
        out[v] = [{"unit": u["name"], "predicted_share": round(gi / gs, 4),
                   "observed_share": round(o, 4) if evs else None} for u, gi, o in zip(units, g, obs)]
    return out


def build(pred: dict, events: list[dict], groups: dict[str, list[dict]], res: dict, *, rr_dir: Path,
          site_dir: Path, out: Path) -> Path:
    from adtest.analyze import side_records

    out = Path(out)
    if out.exists():
        if not (out / MARK).exists():
            raise SystemExit(f"{out} exists and is not an adtest report folder; refusing to overwrite it")
        shutil.rmtree(out)
    (out / "img").mkdir(parents=True)
    (out / MARK).write_text("generated by adtest.report\n")
    shutil.copytree(ROOT / "report_assets", out / "lib")
    # a copy of the served site, so replays can load the page's styles and images offline
    site_dir = Path(site_dir)
    if (site_dir / "_m").exists():
        shutil.copytree(site_dir / "_m", out / "site" / "_m")
    for v in ("a", "b"):
        if (site_dir / v / f"_{v}").exists():
            shutil.copytree(site_dir / v / f"_{v}", out / "site" / f"_{v}")
    shots = {}
    for v in ("a", "b"):
        scan_dir = Path(pred["inputs"][f"scan_{v}"]["path"]).parent
        shutil.copy(scan_dir / "screenshot.png", out / "img" / f"{v}_screenshot.png")
        if (scan_dir / "fullpage_overlay_3s.png").exists():
            shutil.copy(scan_dir / "fullpage_overlay_3s.png", out / "img" / f"{v}_predicted_3s.png")
        shots[v] = png_size(out / "img" / f"{v}_screenshot.png")
    extra = side_records(events, pred)
    sessions = []
    (out / "rr").mkdir()
    for v in ("a", "b"):
        for ev in sorted(groups.get(v, []), key=lambda e: e["iat"]):
            pv = ev["pv"]
            batches = sorted((Path(rr_dir) / pv).glob("*.json.gz")) if (Path(rr_dir) / pv).exists() else []
            rr_events = []
            for b in batches:
                try:
                    rr_events += json.loads(gzip.decompress(b.read_bytes()))
                except (OSError, ValueError):
                    continue
            if rr_events:
                rr_events.sort(key=lambda e: e.get("timestamp", 0))
                blob = json.dumps(rr_events, separators=(",", ":")).replace("</", "<\\/")
                (out / "rr" / f"{pv}.js").write_text(f"window.RR=window.RR||{{}};RR[{json.dumps(pv)}]={blob};\n")
            sessions.append(_session(ev, extra["traces"].get(pv, []), extra["meta"].get(pv), pred,
                                     shots[v][0], bool(rr_events)))
    heat = {v: _heat([s for s in sessions if s["variant"] == v], *shots[v]) for v in ("a", "b")}
    keep = ("P1_first_step", "S1_time_to_first_step", "S2_dwell_follows_gaze", "S3_add_to_cart", "funnel",
            "analytics", "claims", "flow")
    data = {"created_from": pred["inputs"]["site_build_id"], "cell": CELL, "shots": shots,
            "variants": {v: {"name": pred["study"]["variants"][v]["name"],
                             "edits": pred["study"]["variants"][v]["edits"]} for v in ("a", "b")},
            "sections": _sections(pred, groups, res), "heat": heat, "sessions": sessions,
            "results": {k: res[k] for k in keep if k in res}}
    (out / "data.js").write_text("window.REPORT=" + json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
                                 + ";\n")
    (out / "index.html").write_text(PAGE)
    return out / "index.html"


PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Ad test: predicted vs real</title>
<link rel="stylesheet" href="lib/rrweb-player-2.4.0.min.css">
<style>
 body{font:14px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;margin:0;color:#1d1d1f;background:#fafafa}
 header{padding:14px 20px;background:#fff;border-bottom:1px solid #ddd}
 h1{font-size:18px;margin:0 0 6px} h2{font-size:15px;margin:18px 0 8px}
 nav button{border:1px solid #bbb;background:#fff;padding:5px 12px;border-radius:5px;margin-right:6px;cursor:pointer}
 nav button.on{background:#1d1d1f;color:#fff;border-color:#1d1d1f}
 main{padding:16px 20px} .tab{display:none} .tab.on{display:block}
 .cols{display:flex;gap:28px;flex-wrap:wrap} .col{flex:1;min-width:560px}
 .pair{display:flex;gap:8px} .pair figure{margin:0} figcaption{font-size:12px;color:#555;margin:4px 0}
 .stack{position:relative} .stack canvas{position:absolute;left:0;top:0}
 table{border-collapse:collapse;font-size:13px} td,th{border-bottom:1px solid #e3e3e3;padding:4px 8px;text-align:left}
 tr.sel{background:#fff4c2} tbody tr{cursor:pointer}
 .bar{height:8px;display:inline-block;vertical-align:middle}
 .note{color:#666;font-size:12px;max-width:900px} .log{font:12px ui-monospace,monospace;max-height:320px;overflow:auto;background:#fff;border:1px solid #ddd;padding:6px}
 .ctl button{margin-right:4px} .muted{color:#888}
 pre{background:#fff;border:1px solid #ddd;padding:8px;overflow:auto;max-height:520px;font-size:12px}
</style></head><body>
<header><h1>Ad test: predicted vs real visitors</h1>
<div class="note" id="claims"></div>
<nav><button data-t="pvr" class="on">Predicted vs real</button><button data-t="ses">Sessions</button><button data-t="num">Funnel and numbers</button></nav></header>
<main>
<section class="tab on" id="pvr">
 <p class="note">Left of each pair: Foveacast's predicted gaze (the scan's 3 s overlay). Right: where real visitors' mouse pointers spent time on the same screenshot (desktop-width visitors; pointer time is not gaze). Below: each section's share of predicted gaze (7 s) against its share of real time on screen.</p>
 <div class="cols" id="pvrcols"></div>
</section>
<section class="tab" id="ses">
 <div class="cols">
  <div style="flex:0 0 420px"><h2>Visitors</h2><div style="max-height:640px;overflow:auto"><table id="slist"><thead><tr><th>#</th><th>var</th><th>device</th><th>secs</th><th>first step</th><th>cart</th><th>replay</th></tr></thead><tbody></tbody></table></div></div>
  <div style="flex:1;min-width:640px">
   <h2 id="stitle">Pick a visitor</h2>
   <div class="ctl"><button id="play">Play</button><button data-sp="1">1x</button><button data-sp="4">4x</button><button data-sp="16">16x</button>
    <input type="range" id="scrub" min="0" max="1000" value="0" style="width:340px;vertical-align:middle"> <span id="clock" class="muted"></span></div>
   <div class="pair" style="margin-top:8px">
    <figure><figcaption>Their pointer (trail), screen (box) and clicks (dots) on the scan screenshot</figcaption><div class="stack" id="tl"></div></figure>
    <figure><figcaption>Predicted gaze for the same page</figcaption><div class="stack" id="tlp"></div></figure>
   </div>
   <h2>Session replay (rrweb, form fields masked)</h2><div id="rr" class="muted">No recording for this visitor.</div>
   <h2>Events</h2><div class="log" id="elog"></div>
  </div>
 </div>
</section>
<section class="tab" id="num"><div id="nums"></div></section>
</main>
<script src="data.js"></script>
<script src="lib/rrweb-player-2.4.0.min.js"></script>
<script>
(function(){
"use strict";
var R = window.REPORT, W = 300;
document.querySelectorAll("nav button").forEach(function(b){b.onclick=function(){
  document.querySelectorAll("nav button").forEach(function(x){x.classList.toggle("on",x===b)});
  document.querySelectorAll(".tab").forEach(function(t){t.classList.toggle("on",t.id===b.dataset.t)});}});
document.getElementById("claims").textContent = (R.results.claims||[]).slice(0,3).join("  ");
function el(t,a,txt){var e=document.createElement(t);for(var k in (a||{}))e.setAttribute(k,a[k]);if(txt!=null)e.textContent=txt;return e;}
function heatColor(v){var a=Math.min(1,v*1.4);return "rgba("+Math.round(255)+","+Math.round(200-160*v)+","+Math.round(40)+","+(0.15+0.75*a)+")";}

// ---------------- predicted vs real
var cols = document.getElementById("pvrcols");
["a","b"].forEach(function(v){
  var sh=R.shots[v], sc=W/sh[0], H=Math.round(sh[1]*sc);
  var col=el("div",{"class":"col"}); col.appendChild(el("h2",null,v.toUpperCase()+": "+R.variants[v].name+" ("+R.sessions.filter(function(s){return s.variant===v}).length+" visitors)"));
  if (R.variants[v].edits.length) col.appendChild(el("div",{"class":"note"},"Edit: “"+R.variants[v].edits[0].find+"” → “"+R.variants[v].edits[0].replace+"”"));
  var pair=el("div",{"class":"pair"});
  var f1=el("figure"); f1.appendChild(el("figcaption",null,"Predicted gaze (Foveacast)")); var i1=el("img",{src:"img/"+v+"_predicted_3s.png",width:W}); f1.appendChild(i1);
  var f2=el("figure"); f2.appendChild(el("figcaption",null,"Real pointer time")); var st=el("div",{"class":"stack"});
  var i2=el("img",{src:"img/"+v+"_screenshot.png",width:W}); var cv=el("canvas",{width:W,height:H}); st.appendChild(i2); st.appendChild(cv); f2.appendChild(st);
  pair.appendChild(f1); pair.appendChild(f2); col.appendChild(pair);
  var ctx=cv.getContext("2d"); ctx.filter="blur(6px)"; var c=R.cell*sc;
  (R.heat[v]||[]).forEach(function(p){ctx.fillStyle=heatColor(p[2]);ctx.fillRect(p[0]*c,p[1]*c,c+1,c+1);});
  var t=el("table"); t.innerHTML="<tr><th>section</th><th>predicted gaze share</th><th>real time share</th></tr>";
  R.sections[v].forEach(function(s){var tr=el("tr");tr.appendChild(el("td",null,s.unit));
    var a=el("td"); a.appendChild(el("span",{"class":"bar",style:"background:#e8452c;width:"+Math.round(200*s.predicted_share)+"px"})); a.appendChild(document.createTextNode(" "+(100*s.predicted_share).toFixed(0)+"%"));
    var b=el("td"); if(s.observed_share==null)b.textContent="n/a"; else {b.appendChild(el("span",{"class":"bar",style:"background:#2c6be8;width:"+Math.round(200*s.observed_share)+"px"}));b.appendChild(document.createTextNode(" "+(100*s.observed_share).toFixed(0)+"%"));}
    tr.appendChild(a);tr.appendChild(b);t.appendChild(tr);});
  col.appendChild(el("h2",null,"Sections")); col.appendChild(t); cols.appendChild(col);
});

// ---------------- sessions
var tb=document.querySelector("#slist tbody"), cur=null, t0=0, playing=false, speed=4, last=0, player=null;
R.sessions.forEach(function(s,i){var tr=el("tr");[i+1,s.variant.toUpperCase(),(s.device||"?")+(s.mobile?" (narrow)":""),(s.t_ms/1000).toFixed(0),s.first_step||"",s.add_to_cart?"yes":"",s.rr?"yes":""].forEach(function(x){tr.appendChild(el("td",null,x));});
  tr.onclick=function(){document.querySelectorAll("#slist tr").forEach(function(r){r.classList.remove("sel")});tr.classList.add("sel");pick(s);}; tb.appendChild(tr);});
var TW=320, tl=document.getElementById("tl"), tlp=document.getElementById("tlp");
function canvasOver(box,src,sh){box.innerHTML="";var sc=TW/sh[0];var im=el("img",{src:src,width:TW});var cv=el("canvas",{width:TW,height:Math.round(sh[1]*sc)});box.appendChild(im);box.appendChild(cv);return {cv:cv,sc:sc};}
var A=null,B=null;
function pick(s){
  cur=s; t0=0; playing=false; document.getElementById("play").textContent="Play";
  document.getElementById("stitle").textContent="Visitor "+(R.sessions.indexOf(s)+1)+" · "+s.variant.toUpperCase()+" · "+(s.device||"?")+" · "+(s.utm_source||"no utm")+(s.ref_host?" from "+s.ref_host:"")+(s.returning?" · returning":"");
  var sh=R.shots[s.variant]; A=canvasOver(tl,"img/"+s.variant+"_screenshot.png",sh); B=canvasOver(tlp,"img/"+s.variant+"_predicted_3s.png",sh);
  var log=document.getElementById("elog"); log.innerHTML="";
  var evs=[]; s.clicks.forEach(function(c){evs.push([c[0],"click "+c[3]+(c[4]?"  [first-step kind: "+c[4]+"]":"")]);});
  s.hovers.forEach(function(h){evs.push([h[0],"hover "+h[2]+" for "+(h[1]-h[0])+" ms"]);});
  s.vis.forEach(function(v){evs.push([v[0],v[1]?"tab shown":"tab hidden"]);});
  if(s.fs_ms>=0&&s.first_step)evs.push([s.fs_ms,"FIRST STEP: "+s.first_step]);
  evs.sort(function(a,b){return a[0]-b[0]}).forEach(function(e){log.appendChild(el("div",null,(e[0]/1000).toFixed(1)+" s  "+e[1]));});
  log.appendChild(el("div",{"class":"muted"},"sections viewed in order: "+s.order.join(" > ")+"; left from: "+(s.exit||"?")));
  var rr=document.getElementById("rr"); rr.innerHTML=""; player=null;
  if(s.rr){rr.textContent="Loading recording…";var sc=el("script",{src:"rr/"+s.pv+".js"});sc.onload=function(){mountReplay(s)};document.body.appendChild(sc);} else rr.textContent="No recording for this visitor.";
  draw();
}
function mountReplay(s){
  var rr=document.getElementById("rr"); rr.innerHTML="";
  var evs=(window.RR||{})[s.pv]; if(!evs||!evs.length){rr.textContent="Recording empty.";return;}
  var meta=evs.find(function(e){return e.type===4&&e.data&&e.data.href});
  var text=JSON.stringify(evs);
  if(meta){try{var o=new URL(meta.data.href).origin;var base=new URL("site",location.href).href.replace(/\/$/,"");text=text.split(o).join(base);}catch(e){}}
  var P=window.rrwebPlayer&&(window.rrwebPlayer.default||window.rrwebPlayer);
  if(!P){rr.textContent="rrweb-player did not load.";return;}
  player=new P({target:rr,props:{events:JSON.parse(text),width:640,height:400,autoPlay:false,showController:true}});
}
function draw(){
  if(!cur||!A)return; var s=cur, sc=A.sc, c=A.cv.getContext("2d"), c2=B.cv.getContext("2d");
  c.clearRect(0,0,A.cv.width,A.cv.height); c2.clearRect(0,0,B.cv.width,B.cv.height);
  var sv=null; s.scroll.forEach(function(p){if(p[0]<=t0)sv=p;});
  [c,c2].forEach(function(x){if(sv){x.strokeStyle="rgba(30,90,220,.9)";x.lineWidth=2;x.strokeRect(1,sv[1]*sc,TW-2,(sv[2]-sv[1])*sc);}});
  c.strokeStyle="rgba(232,69,44,.85)"; c.lineWidth=1.5; c.beginPath(); var started=false, lp=null;
  s.pointer.forEach(function(p){if(p[0]>t0||p[0]<t0-8000)return; if(!started){c.moveTo(p[1]*sc,p[2]*sc);started=true;} else c.lineTo(p[1]*sc,p[2]*sc); lp=p;}); c.stroke();
  if(lp){[c,c2].forEach(function(x){x.fillStyle="#e8452c";x.beginPath();x.arc(lp[1]*sc,lp[2]*sc,4,0,7);x.fill();});}
  s.clicks.forEach(function(k){if(k[0]>t0)return;[c,c2].forEach(function(x){x.fillStyle=k[4]?"#0a8f3c":"#222";x.beginPath();x.arc(k[1]*sc,k[2]*sc,5,0,7);x.fill();});});
  document.getElementById("clock").textContent=(t0/1000).toFixed(1)+" / "+(s.t_ms/1000).toFixed(1)+" s";
  document.getElementById("scrub").value=Math.round(1000*t0/Math.max(1,s.t_ms));
}
function frame(ts){ if(playing&&cur){ if(last) t0=Math.min(cur.t_ms,t0+(ts-last)*speed); last=ts; draw(); if(t0>=cur.t_ms){playing=false;document.getElementById("play").textContent="Play";} } else last=0; requestAnimationFrame(frame);}
requestAnimationFrame(frame);
document.getElementById("play").onclick=function(){if(!cur)return;playing=!playing;if(t0>=cur.t_ms)t0=0;this.textContent=playing?"Pause":"Play";};
document.querySelectorAll("[data-sp]").forEach(function(b){b.onclick=function(){speed=+b.dataset.sp;};});
document.getElementById("scrub").oninput=function(){if(!cur)return;t0=cur.t_ms*this.value/1000;draw();};

// ---------------- numbers
var n=document.getElementById("nums"), f=R.results.funnel;
if(f){n.appendChild(el("h2",null,"Funnel (exploratory)"));var t=el("table");t.innerHTML="<tr><th>stage</th><th>A</th><th>B</th><th>B - A, 95% CI</th></tr>";
 f.stages.forEach(function(st,i){var tr=el("tr");tr.appendChild(el("td",null,st));["a","b"].forEach(function(v){var r=f[v][i];tr.appendChild(el("td",null,r.k+"/"+r.n+(r.n?" ("+(100*r.rate).toFixed(0)+"%)":"")));});
  var ci=f.b_minus_a[i].ci95;tr.appendChild(el("td",null,ci?"["+(100*ci[0]).toFixed(0)+", "+(100*ci[1]).toFixed(0)+"] pts":"n/a"));t.appendChild(tr);});n.appendChild(t);}
n.appendChild(el("h2",null,"Claims")); var ul=el("ul"); (R.results.claims||[]).forEach(function(c){ul.appendChild(el("li",null,c));}); n.appendChild(ul);
["P1_first_step","S1_time_to_first_step","S2_dwell_follows_gaze","S3_add_to_cart","analytics","flow"].forEach(function(k){if(R.results[k]){n.appendChild(el("h2",null,k));n.appendChild(el("pre",null,JSON.stringify(R.results[k],null,1)));}});
})();
</script></body></html>
"""


def main(argv: list[str] | None = None) -> int:
    import argparse

    from adtest import analyze

    ap = argparse.ArgumentParser(prog="python -m adtest.report", description="Rebuild the report page only.")
    ap.add_argument("--predictions", default="adtest/prereg/predictions.json")
    ap.add_argument("--events", default="adtest/data/events.jsonl")
    ap.add_argument("--site", default="adtest/site/build")
    ap.add_argument("--out", default="adtest/data/report")
    a = ap.parse_args(argv)
    pred = json.loads(Path(a.predictions).read_text())
    events, _ = analyze.load_events(Path(a.events))
    res = analyze.analyze(pred, events, interim=True)
    groups, _ = analyze.visitors(events, pred)
    print(build(pred, events, groups, res, rr_dir=Path(a.events).parent / "rr", site_dir=Path(a.site),
                out=Path(a.out)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
