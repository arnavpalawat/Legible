# Deep Research: Improving Web Page Section Segmentation Accuracy

> **Scope:** This document surveys web page segmentation techniques and evaluates how
> to improve section boundary accuracy in the human benchmarking pipeline. All
> downstream analysis --- saliency cropping (Foveacast), brain composite mapping
> (TRIBE), and scroll/dwell attribution --- depends on the section registry produced
> by `human/capture/sections.py`. Errors here propagate everywhere.

---

## 1. Current Pipeline: How We Segment Today

Our extractor (`human/capture/sections.py`) uses a purely DOM-based approach with
three signal sources:

1. **Semantic HTML elements** --- `<section>`, `<main>`, `<article>`, `<header>`,
   `<footer>`, `<nav>`. Bounding boxes come from Playwright's `element.bounding_box()`.
2. **Heading-delimited regions** --- `<h1>`, `<h2>`, `<h3>` elements. The parent
   element's bbox is used as the section boundary when available.
3. **Class/ID pattern matching** --- Divs whose `class` or `id` attributes contain
   common marketing keywords (`hero`, `pricing`, `faq`, `testimonial`, `feature`,
   `benefit`, `cta`, `footer`, etc.).

Post-processing applies a minimum height filter (`_MIN_HEIGHT_PX = 50`), deduplicates
by rounding bbox coordinates, sorts top-to-bottom, and assigns sequential indices.

This approach works reasonably well for pages built with semantic HTML and
conventional class naming. It fails in predictable ways that this document aims
to address.

---

## 2. Web Page Segmentation Approaches

The literature broadly recognizes four families of web page segmentation [Kiesel et al., 2020]:

### 2.1 DOM-Based Segmentation

Segments the page by analyzing the HTML DOM tree. Nodes at a chosen depth or
matching certain tag types become section boundaries.

**Strengths:**
- Fast --- no rendering required beyond layout computation
- Deterministic --- same DOM always produces the same segments
- Access to semantic markup (`<section>`, `<article>`, ARIA roles)

**Weaknesses:**
- Assumes DOM structure mirrors visual structure (often false for SPAs, component
  libraries, and CSS Grid/Flex layouts)
- Sensitive to framework-generated wrapper divs that have no visual meaning
- Cannot detect visually distinct regions created purely by CSS (backgrounds,
  borders, whitespace)

### 2.2 Vision-Based Segmentation (VIPS and descendants)

The **VIPS algorithm** (Vision-based Page Segmentation), proposed by Cai et al.
in 2003, is the foundational work in this space [Cai et al., 2003]. VIPS combines
DOM analysis with visual rendering cues:

1. **Block extraction:** Walk the DOM top-down. For each node, check visual
   properties (background color, font size, margins) to decide whether it forms
   a coherent visual block or should be split further.
2. **Separator detection:** Find horizontal and vertical separators --- lines in
   the rendered page that cross no blocks. Wider separators (more whitespace)
   indicate stronger boundaries.
3. **Content structure construction:** Merge blocks separated by weak separators,
   split those separated by strong ones. Repeat until a target Degree of Coherence
   (DoC) is reached.

VIPS remains the most-cited web segmentation algorithm and was shown to be "the
overall best option for page fragmentation" in a large-scale empirical comparison
across 8,490 web pages [Kiesel et al., 2020].

**Descendants and extensions:**
- **Extended VIPS** [Akpinar & Yesilada, 2013]: Added rules for modern CSS
  properties (gradients, shadows, rounded corners) and improved DoC heuristics.
- **Hough-transform VIPS** [IEEE, 2015]: Replaced geometric separator detection
  with Hough line detection on the rendered screenshot, improving robustness to
  complex visual separators.
- **MSoS** (Multi-Screen-Oriented Segmentation) [2015]: Extended VIPS to handle
  responsive layouts across different viewport sizes.

### 2.3 Fixed-Length / Grid-Based Segmentation

Divides the page into fixed-size tiles or strips (e.g., every 500px vertically).
Simple but semantically meaningless --- a section boundary could fall in the middle
of a paragraph or image.

We mention this only to dismiss it. It is unsuitable for any analysis that requires
semantic section identity.

### 2.4 Hybrid Approaches

Combine DOM signals with visual rendering. This is where the field is moving and
where our pipeline should evolve. See Section 5 (Recommendations) for our proposed
hybrid strategy.

