import html, pathlib, sys
OUT = pathlib.Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)

PAPERS = [
 dict(
  key="paper1_venkatraman2015",
  accent="#FF7A59", accent2="#FFB199",
  short="Venkatraman et al. (2015)",
  lt_title="Predicting Advertising Success Beyond Traditional Measures",
  title="Predicting Advertising Success Beyond Traditional Measures",
  subtitle="New Insights from Neurophysiological Methods and Market Response Modeling",
  authors="Vinod Venkatraman, Angelika Dimoka, Paul A. Pavlou, Khoi Vo, William Hampton, Bryan Bollinger, Hal E. Hershfield, Masakazu Ishihara & Russell S. Winer",
  journal="Journal of Marketing Research", cite="Vol. 52, No. 4 · pp. 436–452 · August 2015",
  doi="10.1509/jmr.13.0593",
  tags=["Neuromarketing","fMRI","EEG","Eye tracking","Biometrics","TV advertising","Market response modeling"],
  finding="Ventral striatum activity was the strongest predictor of real-world ad elasticity",
  motif="neuro",
 ),
 dict(
  key="paper2_behe2020",
  accent="#7BD88F", accent2="#B9EFC4",
  short="Behe et al. (2020)",
  lt_title="Seeing through the forest: The gaze path to purchase",
  title="Seeing through the forest",
  subtitle="The gaze path to purchase",
  authors="Bridget K. Behe, Patricia T. Huddleston, Kevin L. Childs, Jiaoping Chen & Iago S. Muraro",
  journal="PLOS ONE", cite="Vol. 15, No. 10 · e0240179 · October 2020",
  doi="10.1371/journal.pone.0240179",
  tags=["Eye tracking","Gaze sequences","Random forest","Machine learning","Point of purchase","Consumer choice","n = 92"],
  finding="Gaze sequences that included looking away best predicted choice on complex displays",
  motif="gaze",
 ),
]

