# Testing Tutorial — Human Benchmarking Pipeline (Layers 1–3)

This guide walks through testing each layer independently and then the full pipeline. You can test Layers 1–2 on any machine. Layer 3 (TRIBE v2) needs an H200 GPU for real inference, but we provide synthetic-data tests that run anywhere.

---

## Prerequisites

```bash
cd human/

# Create a virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Layer 1 needs Playwright browsers
playwright install chromium
```

**For Layer 3 on GPU (H200):**

```bash
pip install torch transformers nibabel nilearn matplotlib scipy numpy

# Optional (faster video loading):
pip install decord
# or
pip install opencv-python
```

---

## Layer 1 — Page Capture

Layer 1 uses Playwright to capture a page: sections, interactive elements, screenshots, scroll video, and section crops.

### Quick test: capture a page

```python
import asyncio
from pathlib import Path
from human.capture.pipeline import capture_page

async def test_capture():
    result = await capture_page(
        url="https://whop.com/tjr/",
        output_dir="./test_output",
    )
    print(f"Sections: {len(result.sections)}")
    print(f"Elements: {len(result.elements)}")
    print(f"Crops: {len(result.crops)}")
    print(f"Screenshot: {result.screenshot_path}")
    print(f"Video: {result.video_path}")
    print(f"Scroll entries: {len(result.scroll_log)}")

    for s in result.sections:
        print(f"  Section {s.index}: '{s.name}' at y={s.bbox.y:.0f}")

    for e in result.elements[:5]:
        print(f"  Element: <{e.tag}> '{e.text[:40]}' score={e.conversion_score}")

asyncio.run(test_capture())
```

### Run existing unit tests

```bash
pytest human/tests/ -v
```

### What to check

- Screenshot is a full-page PNG at 1280px wide
- Sections have names and bounding boxes that match the visible page
- Interactive elements include buttons, links, and CTAs
- Section crops are 320×240 PNGs (one per section)
- Scroll log has timestamps and scroll_y values

---

## Layer 2 — Foveacast Gaze Prediction

Layer 2 runs saliency prediction on each section crop. No GPU needed — ONNX models run on CPU.

### Quick test: predict gaze on an image

```python
from PIL import Image
from human.inference.foveacast_runner import FoveacastRunner

runner = FoveacastRunner()

# Use any image (will be resized to 320×240 internally)
img = Image.open("./test_output/crops/section_0.png")

# Single window
heatmap_3s = runner.predict(img, "3s")
print(f"Heatmap shape: {heatmap_3s.shape}")  # (240, 320)
print(f"Range: {heatmap_3s.min():.4f} – {heatmap_3s.max():.4f}")

# All windows
all_maps = runner.predict_all(img)
for window, hmap in all_maps.items():
    print(f"  {window}: mean={hmap.mean():.4f}, peak={hmap.max():.4f}")
```

### Full Layer 2 analysis (after Layer 1)

```python
from human.analysis.saliency import analyze_all_sections

# 'crops' and 'elements' come from Layer 1
saliency_results = analyze_all_sections(crops, runner, elements)

for r in saliency_results:
    print(f"Section {r.section_idx}: appeal={r.appeal_score:.2f}, "
          f"trend={r.engagement_trend}, clarity={r.clarity_score:.2f}")
    for w, wr in r.windows.items():
        print(f"  {w}: mean={wr.mean:.4f}, peak={wr.peak:.3f}, "
              f"CTA_gaze={'YES' if wr.gaze_hits_cta else 'no'}")
```

### Generate heatmap overlay

```python
from human.visualization.heatmap import save_overlay

save_overlay(
    base_path=Path("./test_output/crops/section_0.png"),
    heatmap=heatmap_3s,
    output_path=Path("./test_output/heatmap_section_0.png"),
    alpha=0.5,
)
# Open the PNG — you should see warm colors over high-saliency areas
```

---

## Layer 3 — TRIBE v2 Brain Composites + Consumer Behavior