---

## 3. Modern ML-Based Approaches

Recent transformer-based models have reframed page understanding as a multimodal
pre-training problem, jointly encoding text, layout, and visual features.

### 3.1 LayoutLM Family

**LayoutLM** [Xu et al., 2020] was the first pre-trained model to jointly leverage
text and 2D position (layout) information for document understanding. It encodes
each token with its text embedding plus a bounding box embedding derived from OCR
or DOM coordinates.

- **LayoutLMv2** [Xu et al., 2021] added visual features from a CNN backbone,
  creating a true multimodal encoder. Pre-training tasks include Masked
  Visual-Language Modeling and text-image alignment.
- **LayoutLMv3** [Huang et al., 2022] unified text and image masking into a
  single pre-training objective, achieving state-of-the-art on document
  understanding benchmarks.

**Relevance to us:** LayoutLM models are trained on scanned documents (invoices,
receipts, forms), not web pages. They understand spatial layout well but lack
awareness of HTML structure. Fine-tuning on web page section annotations would
be required.

### 3.2 MarkupLM

**MarkupLM** [Li et al., 2022] is specifically designed for markup-language
documents. It extends BERT with four embedding types:

1. Text embeddings (standard)
2. 1D positional embeddings (token order)
3. Segment embeddings (paragraph grouping)
4. **XPath embeddings** (encoding the DOM path to each token)

MarkupLM pre-trains on a large corpus of HTML pages with tasks including Node
Relation Prediction and Title-Page Matching [Li et al., 2022].

**Relevance to us:** MarkupLM directly encodes DOM structure, making it the most
natural fit for section boundary prediction on HTML pages. It could classify DOM
nodes as section boundaries vs. non-boundaries, trained on annotated examples.

### 3.3 WebFormer

**WebFormer** [Wang et al., 2022] introduces DOM-structure-based attention
mechanisms. Rather than treating HTML as flat text, it uses the DOM tree to define
attention patterns --- nodes attend preferentially to their ancestors, siblings, and
descendants. This architecture leverages the inherent hierarchy of web documents.

**Relevance to us:** WebFormer's structural attention could improve heading
hierarchy interpretation and handle deeply nested layouts better than flat
pattern matching.

### 3.4 HMP (Hierarchical Multimodal Pre-training)

**HMP** [Cao et al., 2024] is the most recent entry, specifically targeting
"visually rich webpage understanding." It introduces hierarchical pre-training
that captures both local element-level and global page-level structure.

**Relevance to us:** HMP is the closest model to what we need --- web-page-specific,
multimodal, and hierarchy-aware. However, it is a research model without a
production-ready release as of this writing.

### 3.5 Practical Assessment

For our pipeline, the ML models present a tradeoff:

| Factor | DOM heuristics | VIPS | ML models (MarkupLM etc.) |
|--------|---------------|------|---------------------------|
| Latency | <50ms | 200-500ms | 500ms-2s (GPU) |
| Accuracy on semantic HTML | High | High | Highest |
| Accuracy on SPAs | Low | Medium | Medium-High |
| Training data needed | None | None | Thousands of annotated pages |
| Maintenance burden | Manual rule updates | Moderate | Model retraining |
| Determinism | Full | Full | Near-full (temperature=0) |

Given that our pipeline already requires Playwright rendering (for screenshots and
scroll recording), the marginal cost of extracting visual cues is low. An ML model
adds GPU dependency and training overhead that may not be justified at this stage.

---

## 4. Common Failure Modes

### 4.1 Single-Div SPAs

Modern frameworks (React, Next.js, Vue, Svelte) render into a single root `<div>`.
The actual visual sections are deeply nested component trees with no semantic HTML
elements. Our current extractor finds zero semantic sections and falls back entirely
to heading and class-name matching.

**Whop store pages** are built with Next.js. While Whop's template system does use
some semantic class names (`hero`, `pricing`), many store pages are custom-built
with generic div nesting. The DOM hierarchy frequently looks like:

```html
<div id="__next">
  <div class="layout-wrapper">
    <div class="page-content">
      <div class="css-1a2b3c">  <!-- emotion/styled-components hash -->
        <!-- actual visual section content -->
      </div>
    </div>
  </div>
</div>
```