def motif_svg(kind, a, a2, w, h):
    if kind == "neuro":
        # TV frame + EEG-style traces + highlighted node
        import math
        lines = []
        for i,(amp,freq,ph) in enumerate([(14,0.045,0),(22,0.03,1.3),(10,0.07,2.1),(18,0.05,0.4)]):
            y0 = h*0.28 + i*h*0.15
            pts = " ".join(f"{x:.1f},{y0+amp*math.sin(x*freq+ph)*math.sin(x*0.011+ph):.1f}" for x in range(0,int(w)+1,4))
            op = [0.95,0.55,0.4,0.7][i]
            col = a if i in (0,3) else a2
            lines.append(f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-width="3" stroke-linecap="round" opacity="{op}"/>')
        return f'''<svg viewBox="0 0 {w} {h}" width="{w}" height="{h}" xmlns="http://www.w3.org/2000/svg">
          <rect x="2" y="2" width="{w-4}" height="{h-4}" rx="14" fill="#14171d" stroke="#2a2f38" stroke-width="2"/>
          {''.join(lines)}
          <circle cx="{w*0.72}" cy="{h*0.28}" r="9" fill="{a}"/>
          <circle cx="{w*0.72}" cy="{h*0.28}" r="20" fill="none" stroke="{a}" stroke-width="2" opacity=".5"/>
          <text x="18" y="{h-16}" font-family="-apple-system,Helvetica Neue,sans-serif" font-size="15" fill="#8b93a1" letter-spacing="2">TV AD → BRAIN → MARKET</text>
        </svg>'''
    else:
        # shelf of plants (3 sizes) with numbered gaze path, including an aversion point off-display
        pots = [(w*0.20,0.55),(w*0.45,0.8),(w*0.72,1.0)]
        g = []
        base = h*0.78
        for cx,s in pots:
            pw, ph = 70*s, 60*s
            g.append(f'<path d="M{cx-pw/2},{base-ph} L{cx+pw/2},{base-ph} L{cx+pw*0.38},{base} L{cx-pw*0.38},{base} Z" fill="#2a2f38"/>')
            for dx,dy,r in [(-0.3,-1.6,0.5),(0.3,-1.7,0.55),(0,-2.2,0.6)]:
                g.append(f'<circle cx="{cx+dx*pw}" cy="{base-ph+dy*ph*0.55}" r="{r*pw*0.6}" fill="{a}" opacity=".22"/>')
        g.append(f'<line x1="20" y1="{base+2}" x2="{w-20}" y2="{base+2}" stroke="#3a404b" stroke-width="3"/>')
        # sale tag
        g.append(f'<rect x="{w*0.72-34}" y="{base+14}" width="68" height="26" rx="5" fill="{a}"/><text x="{w*0.72}" y="{base+32}" text-anchor="middle" font-family="-apple-system,Helvetica Neue,sans-serif" font-weight="700" font-size="14" fill="#0f1115">SALE</text>')
        path = [(w*0.45,h*0.42),(w*0.86,h*0.12),(w*0.72,h*0.36),(w*0.20,h*0.52)]
        d = "M" + " L".join(f"{x:.0f},{y:.0f}" for x,y in path)
        g.append(f'<path d="{d}" fill="none" stroke="{a2}" stroke-width="2.5" stroke-dasharray="6 6"/>')
        for i,(x,y) in enumerate(path,1):
            avert = (i==2)
            fill = "#14171d" if avert else a2
            tc = a2 if avert else "#0f1115"
            g.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="17" fill="{fill}" stroke="{a2}" stroke-width="2.5"/><text x="{x:.0f}" y="{y+6:.0f}" text-anchor="middle" font-family="-apple-system,Helvetica Neue,sans-serif" font-weight="700" font-size="17" fill="{tc}">{i}</text>')
        g.append(f'<text x="{w*0.86-28}" y="{h*0.12+5}" text-anchor="end" font-family="-apple-system,Helvetica Neue,sans-serif" font-size="13" fill="#8b93a1" letter-spacing="1.5">LOOK AWAY</text>')
        return f'''<svg viewBox="0 0 {w} {h}" width="{w}" height="{h}" xmlns="http://www.w3.org/2000/svg">
          <rect x="2" y="2" width="{w-4}" height="{h-4}" rx="14" fill="#14171d" stroke="#2a2f38" stroke-width="2"/>
          {''.join(g)}
        </svg>'''

BASE_CSS = """
*{margin:0;padding:0;box-sizing:border-box}
html,body{width:1920px;height:1080px;overflow:hidden}
body{font-family:-apple-system,'SF Pro Display','Helvetica Neue',Helvetica,sans-serif;-webkit-font-smoothing:antialiased}
.serif{font-family:'New York','Iowan Old Style',Georgia,serif}
"""

def e(s): return html.escape(s)

def title_card(p):
    a = p["accent"]
    tags = "".join(f'<span class="tag">{e(t)}</span>' for t in p["tags"])
    sheet_lines = "".join(f'<div class="ln" style="width:{w}%"></div>' for w in [100,96,100,88,100,93,70])
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>{BASE_CSS}
body{{background:radial-gradient(1200px 800px at 18% 40%, {a}22, transparent 60%), #0f1115;color:#f3f4f6}}
.wrap{{position:absolute;inset:0;display:flex;align-items:center;padding:0 130px;gap:110px}}
.sheet{{flex:none;width:600px;height:800px;background:#fbfaf7;border-radius:10px;transform:rotate(-3.5deg);
  box-shadow:0 40px 90px rgba(0,0,0,.55),0 0 0 1px rgba(255,255,255,.06);padding:56px 52px;color:#1a1c20;display:flex;flex-direction:column}}
.sheet .jr{{font-size:15px;letter-spacing:2.5px;text-transform:uppercase;color:#6b7280;border-bottom:2px solid {a};padding-bottom:12px;margin-bottom:26px;display:flex;justify-content:space-between}}
.sheet h2{{font-size:34px;line-height:1.15;font-weight:700;margin-bottom:12px}}
.sheet h3{{font-size:20px;line-height:1.3;font-weight:400;color:#4b5563;margin-bottom:20px;font-style:italic}}
.sheet .au{{font-size:13.5px;line-height:1.5;color:#374151;margin-bottom:24px}}
.sheet .ab{{font-size:12px;letter-spacing:2px;color:#9ca3af;margin-bottom:10px;font-weight:600}}
.ln{{flex:none;height:9px;background:#e5e7eb;border-radius:5px;margin-bottom:11px}}
.right{{flex:1;min-width:0}}
.eyebrow{{display:inline-flex;align-items:center;gap:14px;font-size:24px;font-weight:700;letter-spacing:6px;color:{a};margin-bottom:30px}}
.eyebrow:before{{content:"";width:46px;height:4px;background:{a};border-radius:2px}}
h1{{font-size:76px;line-height:1.04;font-weight:700;letter-spacing:-1px;margin-bottom:18px}}
.sub{{font-size:36px;line-height:1.25;color:#c9ced6;margin-bottom:34px;font-style:italic}}
.authors{{font-size:23px;line-height:1.45;color:#aab1bc;margin-bottom:30px}}
.meta{{font-size:24px;color:#f3f4f6;margin-bottom:6px;font-weight:600}}
.meta2{{font-size:20px;color:#8b93a1;margin-bottom:34px;font-variant-numeric:tabular-nums}}
.tags{{display:flex;flex-wrap:wrap;gap:12px}}
.tag{{font-size:19px;padding:9px 18px;border-radius:999px;border:1.5px solid {a}88;color:{p['accent2']};background:{a}14}}
</style></head><body><div class="wrap">
<div class="sheet">
  <div class="jr"><span>{e(p['journal'])}</span><span>{e(p['cite'].split('·')[-1].strip())}</span></div>
  <h2 class="serif">{e(p['title'])}</h2>
  <h3 class="serif">{e(p['subtitle'])}</h3>
  <div class="au">{e(p['authors'])}</div>
  <div class="ab">ABSTRACT</div>
  {sheet_lines}
  <div style="margin-top:auto">{motif_svg(p['motif'], a, p['accent2'], 496, 250)}</div>
</div>
<div class="right">
  <div class="eyebrow">THIS PAPER</div>
  <h1 class="serif">{e(p['title'])}</h1>
  <div class="sub serif">{e(p['subtitle'])}</div>
  <div class="authors">{e(p['authors'])}</div>
  <div class="meta">{e(p['journal'])}</div>
  <div class="meta2">{e(p['cite'])} · doi:{e(p['doi'])}</div>
  <div class="tags">{tags}</div>
</div>
</div></body></html>"""

def lower_third(p):
    a = p["accent"]
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>{BASE_CSS}
body{{background:transparent}}
.lt{{position:absolute;left:96px;bottom:96px;display:flex;align-items:stretch;
  background:rgba(15,17,21,.88);border-radius:14px;overflow:hidden;box-shadow:0 20px 50px rgba(0,0,0,.45);max-width:1180px}}
.bar{{flex:none;width:10px;background:{a}}}
.body{{min-width:0;padding:26px 38px 28px 32px;color:#f3f4f6}}
.ey{{font-size:17px;font-weight:700;letter-spacing:5px;color:{a};margin-bottom:8px}}
.nm{{font-size:44px;font-weight:700;letter-spacing:-.5px;margin-bottom:6px}}
.tt{{font-size:25px;color:#d1d5db;font-style:italic;margin-bottom:8px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.jr{{font-size:20px;color:#8b93a1}}
</style></head><body>
<div class="lt"><div class="bar"></div><div class="body">
  <div class="ey">THIS PAPER</div>
  <div class="nm">{e(p['short'])}</div>
  <div class="tt serif">{e(p['lt_title'])}</div>
  <div class="jr">{e(p['journal'])} · {e(p['cite'].split('·')[-1].strip())}</div>
</div></div></body></html>"""

def finding_card(p):
    a = p["accent"]
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>{BASE_CSS}
body{{background:radial-gradient(1000px 700px at 80% 60%, {a}1f, transparent 60%), #0f1115;color:#f3f4f6}}
.wrap{{position:absolute;inset:0;display:flex;align-items:center;gap:100px;padding:0 140px}}
.l{{flex:1}}
.ey{{display:inline-flex;align-items:center;gap:14px;font-size:22px;font-weight:700;letter-spacing:6px;color:{a};margin-bottom:28px}}
.ey:before{{content:"";width:46px;height:4px;background:{a};border-radius:2px}}
.f{{font-size:66px;line-height:1.12;font-weight:700;letter-spacing:-.5px;margin-bottom:36px}}
.src{{font-size:24px;color:#8b93a1}}
.src b{{color:#d1d5db;font-weight:600}}
</style></head><body><div class="wrap">
<div class="l">
  <div class="ey">KEY FINDING</div>
  <div class="f serif">{e(p['finding'])}</div>
  <div class="src"><b>{e(p['short'])}</b> · {e(p['journal'])}</div>
</div>
<div>{motif_svg(p['motif'], a, p['accent2'], 640, 400)}</div>
</div></body></html>"""

for p in PAPERS:
    for kind, fn in [("title", title_card), ("lowerthird", lower_third), ("finding", finding_card)]:
        (OUT / f"{p['key']}_{kind}.html").write_text(fn(p), encoding="utf-8")
print("ok")