Layer 3 has two parts:
1. **Brain infrastructure** — TRIBE v2 inference, atlas loading, composite extraction
2. **Consumer behavior interpretation** — maps brain signals to buying psychology

### Part A: Synthetic data test (NO GPU needed)

This tests everything except the actual TRIBE model. Run this on any machine.

```python
import numpy as np
from pathlib import Path
from human.config import (
    TribePrediction, FSAVERAGE5_TOTAL_VERTICES, CompositeTimeseries,
)
from human.capture.models import Section, BoundingBox, InteractiveElement, ScrollEntry
from human.analysis.composites import extract_composites, compute_section_means
from human.analysis.section_mapper import map_timesteps_to_sections
from human.analysis.weak_moments import detect_weak_moments
from human.analysis.consumer_behavior import analyze_consumer_behavior
from human.visualization.timeline import plot_composite_timeline

# ---- 1. Simulate TRIBE output ----
# In production, this comes from tribe_runner.py on GPU.
# Here we simulate a 30-second page view with realistic patterns.

T = 30  # 30 seconds of data
rng = np.random.default_rng(42)

# Simulate a page where the hero is engaging, pricing creates friction,
# and reviews build trust.
vertices = rng.standard_normal((T, FSAVERAGE5_TOTAL_VERTICES)).astype(np.float32)
timestamps = np.arange(T, dtype=np.float32) + 5.0  # +5s hemodynamic delay
preds = TribePrediction(vertices=vertices, timestamps=timestamps)

# ---- 2. Build composite masks ----
# Normally from atlas.py. Here we simulate with random vertex selections.
masks = {}
for name in ('attention', 'engagement', 'reward', 'decision'):
    m = np.zeros(FSAVERAGE5_TOTAL_VERTICES, dtype=np.bool_)
    m[rng.choice(FSAVERAGE5_TOTAL_VERTICES, 500, replace=False)] = True
    masks[name] = m

# ---- 3. Extract composites ----
timeseries = extract_composites(preds, masks)

print("=== Composite Timeseries ===")
for name in ('attention', 'engagement', 'reward', 'decision'):
    signal = np.asarray(getattr(timeseries, name))
    print(f"  {name}: mean={signal.mean():.3f}, std={signal.std():.3f}, "
          f"min={signal.min():.3f}, max={signal.max():.3f}")

# ---- 4. Map timesteps to sections ----
sections = [
    Section(name='Hero Banner', bbox=BoundingBox(0, 0, 1280, 800), index=0),
    Section(name='Feature Grid', bbox=BoundingBox(0, 800, 1280, 600), index=1),
    Section(name='Pricing Table', bbox=BoundingBox(0, 1400, 1280, 700), index=2),
    Section(name='Testimonials', bbox=BoundingBox(0, 2100, 1280, 500), index=3),
    Section(name='FAQ', bbox=BoundingBox(0, 2600, 1280, 400), index=4),
]

# Simulate scroll log: viewer scrolls slowly through the page over 30s
scroll_log = [ScrollEntry(timestamp_ms=int(t * 1000), scroll_y=t * 100) for t in range(30)]

section_assignments = map_timesteps_to_sections(preds, scroll_log, sections)
print(f"\n=== Section Assignments ===")
print(f"  Mapped: {(section_assignments >= 0).sum()}/{T} timepoints")

# ---- 5. Per-section means ----
section_means = compute_section_means(timeseries, section_assignments)
print(f"\n=== Section Brain Profiles ===")
for idx, means in sorted(section_means.items()):
    sec_name = next((s.name for s in sections if s.index == idx), f"#{idx}")
    print(f"  {sec_name}: "
          f"att={means['attention']:.2f}, eng={means['engagement']:.2f}, "
          f"rew={means['reward']:.2f}, dec={means['decision']:.2f}")

# ---- 6. Weak moments ----
weak_moments = detect_weak_moments(timeseries, section_assignments)
print(f"\n=== Weak Moments: {len(weak_moments)} detected ===")
for wm in weak_moments:
    print(f"  {wm.pattern}: {wm.start_s:.1f}–{wm.end_s:.1f}s, "
          f"section={wm.section_idx}, diagnosis={wm.diagnosis[:60]}...")

# ---- 7. Consumer behavior analysis ----
elements = [
    InteractiveElement(tag='button', text='Start Free Trial', href=None,
        bbox=BoundingBox(500, 600, 200, 50), section_idx=0, conversion_score=5),
    InteractiveElement(tag='a', text='$19/mo — Pro Plan', href='/checkout',
        bbox=BoundingBox(100, 1500, 300, 40), section_idx=2, conversion_score=4),
    InteractiveElement(tag='a', text='$49/mo — Enterprise', href='/checkout',
        bbox=BoundingBox(500, 1500, 300, 40), section_idx=2, conversion_score=4),
    InteractiveElement(tag='a', text='Save 30% with annual billing', href='/checkout',
        bbox=BoundingBox(300, 1600, 300, 40), section_idx=2, conversion_score=3),
    InteractiveElement(tag='span', text='Trusted by 15k+ creators', href=None,
        bbox=BoundingBox(100, 2200, 300, 30), section_idx=3),
    InteractiveElement(tag='span', text='4.9 stars from 3.2k reviews', href=None,
        bbox=BoundingBox(100, 2300, 300, 30), section_idx=3),
    InteractiveElement(tag='button', text='Join now — limited spots?', href=None,
        bbox=BoundingBox(400, 2400, 200, 50), section_idx=3, conversion_score=5),
]

report = analyze_consumer_behavior(
    timeseries, section_means, sections, elements, weak_moments,
    url="https://whop.com/test-store/",
)

print(f"\n{'='*50}")
print(f"CONSUMER BEHAVIOR REPORT")
print(f"{'='*50}")
print(f"Buying Readiness: {report.overall_buying_readiness:.0f}/100")
print(f"Dominant Emotion: {report.dominant_emotion}")
print(f"Conversion Friction: {report.conversion_friction_score:.0f}/100")
print()

for sp in report.sections:
    print(f"--- {sp.section_name} ---")
    print(f"  Signal: {sp.primary_signal} ({sp.signal_strength:.0%})")
    print(f"  Emotion: {sp.emotion}")
    print(f"  Impact: {sp.buying_impact}")
    print(f"  {sp.interpretation[:100]}...")
    if sp.element_attributions:
        print(f"  Element attributions:")
        for ea in sp.element_attributions[:3]:
            print(f"    [{ea.element_type}] '{ea.element_text[:30]}' "
                  f"→ {ea.attributed_signal} ({ea.valence})")
    print()

print(f"Journey: {report.journey_narrative[:200]}...")
print(f"\nTop Recommendations:")
for r in report.top_recommendations:
    print(f"  • {r[:90]}")

# ---- 8. Visualization ----
out_dir = Path("./test_output/layer3")
out_dir.mkdir(parents=True, exist_ok=True)

timeline_path = plot_composite_timeline(
    timeseries, weak_moments, sections, section_assignments,
    output_path=out_dir / "composite_timeline.png",
)
print(f"\nTimeline saved: {timeline_path}")

# Radar chart
from human.visualization.timeline import plot_section_radar
radar_path = plot_section_radar(
    section_means, sections,
    output_path=out_dir / "section_radar.png",
)
print(f"Radar saved: {radar_path}")

print("\n✓ All Layer 3 tests passed (synthetic data)")
```