The hashed class names (`css-1a2b3c`) carry zero semantic information.

### 4.2 CSS Grid/Flex Visual Sections

CSS Grid and Flexbox can create visually distinct regions that share a single
parent container in the DOM. Consider a pricing section with three cards in a
grid: visually, each card is a distinct region, but in the DOM they are siblings
under one `<div class="pricing-grid">`. Our extractor would find one section
(the grid container) where a human would see three-to-four sections (title +
three cards).

Conversely, CSS Grid areas can make DOM siblings that are far apart in the tree
appear as a single visual unit (e.g., a sidebar and main content area).

### 4.3 Deeply Nested Layouts

Component libraries like Chakra UI, Material UI, and Tailwind-based designs wrap
content in multiple layers of `<div>` elements for spacing, alignment, and
responsive behavior. A single visual "section" might be 5-8 levels deep in the
DOM. Using the heading's parent element as the section bbox (as we currently do)
captures only the immediate wrapper, often missing the full visual extent of the
section.

### 4.4 Background-Defined Sections

Many landing pages use alternating background colors or images to delineate
sections. These boundaries exist purely in CSS (`background-color`,
`background-image`) and are invisible to DOM-only analysis. A page might have
six visually distinct horizontal bands, all contained in a single `<main>` element
with styled children.

### 4.5 Sticky/Fixed Elements

Headers, navigation bars, and floating CTAs with `position: fixed` or
`position: sticky` create elements whose bounding boxes overlap with content
sections. Our deduplication logic (based on bbox coordinates) may either:
- Include them as separate sections (polluting section-level analysis)
- Merge them with nearby content (incorrect boundaries)

### 4.6 Lazy-Loaded and Dynamically Sized Content

Images with `loading="lazy"`, accordions, tabs, and content that loads on
interaction may not have their final dimensions when `bounding_box()` is called.
This produces incorrect section heights, which propagate to crop boundaries and
scroll mapping.

---

## 5. Over-Segmentation vs. Under-Segmentation

This is the central tension in section segmentation. The choice directly affects
every downstream signal.

### 5.1 Over-Segmentation (Too Many Small Sections)

**What happens:** A single visual region (e.g., a pricing block with heading,
price, features list, and CTA) is split into 4-5 sections.

**Downstream effects:**
- **Saliency:** Each crop is a narrow horizontal strip. Foveacast sees a fragment,
  not the visual context a real viewer sees. Saliency predictions become unreliable
  because the model was trained on coherent visual scenes, not arbitrary strips.
- **Brain composites:** TRIBE timesteps are assigned to tiny sections with minimal
  dwell time. Statistical reliability of composite means drops sharply.
- **Scroll:** Dwell time per section becomes very small. The difference between
  "fast scroll-through" and "normal reading" becomes indistinguishable.
- **Diagnosis:** The LLM receives fragmented behavioral data and produces
  meaningless diagnoses ("user scrolled through this 80px heading quickly" is
  not actionable).

### 5.2 Under-Segmentation (Too Few Large Sections)

**What happens:** Distinct visual regions (hero + navigation, or pricing + FAQ)
are merged into a single section.

**Downstream effects:**
- **Saliency:** The crop covers too much content. High saliency in one part
  (e.g., hero image) masks low saliency in another (e.g., navigation). The
  section-level saliency score is an average that obscures the signal.
- **Brain composites:** A "reward low" signal gets attributed to the merged
  section when it actually applies to only one sub-region. Fix recommendations
  target the wrong content.
- **Scroll:** A section spanning 2000px of page height has high dwell time simply
  because of its size, not because the user was engaged.
- **Diagnosis:** "The hero section needs improvement" when the hero is fine but
  the navigation below it is confusing.

### 5.3 The Sweet Spot

For e-commerce/membership landing pages (our primary target), the ideal
segmentation produces **5-12 sections** that map to the visual structure a human
perceives:

1. Navigation/header
2. Hero (above-the-fold value proposition)
3. Social proof / trust signals
4. Features or benefits
5. Pricing / plans
6. Testimonials or reviews
7. FAQ
8. Final CTA
9. Footer

Each section should be a **coherent visual unit** --- something a user would
describe as "the pricing part" or "the hero section" if asked. The minimum useful
section height is roughly one-third of the viewport (~250px on a 1080p display),
below which saliency analysis becomes unreliable.