### Part B: Full GPU test (H200)

This runs the actual TRIBE v2 model. Requires ~30 GB GPU memory.

```python
import asyncio
from pathlib import Path
from human.capture.pipeline import capture_page
from human.inference.foveacast_runner import FoveacastRunner
from human.inference.video_prep import normalize_video
from human.inference.tribe_runner import load_model
from human.analysis.atlas import load_atlas, build_composite_masks
from human.analysis.saliency import analyze_all_sections
from human.analysis.composites import extract_composites, compute_section_means
from human.analysis.section_mapper import map_timesteps_to_sections
from human.analysis.weak_moments import detect_weak_moments
from human.analysis.consumer_behavior import analyze_consumer_behavior
from human.visualization.timeline import plot_composite_timeline, plot_section_radar
from human.visualization.brain_surface import render_composite_summary

# ---- Layer 1: Capture ----
out = Path("./gpu_test_output")
capture = asyncio.run(capture_page("https://whop.com/tjr/", out))

# ---- Layer 2: Foveacast ----
runner = FoveacastRunner()
saliency = analyze_all_sections(capture.crops, runner, capture.elements)
print(f"Layer 2: {len(saliency)} sections scored")

# ---- Layer 3: TRIBE v2 ----

# 3a. Normalize video for TRIBE
video_path, audio_path = normalize_video(capture, out / "tribe")
print(f"Video: {video_path}, Audio: {audio_path}")

# 3b. Load TRIBE v2 model (~30 GB GPU)
model = load_model()  # downloads from HuggingFace on first run
print("TRIBE v2 loaded")

# 3c. Run brain prediction
preds = model.predict(video_path, audio_path)
print(f"Prediction: {preds.vertices.shape} vertices, "
      f"{len(preds.timestamps)} timepoints")

# 3d. Load atlas and build composite masks
atlas = load_atlas()  # HCP-MMP1 (360 parcels) or Schaefer fallback
masks = build_composite_masks(atlas)
print(f"Atlas: {atlas.name}, {atlas.n_parcels} parcels")
for name, mask in masks.items():
    print(f"  {name}: {mask.sum()} vertices")

# 3e. Extract composites
timeseries = extract_composites(preds, masks)

# 3f. Map to sections
section_assignments = map_timesteps_to_sections(
    preds, capture.scroll_log, capture.sections,
)

# 3g. Per-section means
section_means = compute_section_means(timeseries, section_assignments)

# 3h. Detect weak moments
weak_moments = detect_weak_moments(timeseries, section_assignments)
print(f"Weak moments: {len(weak_moments)}")

# 3i. Consumer behavior interpretation
report = analyze_consumer_behavior(
    timeseries, section_means, capture.sections,
    capture.elements, weak_moments,
    url="https://whop.com/tjr/",
)

print(f"\nBuying Readiness: {report.overall_buying_readiness:.0f}/100")
print(f"Friction: {report.conversion_friction_score:.0f}/100")
print(f"Emotion: {report.dominant_emotion}")
for sp in report.sections:
    print(f"  {sp.section_name}: {sp.primary_signal} → {sp.buying_impact}")

# ---- Visualizations ----

# Timeline
plot_composite_timeline(
    timeseries, weak_moments, capture.sections, section_assignments,
    output_path=out / "composite_timeline.png",
)

# Section radar
plot_section_radar(section_means, capture.sections,
    output_path=out / "section_radar.png")

# Brain surface renders (at key timepoints)
render_composite_summary(preds, masks, out / "brain_surfaces")

print("\n✓ Full 3-layer pipeline complete")
```

---

## Understanding the Output

### Brain Composites → Consumer Psychology

| Composite | Brain Regions | What It Measures | Consumer Meaning |
|-----------|--------------|-----------------|-----------------|
| **Attention** | FEF, LIP, VIP, TPOJ | Where focus goes (dorsal + ventral attention networks) | "I notice this" — is the content grabbing the viewer? |
| **Engagement** | V1–V4, MT, FFC, VVC | Depth of visual processing | "I'm processing the visuals" — are colors, images, layout being deeply perceived? |
| **Reward** | 10r/v/d, OFC, pOFC, 25 | Brain's valuation signal (vmPFC/OFC) | "This feels valuable" — does the viewer *want* what they see? |
| **Decision** | 46, p9-46v, 8C, ACC | Deliberation and cognitive control (DLPFC + ACC) | "I'm thinking hard" — is the viewer evaluating, comparing, deciding? |

### Buying Signals

| Signal | Composite Pattern | What It Means | Good or Bad? |
|--------|------------------|---------------|-------------|
| **Desire** | High reward + high attention | Viewer wants what they see | Great — add a CTA nearby |
| **Trust** | High engagement + mod reward + low decision | Comfortable, not overthinking | Great — reinforce with social proof |
| **Urgency** | All elevated | Ready to act NOW | Perfect — make CTA unmissable |
| **Curiosity** | High attention + engagement, low decision | Exploring, intrigued | Good — lead them deeper |
| **Friction** | High decision + low reward | Struggling to evaluate, no payoff | Bad — simplify choices |
| **Skepticism** | High decision + low reward + mod attention | Evaluating critically | Bad — add proof/guarantees |
| **Cognitive Overload** | High decision, rest low | Too much complexity | Bad — simplify aggressively |
| **Boredom** | All suppressed | Nothing registers | Bad — visual overhaul needed |