---

## 6. Bbox Accuracy and Error Propagation

### 6.1 How Bbox Errors Arise

Bounding boxes from Playwright's `element.bounding_box()` reflect the CSS
box model --- specifically the border-box of the element. Errors occur when:

- **Padding/margin mismatch:** The semantic section's visual extent includes
  padding on a parent element, but we capture the inner element's box.
- **Overflow:** Content overflows its container (`overflow: visible`). The bbox
  reports the container dimensions, not the visual extent.
- **Transforms:** CSS transforms (`translate`, `scale`) move the visual position
  without changing the layout box. Playwright reports pre-transform coordinates.
- **Partial overlap:** A heading's parent captures the heading wrapper, not the
  full content region below the heading.

### 6.2 Propagation to Saliency Cropping

The crop pipeline (`human/capture/crops.py`) uses section bboxes to extract
regions from the full-page screenshot. A bbox that is 50px too short at the
bottom cuts off the CTA button at the section's end. When Foveacast analyzes
this crop, it cannot predict gaze on a CTA it cannot see.

The crop is then resized to 320x240 (Foveacast's input resolution). Scale factors
(`scale_x`, `scale_y`) convert between crop and page coordinates. If the original
bbox was wrong, the coordinate mapping is wrong, and CTA gaze overlap detection
(Phase 2.3 in the human benchmarking playbook) produces false negatives.

### 6.3 Propagation to Scroll Mapping

Scroll analysis (`human/analysis/scroll.py`) determines which section is in the
viewport at each timestamp by comparing `scroll_y` against section bbox
boundaries. If a section's bbox starts 100px too low, the scroll analysis assigns
the first 100px of dwell time to the wrong section. For sections with 2-4 seconds
of total dwell, losing 0.5-1 second is a 25-50% measurement error.

### 6.4 Propagation to Brain Composite Mapping

TRIBE timesteps are mapped to sections via the scroll-to-section mapping. The
chain is: `video_time -> scroll_y -> section_idx`. Bbox errors in the section
registry corrupt the entire chain, assigning brain composite values to wrong
sections.

---

## 7. Whop Store Page Patterns

Since Whop store pages are our primary analysis target, understanding their
typical structure is critical.

### 7.1 Common Whop Page Anatomy

Based on inspection of Whop marketplace pages, the typical structure follows
an e-commerce/membership landing page pattern:

| Visual Region | Typical DOM Pattern | Our Extractor Finds It? |
|--------------|--------------------|-----------------------|
| **Top bar** (Whop branding, search) | `<nav>` or `<header>` | Yes (semantic element) |
| **Hero** (product name, tagline, hero image) | `<div class="hero...">` or `<section>` | Usually (class match or semantic) |
| **Pricing cards** (plan tiers, prices, CTAs) | `<div class="pricing...">` with nested cards | Yes (class match), but as one section |
| **Features / What's included** | `<div>` with `<h2>` heading | Usually (heading match) |
| **Testimonials / Reviews** | `<div class="testimonial...">` or `<div class="review...">` | Yes (class match) |
| **Creator info / About** | `<div class="about...">` | Sometimes (class match) |
| **FAQ** | `<div class="faq...">` or `<details>` elements | Usually (class match) |
| **Footer** | `<footer>` | Yes (semantic element) |

### 7.2 Whop-Specific Challenges

- **Whop app shell:** The page is served inside Whop's marketplace frame, which
  adds its own navigation and wrapper elements. These should be excluded from
  analysis (they are Whop's chrome, not the store's content).
- **Dynamic pricing widgets:** Pricing toggles (monthly/annual) rewrite content
  without changing DOM structure. Section dimensions may change.
- **Embedded content:** Some stores embed Discord widgets, video players, or
  third-party tools that create iframes. These are opaque to DOM inspection.
- **Custom CSS themes:** Whop allows store owners to customize styling. The same
  DOM structure can look vastly different visually across stores.

---

## 8. Heading Hierarchy as Segmentation Signal

### 8.1 When It Works

Heading hierarchy (`<h1>` through `<h6>`) is a strong segmentation signal when
pages follow the HTML specification's intended outline algorithm:

- One `<h1>` per page (the product/page title)
- `<h2>` elements mark major sections (Pricing, Features, FAQ)
- `<h3>` elements mark sub-sections within those

For well-structured pages, using `<h2>` boundaries produces sections that closely
match visual perception. Our extractor's heading-delimited strategy works well
here.

### 8.2 When It Fails

**Flat heading hierarchy:** Many pages use `<h2>` for everything --- section titles,
card titles, sidebar titles. A pricing section with three `<h2>` card titles
produces three sections instead of one.

**Missing headings:** Sections defined purely by visual design (a full-bleed image
banner, a colored background strip with bullet points) may have no heading at all.
The extractor cannot find what does not exist in the DOM.

**Decorative headings:** `<h2>` or `<h3>` used for visual styling rather than
semantic structure. A testimonial card might use `<h3>` for the reviewer's name,
creating a false section boundary inside the testimonials block.

**Heading in wrong parent scope:** Our extractor uses the heading's parent element
bbox as the section boundary. If the heading is wrapped in a `<div class="heading-wrapper">`
inside a larger section container, the parent bbox captures only the heading wrapper
(perhaps 60px tall), not the full section content below it.

### 8.3 Improving Heading-Based Segmentation

A more robust approach would:

1. **Climb the DOM tree** from each heading until finding an ancestor whose height
   is at least 200px (or some minimum threshold), rather than stopping at the
   immediate parent.
2. **Use heading level** to determine scope: an `<h2>` heading's section extends
   until the next `<h2>` or end of its parent container, not just its immediate
   parent div.
3. **Cross-reference with visual cues:** If the heading's ancestor has a distinct
   background color or border, use that ancestor as the section boundary regardless
   of DOM depth.

---

## 9. Evaluation: Measuring Segmentation Quality

### 9.1 Ground Truth Collection

The **Webis-WebSeg-20** dataset provides the gold standard: 8,490 web pages with
42,450 manual segmentations (five annotators per page) [Kiesel et al., 2020]. This
dataset was designed specifically for evaluating web page segmentation algorithms.

For our domain (Whop store pages), we would need a smaller but targeted annotation
effort:

- **Sample 50-100 Whop store pages** spanning different categories and designs.
- **Have 3 annotators** draw section boundaries on screenshots.
- **Inter-annotator agreement** (Fleiss' kappa or Krippendorff's alpha on IoU)
  provides a ceiling for algorithmic accuracy.

### 9.2 Metrics

**Section-level IoU (Intersection over Union):** For each predicted section, find
the best-matching ground truth section. IoU = area of intersection / area of union.
Mean IoU across all matched pairs is the primary metric.

**Section count accuracy:** `|predicted_count - true_count| / true_count`. Measures
whether we produce approximately the right number of sections. A segmentation that
gets 7 sections when the page has 8 is more useful than one that gets 25.

**Boundary precision:** For each predicted section boundary (top/bottom y-coordinate),
measure distance to nearest ground truth boundary in pixels. Mean boundary error
in pixels directly indicates how much bbox error will propagate.

**Coverage:** Fraction of the page area covered by at least one predicted section.
Uncovered regions represent content that will be ignored by all downstream analysis.

**Fragmentation ratio:** `predicted_section_count / ground_truth_section_count`.
Values >1.5 indicate over-segmentation; values <0.7 indicate under-segmentation.

### 9.3 Automated Evaluation Without Ground Truth

When manual annotations are unavailable, proxy metrics can estimate quality:

- **Section height distribution:** Flag pages where >50% of sections are under
  200px (likely over-segmented) or where any section exceeds 50% of total page
  height (likely under-segmented).
- **Section overlap ratio:** Total overlapping area between sections / total
  section area. Should be near zero; high values indicate the deduplication
  logic is insufficient.
- **Coverage gaps:** Pixels between sections that belong to no section. Large
  gaps indicate missed sections.
- **Semantic coherence check:** Use D1 (which we already run on section crops)
  to flag crops that contain content from multiple distinct topics --- a signal
  of under-segmentation.

---

## 10. Recommendations

### 10.1 Short Term: Improve DOM Heuristics

These changes to `human/capture/sections.py` can be implemented immediately with
no new dependencies:

**A. Ancestor climbing for headings.** Replace the current "use heading's parent
bbox" logic with upward DOM traversal. For each heading, walk up the tree until
finding an ancestor whose rendered height is at least `MIN_SECTION_HEIGHT` (250px
recommended) or until reaching a semantic container (`<section>`, `<article>`,
`<main>`). This fixes the "tiny heading wrapper" problem.

```python
# Pseudocode for ancestor climbing
async def find_section_ancestor(heading_el, min_height=250):
    current = heading_el
    for _ in range(8):  # max depth to climb
        parent = await current.evaluate_handle("el => el.parentElement")
        if parent is None:
            break
        bbox = await parent.as_element().bounding_box()
        if bbox and bbox["height"] >= min_height:
            return parent, bbox
        tag = await parent.as_element().evaluate("el => el.tagName.toLowerCase()")
        if tag in ("section", "article", "main"):
            return parent, bbox
        current = parent
    return heading_el, await heading_el.bounding_box()
```

**B. Raise minimum section height.** Change `_MIN_HEIGHT_PX` from 50 to 150.
Sections under 150px are almost never visually distinct regions --- they are
usually individual headings, thin dividers, or nav bars that should be merged
with adjacent content.

**C. Merge overlapping sections.** After deduplication, add an overlap merge pass:
if two sections overlap by more than 50% of the smaller one's area, merge them
into a single section spanning both bboxes.

**D. Expand class/id keyword list for Whop.** Add Whop-specific patterns observed
in store pages: `plan`, `tier`, `checkout`, `community`, `membership`, `creator`,
`included`, `access`.

### 10.2 Medium Term: Visual Cue Integration (Lightweight VIPS)

Add visual signals from the rendered page without requiring a full VIPS
implementation or ML model:

**A. Background color segmentation.** After Playwright renders the page, sample
the background color at regular vertical intervals (every 50px) along the page
center line. Changes in background color (beyond a threshold in LAB color space)
indicate visual section boundaries.

```python
async def detect_visual_boundaries(page, screenshot_path):
    img = Image.open(screenshot_path)
    width, height = img.size
    center_x = width // 2
    colors = [img.getpixel((center_x, y))[:3] for y in range(0, height, 50)]
    # Detect color transitions exceeding threshold
    boundaries = []
    for i in range(1, len(colors)):
        delta = color_distance_lab(colors[i-1], colors[i])
        if delta > 15:  # tunable threshold
            boundaries.append(i * 50)
    return boundaries
```

**B. Whitespace gap detection.** Analyze the screenshot for horizontal bands of
empty space (all-white or all-background-color rows). Bands taller than 30px
likely indicate section boundaries. This is a simplified version of VIPS's
separator detection.

**C. Cross-reference DOM and visual boundaries.** Use DOM-detected sections as
candidates and visual boundaries as confirmation. A DOM section whose boundaries
align (within 50px) with visual boundaries gets high confidence. A DOM section
with no visual confirmation may be a false positive.

### 10.3 Medium Term: Handling SPAs

**A. Wait for hydration.** Add a post-navigation wait that checks for framework
hydration signals:
- React: `window.__NEXT_DATA__` populated, `[data-reactroot]` present
- Vue: `__vue_app__` on root element
- General: `document.readyState === 'complete'` plus network idle

**B. Computed style inspection.** For pages where semantic elements are absent,
inspect computed styles of leaf-level content containers. Elements with distinct
`background-color`, `padding` > 20px, or `margin-top` > 30px are likely section
roots, even without semantic class names.

**C. Minimum viable section set.** When all heuristics together produce fewer
than 3 sections for a page taller than 2000px, fall back to visual-only
segmentation (background color + whitespace boundaries from Section 10.2).

### 10.4 Long Term: ML-Assisted Segmentation

If the pipeline processes enough pages to justify the investment:

**A. Fine-tune MarkupLM** for section boundary classification. Training data:
50-100 Whop pages with manually annotated section boundaries. The model receives
HTML tokens with XPath embeddings and predicts a binary label (section start
boundary) for each block-level element.

**B. Distill to a lightweight classifier.** Once MarkupLM is fine-tuned, distill
its predictions into a small decision tree or gradient-boosted model that uses
easily computable features (element depth, computed height, background color
change, heading presence, class name keywords). This preserves accuracy without
requiring a transformer at inference time.

**C. Active learning loop.** Flag pages where DOM and visual segmentations
disagree. Present these to a human annotator for correction. Use corrections to
retrain the classifier, focusing on the hardest cases.

### 10.5 Configuration and Thresholds

Based on the analysis above, recommended threshold updates:

| Parameter | Current | Recommended | Rationale |
|-----------|---------|-------------|-----------|
| `_MIN_HEIGHT_PX` | 50 | 150 | Sections under 150px produce unreliable saliency crops |
| Max ancestor climb depth | 1 (parent only) | 8 | Needed for deeply nested component trees |
| Overlap merge threshold | None | 50% IoU | Prevents duplicate sections from different detection methods |
| Max sections per page | None | 15 | Over-segmentation cap; merge smallest sections if exceeded |
| Min sections for pages >2000px | None | 3 | Triggers visual fallback if DOM heuristics fail |
| Visual boundary color delta | N/A | 15 (LAB) | Threshold for background color change detection |
| Whitespace gap threshold | N/A | 30px | Minimum whitespace band to count as separator |

---

## 11. Summary of Priorities

| Priority | Change | Effort | Impact |
|----------|--------|--------|--------|
| **P0** | Raise min height to 150px | Trivial | Eliminates most over-segmentation |
| **P0** | Ancestor climbing for headings | Small | Fixes undersized heading sections |
| **P1** | Overlap merge pass | Small | Prevents duplicate sections |
| **P1** | Background color boundary detection | Medium | Catches visual-only section breaks |
| **P1** | SPA hydration wait | Small | Ensures DOM is complete before extraction |
| **P2** | Whitespace gap detection | Medium | Improves boundary accuracy |
| **P2** | Max/min section count guardrails | Small | Prevents extreme segmentation failures |
| **P2** | Whop-specific keyword expansion | Trivial | Better coverage for target pages |
| **P3** | Ground truth annotation (50 pages) | Medium | Enables quantitative evaluation |
| **P3** | MarkupLM fine-tuning | Large | Highest accuracy ceiling, highest cost |

---

## References

1. Cai, D., Yu, S., Wen, J.-R., & Ma, W.-Y. (2003). [VIPS: a Vision-based Page Segmentation Algorithm](https://www.researchgate.net/publication/243473339_VIPS_a_Vision-based_Page_Segmentation_Algorithm). Microsoft Research Technical Report, MSR-TR-2003-79.

2. Kiesel, J., Kneist, F., Meyer, L., Komlossy, K., Stein, B., & Potthast, M. (2020). [Web Page Segmentation Revisited: Evaluation Framework and Dataset](https://downloads.webis.de/publications/papers/kiesel_2020b.pdf). CIKM 2020. GitHub: [webis-de/cikm20-web-page-segmentation-revisited](https://github.com/webis-de/cikm20-web-page-segmentation-revisited-evaluation-framework-and-dataset).

3. Akpinar, M. E., & Yesilada, Y. (2013). [Vision Based Page Segmentation Algorithm: Extended and Perceived Success](https://link.springer.com/content/pdf/10.1007/978-3-319-04244-2_22.pdf). ICWE 2013.

4. Xu, Y., Li, M., Cui, L., Huang, S., Wei, F., & Zhou, M. (2020). LayoutLM: Pre-training of Text and Layout for Document Image Understanding. KDD 2020.

5. Xu, Y., Xu, Y., Lv, T., et al. (2021). [LayoutLMv2: Multi-modal Pre-training for Visually-rich Document Understanding](https://aclanthology.org/2021.acl-long.201.pdf). ACL 2021.

6. Li, J., Xu, Y., Lv, T., et al. (2022). [MarkupLM: Pre-training of Text and Markup Language for Visually-rich Document Understanding](https://aclanthology.org/2022.acl-long.420.pdf). ACL 2022.

7. Wang, X., Jiang, Y., et al. (2022). WebFormer: The Web-page Transformer for Structure Information Extraction. WWW 2022.

8. Cao, R., et al. (2024). [Hierarchical Multimodal Pre-training for Visually Rich Webpage Understanding](https://arxiv.org/pdf/2402.18262). ArXiv preprint.

9. Chen, L., et al. (2021). [WebSRC: A Dataset for Web-Based Structural Reading Comprehension](https://arxiv.org/pdf/2101.09465v1). EMNLP 2021.

10. WCXB Benchmark. (2025). [WCXB: A Multi-Type Web Content Extraction Benchmark](https://arxiv.org/pdf/2605.21097). ArXiv preprint.