### Element Attributions

The system identifies how specific visual elements contribute to brain responses:

| Element Type | Triggers | Example |
|-------------|---------|---------|
| **Price display** | Decision network | "$19/mo" activates DLPFC evaluation |
| **Value words** | Reward network | "Free", "Save 50%" targets vmPFC |
| **Urgency cues** | Attention + Reward | "Limited time" drives focus + wanting |
| **Social proof** | Engagement + Reward | "10k+ members" deepens processing |
| **Questions** | Attention + Decision | "Ready to start?" sparks curiosity |
| **CTA buttons** | All networks | Context determines if it's desire vs. friction |

### Reading the Timeline Plot

The composite timeline PNG shows 4 colored lines over time:

- **Red** = Attention (DAN + VAN)
- **Green** = Engagement (visual cortex)
- **Gold** = Reward (vmPFC/OFC)
- **Purple** = Decision (DLPFC + ACC)

**Red shaded regions** = weak moments (brain dead zones).
**Dashed vertical lines** = section boundaries.
**Gray dashed horizontal line** = -1.0σ threshold.

**What to look for:**
- Reward line stays high → page feels valuable → good
- Decision spikes without reward → friction → simplify
- All lines drop together → dead zone → redesign that section
- Reward + attention both high → desire moment → put CTA here

### Reading the Radar Chart

Each polygon is one section. The 4 axes are the composites.

- Sections with large polygons → high brain activation → engaging
- Sections with small polygons → low activation → boring
- Lopsided toward Decision → friction/overload
- Lopsided toward Reward → desire (good sign)
- Balanced and large → urgency (best case)

---

## Troubleshooting

| Issue | Solution |
|-------|---------|
| `RuntimeError: ffmpeg not found` | Install ffmpeg: `brew install ffmpeg` or `apt install ffmpeg` |
| `torch.cuda.OutOfMemoryError` | TRIBE needs ~30 GB VRAM. Use H200 (80 GB) or A100 (80 GB) |
| `HCP-MMP1 annot download fails` | Atlas falls back to Schaefer 400 automatically. Or set `FREESURFER_HOME` |
| `No sections detected` | The page may use non-standard HTML. Check Layer 1 output manually |
| `All composites near zero` | Synthetic data has random noise → composites cancel out. Real TRIBE data will show structure |
| `ModuleNotFoundError: transformers` | `pip install transformers` — needed for TRIBE model loading |
| `Foveacast model download fails` | Check network. Models are ~57 MB from GitHub releases |

---

## Running the Streamlit Demo

The app currently shows Layers 1 + 2. After Layer 3 is wired in:

```bash
streamlit run human/app.py
```

Enter a URL in the sidebar and click Analyze. The app will show:
- Full-page screenshot
- Gaze heatmaps per section (Layer 2)
- Brain composite timeline (Layer 3)
- Consumer behavior report with buying signals per section
- Element-level attributions (what triggers what in the brain)
