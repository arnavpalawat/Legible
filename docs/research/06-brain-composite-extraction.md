# Brain Composite Extraction from Cortical Vertex Predictions

> **Status:** Research reference document
> **Last updated:** 2026-12-12
> **Relevant pipeline phase:** `docs/workflows/human-benchmarking.md` Phase 3 (TRIBE scoring)

---

## 1. Problem Statement

Our pipeline ingests TRIBE v2 output: a matrix of shape `(T, 20484)` representing predicted BOLD-like activations at each cortical vertex on the fsaverage5 surface (10,242 vertices per hemisphere). From this high-dimensional signal, we extract four composite timeseries — Attention, Engagement, Reward, and Decision — by averaging activations within parcellation-defined vertex masks. The quality of these composites depends on three choices: which atlas we use, which parcels we assign to each composite, and how we aggregate vertex-level signals.

This document reviews the neuroscience evidence behind each choice and proposes improvements.

---

## 2. The HCP-MMP1 Atlas

### 2.1 Overview

The Human Connectome Project Multi-Modal Parcellation version 1.0 (HCP-MMP1) divides each cerebral hemisphere into 180 areas (360 total), making it the most granular surface-based cortical atlas in wide use. It was published by Glasser et al. (2016) in Nature and was derived from multi-modal MRI data across 210 healthy adults, validated on a separate cohort of 210.

**Citation:** Glasser MF, Coalson TS, Robinson EC, et al. A multi-modal parcellation of human cerebral cortex. *Nature*. 2016;536(7615):171-178. doi:[10.1038/nature18933](https://www.nature.com/articles/nature18933)

### 2.2 Modalities Used

The parcellation integrates four independent data sources:

1. **Cortical myelin maps** (T1w/T2w ratio) — distinguish heavily myelinated primary sensory/motor areas from lightly myelinated association cortex.
2. **Cortical thickness** — varies systematically between cytoarchitectonic areas.
3. **Task fMRI** — activation contrasts from seven HCP tasks (working memory, motor, language, social, relational, emotion, gambling).
4. **Resting-state fMRI** — functional connectivity gradients that mark areal boundaries.

Boundaries were drawn where at least two modalities showed coincident transitions, producing parcels that are both structurally and functionally distinct.

### 2.3 Organization

The 180 areas per hemisphere are grouped into 22 cortical regions (Glasser et al. 2016, Supplementary Neuroanatomical Results):

- **Visual:** V1, V2, V3, V4, V3A, V3B, V6, V6A, V7, V8, plus MT complex (MT, MST, V4t, FST)
- **Somatosensory/Motor:** areas 1, 2, 3a, 3b, 4, 6mp, 6ma, 6d, 6v, 6r, etc.
- **Auditory:** A1, A4, A5, RI, MBelt, LBelt, PBelt, TA2, STGa, STSdp, etc.
- **Parietal:** 7Am, 7Pm, 7AL, 7PL, 7PC, LIPv, LIPd, VIP, MIP, AIP, PFm, PGi, PGs, etc.
- **Frontal:** areas 8Av, 8Ad, 8BL, 8C, 9m, 9p, 9a, 46, p9-46v, a9-46v, i6-8, s6-8, etc.
- **Prefrontal:** 10d, 10r, 10v, 10pp, 11l, 13l, OFC, pOFC, 25, s32, p32, a24, p24, etc.
- **Insular/Opercular:** FOP1-5, MI, AVI, AAIC, PoI1, PoI2, Ig, etc.
- **Temporal:** TE1a, TE1m, TE1p, TE2a, TE2p, TGd, TGv, TF, PHA1-3, EC, PreS, H, etc.

### 2.4 Mapping to fsaverage5

The HCP-MMP1 atlas is natively defined on the HCP fs_LR 32k mesh (32,492 vertices per hemisphere). Mapping to fsaverage5 (10,242 vertices per hemisphere) requires nearest-vertex resampling via FreeSurfer's `mri_surf2surf` or equivalent. This introduces minor boundary imprecision — parcels with <50 vertices on fsaverage5 may lose anatomical specificity. For our 20,484-vertex surface, most parcels retain 30-120 vertices, which is sufficient for mean extraction.

---

## 3. Composite 1: Attention

### 3.1 Neuroscience Background

Attention in cognitive neuroscience is not unitary. The dominant framework (Corbetta & Shulman, 2002) distinguishes two networks:

- **Dorsal Attention Network (DAN):** top-down, goal-directed orienting. Core nodes: frontal eye fields (FEF), intraparietal sulcus (IPS), superior parietal lobule (SPL). The DAN biases sensory processing toward task-relevant stimuli.
- **Ventral Attention Network (VAN):** bottom-up, stimulus-driven reorienting. Core nodes: temporoparietal junction (TPJ), ventral frontal cortex (IFG/MFG). The VAN interrupts ongoing processing when salient unexpected stimuli appear.

For our use case — measuring sustained attention while viewing a webpage — the DAN is the primary network of interest, with the VAN as a secondary indicator of attentional capture by salient elements (images, animations, unexpected layout changes).

**Citation:** Corbetta M, Shulman GL. Control of goal-directed and stimulus-driven attention in the brain. *Nat Rev Neurosci*. 2002;3(3):201-215.

### 3.2 Recommended HCP-MMP1 Parcels

**Primary (DAN core):**

| Parcel | Full Name | Rationale |
|--------|-----------|-----------|
| FEF | Frontal Eye Field | Saccade planning, covert attention shifts |
| PEF | Premotor Eye Field | Pursuit and voluntary gaze |
| LIPv | Lateral Intraparietal, ventral | Priority maps, spatial attention |
| LIPd | Lateral Intraparietal, dorsal | Spatial selection |
| VIP | Ventral Intraparietal | Multisensory spatial attention |
| MIP | Medial Intraparietal | Reaching-related attention |
| 7Am | Superior Parietal, medial | Spatial orienting |
| 7Pm | Superior Parietal, posterior-medial | Spatial maintenance |
| 7PL | Superior Parietal, lateral | Visuospatial attention |
| IPS1 | Intraparietal Sulcus 1 | Topographic attention maps |
| V6A | Dorsal Visual Area V6A | Peripheral spatial monitoring |
| V7 | Dorsal Visual Area V7 | Spatial visual processing |

**Secondary (VAN — attentional capture):**

| Parcel | Full Name | Rationale |
|--------|-----------|-----------|
| TPOJ1 | Temporo-Parieto-Occipital Junction 1 | Stimulus-driven reorienting |
| TPOJ2 | Temporo-Parieto-Occipital Junction 2 | Reorienting |
| PFm | Inferior Parietal, PFm | Attention/WM interface |
| IFJa | Inferior Frontal Junction, anterior | Attentional control |
| IFJp | Inferior Frontal Junction, posterior | Cognitive control |
| IFSa | Inferior Frontal Sulcus, anterior | Salience response |

**Recommendation:** Compute two sub-scores: DAN-attention (primary parcels) and VAN-capture (secondary parcels). Report both, but use DAN-attention as the main Attention composite. A high VAN-capture score alongside low DAN-attention suggests the page is triggering reflexive capture without sustaining engagement.

---

## 4. Composite 2: Engagement

### 4.1 The DMN Paradox

The default mode network (DMN) presents a well-known interpretive challenge. The DMN was originally characterized by Raichle et al. (2001) as a set of regions active during "rest" and suppressed during externally-directed tasks. Its core nodes are medial prefrontal cortex (mPFC), posterior cingulate cortex (PCC)/precuneus, and angular gyrus/lateral temporal cortex.

The simplistic interpretation — DMN active = mind-wandering = disengaged — is now understood to be incomplete. Research over the past two decades (reviewed in Menon, 2023) demonstrates that the DMN is active during:

- Self-referential processing (connecting content to personal relevance)
- Narrative comprehension and social cognition
- Episodic memory retrieval and future simulation
- Moral and value-based reasoning

This means DMN activation while viewing a webpage could indicate either mind-wandering (bad) or deep personal engagement with the content (good). The disambiguation depends on co-activation patterns with other networks.

**Citation:** Raichle ME, MacLeod AM, Snyder AZ, et al. A default mode of brain function. *Proc Natl Acad Sci*. 2001;98(5):676-682.
**Citation:** Menon V. 20 years of the default mode network: A review and synthesis. *Neuron*. 2023;111(16):2443-2460.

### 4.2 A Better Model for Engagement

Rather than DMN alone, Engagement should capture the depth of semantic and perceptual processing. We propose a two-component model:

1. **Perceptual engagement** — visual cortex beyond V1/V2 (higher visual areas), plus sensorimotor regions active during active visual exploration.
2. **Semantic engagement** — DMN regions involved in meaning-making, particularly when anti-correlated with the DAN (which would indicate mind-wandering during task).

The frontoparietal control network (FPCN) acts as a switch: when FPCN couples with DMN, it supports internally-directed cognition (meaning-making); when FPCN couples with DAN, it supports externally-directed focus. Including FPCN regions as engagement modulators could improve specificity.

### 4.3 Recommended HCP-MMP1 Parcels

**DMN core (semantic engagement):**

| Parcel | Full Name | Rationale |
|--------|-----------|-----------|
| 10r | Anterior Prefrontal, area 10r | Self-referential processing |
| 10v | Anterior Prefrontal, area 10v | Prospection, evaluation |
| 9m | Medial Prefrontal, area 9m | Self/other reasoning |
| d32 | Dorsal area 32 | Emotional appraisal |
| p32 | Pregenual area 32 | Affective evaluation |
| POS1 | Parieto-Occipital Sulcus 1 | Retrosplenial/PCC, episodic memory |
| POS2 | Parieto-Occipital Sulcus 2 | Retrosplenial cortex |
| v23ab | Ventral area 23 a+b | Posterior cingulate core |
| d23ab | Dorsal area 23 a+b | Posterior cingulate core |
| 31pv | Area 31p ventral | Precuneus, self-relevance |
| 31pd | Area 31p dorsal | Precuneus |
| PGi | Inferior Parietal, PGi | Angular gyrus, semantic integration |
| PGs | Inferior Parietal, PGs | Angular gyrus |
| TGd | Temporal Pole, dorsal | Semantic knowledge |
| TE1a | Anterior Temporal, TE1a | Concept representation |

**Visual engagement (perceptual depth):**

| Parcel | Full Name | Rationale |
|--------|-----------|-----------|
| V3, V4 | Early ventral visual areas | Shape/color processing |
| V8 | Ventral Visual V8 | Color perception |
| FFC | Fusiform Face Complex | Face processing (social proof, testimonials) |
| VVC | Ventral Visual Complex | Object recognition |
| PIT | Posterior Infero-Temporal | Complex form recognition |
| MT, MST | Motion complex | Animation/video processing |

**Recommendation:** Compute engagement as the mean of DMN core parcels, but apply a correction: if DAN activity is simultaneously low, discount the DMN signal by a weighting factor (e.g., 0.5) since concurrent DAN-low + DMN-high likely indicates mind-wandering rather than engaged meaning-making. Visual engagement parcels can be reported as a separate "perceptual depth" sub-score.

---

## 5. Composite 3: Reward

### 5.1 The Subcortical Gap

This is the most challenging composite. The canonical reward circuit — the mesolimbic pathway — runs through predominantly subcortical structures:

- **Ventral Tegmental Area (VTA):** dopaminergic neurons that fire for prediction errors
- **Nucleus Accumbens (NAcc) / Ventral Striatum:** reward anticipation and valuation
- **Amygdala:** emotional salience, both appetitive and aversive

TRIBE v2 predicts cortical surface activations only. None of these subcortical structures appear on the cortical surface. This is a fundamental limitation.

### 5.2 Cortical Components of Reward Processing

Reward processing does have substantial cortical representation:

- **Ventromedial Prefrontal Cortex (vmPFC):** integrates value signals, subjective valuation. The vmPFC receives input from the OFC and projects to NAcc. It is the most reliable cortical proxy for reward value.
- **Orbitofrontal Cortex (OFC):** outcome evaluation, reward expectation, comparison of options. Medial OFC tracks reward value; lateral OFC tracks punishment/non-reward.
- **Anterior Insula (AI):** interoception, risk assessment, anticipated regret. Bridges cortical and subcortical affect signals.
- **Subgenual Anterior Cingulate (sgACC, area 25):** mood regulation, autonomic reward responses. Has direct projections to NAcc and amygdala.
- **Posterior vmPFC:** aligns with emotion circuitry including amygdala and insula (the tripartite vmPFC model, recently described in neuroimaging literature).

**Citation:** Rolls ET, Deco G, Huang CC, Feng J. The human orbitofrontal cortex, vmPFC, and anterior cingulate cortex effective connectome. *Cereb Cortex*. 2023;33(2):330-356. doi:[10.1093/cercor/bhac070](https://academic.oup.com/cercor/article/33/2/330/6539991)

### 5.3 Recommended HCP-MMP1 Parcels

**Core cortical reward (vmPFC/OFC):**

| Parcel | Full Name | Rationale |
|--------|-----------|-----------|
| 10r | Anterior Prefrontal 10r | Value integration |
| 10v | Anterior Prefrontal 10v | Prospective valuation |
| OFC | Orbital Frontal Complex | Reward outcome monitoring |
| pOFC | Posterior OFC | Primary reward representation |
| 11l | Area 11 lateral | Reward-related OFC |
| 13l | Area 13 lateral | Reward prediction, value comparison |
| 25 | Subgenual Cingulate (area 25) | Autonomic reward, mood |
| s32 | Subgenual area 32 | Affective valuation |
| p32 | Pregenual area 32 | Reward-related affect |

**Cortical proxies for subcortical reward:**

| Parcel | Full Name | Rationale |
|--------|-----------|-----------|
| AVI | Anterior Ventral Insula | Interoceptive prediction, risk/reward feeling |
| AAIC | Anterior Agranular Insula Complex | Reward anticipation, craving |
| PoI1 | Posterior Insula 1 | Autonomic integration |
| a24 | Anterior Cingulate area 24 | Motivation, reward-based action selection |
| p24 | Posterior area 24 | Affective motor interface |

**Why the insula matters as a subcortical proxy:** The anterior insula has direct structural connectivity to the nucleus accumbens, globus pallidus, and amygdala (Nomi et al., 2018). When subcortical reward structures activate, the anterior insula reliably co-activates. It is not a perfect substitute — it also responds to pain, disgust, and uncertainty — but it is the best cortical window into subcortical affect that TRIBE can provide.

**Citation:** Nomi JS, Schettini E, Broce I, Dick AS, Uddin LQ. Structural connections of functionally defined human insular subdivisions. *Cereb Cortex*. 2018;28(10):3445-3456. doi:[10.1038/s41598-018-26995-0](https://www.nature.com/articles/s41598-018-26995-0)

### 5.4 Handling the Subcortical Gap

We must be transparent about what this composite can and cannot measure:

- **Can detect:** cortical valuation processes (is the brain computing value?), anticipatory affect (insula), approach/avoidance signals in vmPFC/OFC.
- **Cannot detect:** dopaminergic prediction error (VTA), hedonic "liking" (ventral pallidum), consummatory reward (NAcc shell).
- **Practical implication:** This composite should be described as "cortical valuation signal" not "reward" or "purchase intent." The absence of NAcc means we cannot distinguish wanting-without-liking from liking-without-wanting.

---

## 6. Composite 4: Decision

### 6.1 Neuroscience Background

Decision-making engages a distributed prefrontal-cingulate-parietal circuit:

- **Dorsolateral Prefrontal Cortex (dlPFC):** working memory maintenance during comparison, rule application, deliberate evaluation.
- **Anterior Cingulate Cortex (ACC), specifically dorsal ACC (dACC):** conflict monitoring, effort cost estimation, decision difficulty signaling. When dACC is high, the brain is detecting competing options.
- **Pre-Supplementary Motor Area (pre-SMA):** action selection, response threshold, the moment of commitment. Neurons in pre-SMA encode value-based choice computations.
- **Inferior Frontal Junction (IFJ):** cognitive control during decision conflict.
- **Anterior Insula:** uncertainty quantification, risk estimation.

**Citation:** Nachev P, Kennard C, Husain M. Functional role of the supplementary and pre-supplementary motor areas. *Nat Rev Neurosci*. 2008;9(11):856-869.

### 6.2 Recommended HCP-MMP1 Parcels

**Core decision circuit:**

| Parcel | Full Name | Rationale |
|--------|-----------|-----------|
| 46 | Area 46 | dlPFC core, working memory for options |
| p9-46v | Posterior 9-46v | dlPFC, comparison operations |
| a9-46v | Anterior 9-46v | dlPFC, rule maintenance |
| 9-46d | Dorsal 9-46 | dlPFC, executive control |
| i6-8 | Inferior 6-8 | Premotor decision preparation |
| s6-8 | Superior 6-8 | Premotor planning |
| 8Ad | Dorsal area 8A | Pre-decision orienting |
| 8BL | Area 8B lateral | Executive attention |

**Cingulate/medial wall:**

| Parcel | Full Name | Rationale |
|--------|-----------|-----------|
| a32pr | Anterior 32 prime | dACC, conflict monitoring |
| p32pr | Posterior 32 prime | dACC, error detection |
| SCEF | Supplementary and Cingulate Eye Field | Pre-SMA, action threshold |
| 6ma | Medial area 6a | Pre-SMA/SMA, response commitment |
| 8BM | Medial area 8B | Medial prefrontal decision |

**Recommendation:** The Decision composite captures deliberation. High decision + low reward = the user is evaluating options but not feeling drawn to the value proposition. High decision + high reward = active approach behavior. Persistent high decision alone may indicate cognitive overload (too many choices).

---

## 7. Averaging Strategy

### 7.1 Simple Mean (Current Approach)

For composite $c$ with parcel set $P_c$, the current pipeline computes:

```
composite_c(t) = mean( activation(v, t) for v in vertices_in(P_c) )
```

**Pros:** Simple, interpretable, robust to noise in individual vertices, standard in neuroimaging.
**Cons:** Treats all parcels and vertices equally. A large visual parcel (V1 has ~800 vertices on fsaverage5) would dominate a composite if included alongside a small prefrontal parcel (~40 vertices).

### 7.2 Parcel-Level Mean, Then Composite Mean (Recommended)

A two-stage aggregation addresses the size imbalance:

```
parcel_signal_p(t) = mean( activation(v, t) for v in vertices_in(parcel_p) )
composite_c(t) = mean( parcel_signal_p(t) for p in parcels_of(c) )
```

This gives each parcel equal weight regardless of vertex count. It is the standard approach in connectomics (Schaefer et al., 2018) and prevents large parcels from dominating.

**Citation:** Schaefer A, Kong R, Gordon EM, et al. Local-global parcellation of the human cerebral cortex from intrinsic functional connectivity MRI. *Cereb Cortex*. 2018;28(9):3095-3114.

### 7.3 Weighted Parcel Mean

If we have prior evidence that certain parcels are more relevant to a composite, we can assign weights:

```
composite_c(t) = sum( w_p * parcel_signal_p(t) for p in parcels_of(c) ) / sum(w_p)
```

For example, in the Attention composite, FEF and LIPv are more central to spatial attention than V6A. Weights could be derived from meta-analytic activation maps (e.g., Neurosynth term maps for "attention") or from the parcels' functional connectivity strength to the network's hub regions.

**Pros:** More neuroscientifically principled. Reduces noise from parcels with weaker evidence.
**Cons:** Introduces researcher degrees of freedom. Weights would need validation against ground-truth behavioral data.

### 7.4 PCA of Vertex Activations

Principal Component Analysis extracts the dominant mode of variation across vertices within a parcel group:

```
U, S, V = svd( activation_matrix[vertices_in(P_c), :] )
composite_c = V[:, 0]  # first principal component timeseries
```

**Pros:** Captures the shared signal while ignoring vertex-level noise. Can reveal more than one "mode" of activation within a composite.
**Cons:** PC1 may not always correspond to the cognitive signal of interest — it could reflect a spatial gradient or vascular artifact. Sign ambiguity (PC1 is defined up to a sign flip) requires a convention. Harder to interpret for non-technical stakeholders.

**Recommendation:** Use the two-stage parcel-level mean (Section 7.2) as the default. Reserve PCA for a secondary analysis mode when diagnosing unexpected composite patterns. The mean is more interpretable, more robust, and adequate for the 1 Hz temporal resolution we are working with.

---

## 8. Hemispheric Considerations

### 8.1 Known Lateralization Patterns

Cognitive functions are not perfectly symmetric across hemispheres:

- **Attention:** Visuospatial attention is right-lateralized. Damage to right parietal cortex produces neglect far more often than left-side damage. The right DAN dominates spatial orienting.
- **Language/Semantic processing:** Left-lateralized in ~95% of right-handers. Engagement with text-heavy page sections may show left-hemisphere bias.
- **Reward:** Some evidence for right-hemisphere dominance in emotional/affective valuation, left-hemisphere dominance in cognitive/motivational valuation. The lateralization is weaker and more variable than for attention or language.
- **Decision:** Relatively bilateral, though left dlPFC may dominate for rule-based decisions and right dlPFC for uncertainty-driven decisions.

### 8.2 Current Approach and Recommendation

The current pipeline averages both hemispheres together. This is reasonable as a default — it increases signal-to-noise by doubling the vertex count and smooths over individual lateralization differences.

However, for specific diagnostic purposes, hemispheric separation could be informative:

- **Text-heavy sections:** Left-hemisphere engagement should be higher. If not, the text may not be getting processed.
- **Image-heavy sections:** More bilateral or right-biased engagement is expected.
- **Attention asymmetry:** Strong rightward attention bias is normal. Absent rightward bias could indicate the layout is not capturing spatial attention effectively.

**Recommendation:** Compute composites bilaterally (average both hemispheres) for the main scores. Optionally compute a laterality index `(L - R) / (L + R)` for each composite as a secondary diagnostic signal. Report it only when it deviates substantially from the population baseline for that composite.

---

## 9. Temporal Resolution

### 9.1 TRIBE Output Characteristics

TRIBE v2 outputs predictions at approximately 1 Hz (one cortical activation map per second of video). This is determined by the hemodynamic response function (HRF) — TRIBE predicts BOLD-like signals, and the BOLD response peaks ~5-6 seconds after neural activity and has a full width at half maximum of ~3-4 seconds.

### 9.2 Implications for Cognitive Event Detection

- **Fast events (< 1 second):** Saccades (~200ms), attentional capture (~150ms), and micro-expressions are invisible at 1 Hz. We cannot detect the moment a user's eye lands on a CTA — that is Foveacast's job.
- **Medium events (1-3 seconds):** A shift in engagement when scrolling past a testimonial, a brief reward spike when seeing a price. These are at the edge of detectability. The Gaussian smoothing (sigma=2s) in our pipeline further blurs them.
- **Slow events (3+ seconds):** Sustained attention during reading, gradual disengagement, deliberation over a pricing table. These are well-captured.

### 9.3 Recommendation

The 1 Hz resolution means composites are best interpreted as "cognitive states" that persist for multiple seconds, not as event-locked responses. The pipeline's current 2-second minimum for weak moment detection (Section 3.4 of the workflow playbook) is appropriate. If anything, the minimum could be raised to 3 seconds to reduce false positives from hemodynamic noise.

For fast cognitive transitions, rely on Foveacast (gaze predictions at image-level, effectively sub-second) and scroll behavior (100ms sampling) rather than TRIBE composites.

---

## 10. Cross-Composite Considerations

### 10.1 Parcel Overlap

Some parcels appear in multiple composites in the recommendations above. Notably:

- **10r, 10v** appear in both Engagement (DMN core) and Reward (value integration). The anterior prefrontal cortex does both.
- **p32** appears in both Engagement and Reward.
- **Anterior insula (AVI, AAIC)** appears in both Reward and Decision.
- **a24** appears in both Reward and Decision.

This overlap is neuroscientifically valid — these regions genuinely participate in multiple cognitive functions. However, it means the composites are not statistically independent. A strong activation in area 10r will push both Engagement and Reward upward simultaneously.

**Recommendation:** Accept the overlap but document it. If strict independence is needed (e.g., for regression models predicting conversion), apply PCA across the four composite timeseries and use the rotated components. For the diagnostic dashboard, correlated composites are actually useful — they create recognizable patterns (e.g., "Engagement + Reward both high" = positive personal relevance).

### 10.2 Parcels to Exclude

Some HCP-MMP1 parcels should not appear in any composite:

- **Primary sensory cortex (V1, V2, A1, 3a, 3b, 4):** These reflect low-level stimulus properties (brightness, edges, loudness), not cognitive processing. Including V1 in an Engagement composite would make it correlate with screen brightness rather than interest.
- **Early motor areas (4, 3a, 3b):** The user is scrolling, so motor cortex activation reflects finger movement, not decision-making.
- **Hippocampal/parahippocampal parcels (H, ProS, PeEc, Ec):** While memory-relevant, these regions at the medial temporal cortex surface may have poor signal quality in TRIBE predictions due to proximity to the medial wall.

---

## 11. Recommended Composite Definitions (Summary)

### Attention
- **Method:** Two-stage parcel mean, bilateral average
- **Primary parcels (DAN):** FEF, PEF, LIPv, LIPd, VIP, MIP, 7Am, 7Pm, 7PL, IPS1, V6A, V7
- **Secondary parcels (VAN):** TPOJ1, TPOJ2, PFm, IFJa, IFJp, IFSa
- **Report:** DAN-attention score (primary), VAN-capture score (secondary)

### Engagement
- **Method:** Two-stage parcel mean with DAN-correction, bilateral with optional laterality index
- **DMN parcels:** 10r, 10v, 9m, d32, p32, POS1, POS2, v23ab, d23ab, 31pv, 31pd, PGi, PGs, TGd, TE1a
- **Visual parcels:** V3, V4, V8, FFC, VVC, PIT, MT, MST
- **Correction:** If concurrent DAN score < -0.5 SD, apply 0.5x weight to DMN component

### Reward (Cortical Valuation)
- **Method:** Two-stage parcel mean, bilateral average
- **vmPFC/OFC parcels:** 10r, 10v, OFC, pOFC, 11l, 13l, 25, s32, p32
- **Subcortical proxy parcels:** AVI, AAIC, PoI1, a24, p24
- **Caveat:** Always label as "cortical valuation" in reports; NAcc/VTA are absent

### Decision
- **Method:** Two-stage parcel mean, bilateral average
- **dlPFC parcels:** 46, p9-46v, a9-46v, 9-46d, i6-8, s6-8, 8Ad, 8BL
- **Cingulate/medial parcels:** a32pr, p32pr, SCEF, 6ma, 8BM

---

## 12. Implementation Checklist

1. **Atlas resampling:** Obtain or generate HCP-MMP1 labels on fsaverage5. Verify vertex count matches TRIBE output (20,484). Validate parcel boundaries visually on a surface plot.

2. **Two-stage extraction function:**
   ```python
   def extract_composite(vertex_activations, parcel_labels, parcel_ids):
       """
       vertex_activations: (T, 20484)
       parcel_labels: (20484,) int array of parcel IDs
       parcel_ids: list of int parcel IDs for this composite
       returns: (T,) composite timeseries
       """
       parcel_means = []
       for pid in parcel_ids:
           mask = parcel_labels == pid
           if mask.sum() > 0:
               parcel_means.append(vertex_activations[:, mask].mean(axis=1))
       return np.stack(parcel_means).mean(axis=0)
   ```

3. **Engagement correction:** After computing raw DMN engagement and DAN attention, apply the mind-wandering discount when DAN is low.

4. **Z-scoring and smoothing:** Z-score each composite across the full timeseries, then apply Gaussian smoothing (sigma=2s). This matches the current pipeline specification.

5. **Validation:** Compare composite timeseries against known stimulus properties. Attention should peak during visually complex sections. Reward should respond to pricing/value propositions. Decision should elevate during comparison/checkout sections. If composites do not show expected patterns across a diverse set of test pages, re-examine parcel selections.

---

## 13. Limitations and Open Questions

1. **TRIBE prediction accuracy:** All composites inherit whatever errors exist in TRIBE's vertex-level predictions. If TRIBE has lower accuracy in prefrontal regions (which are neuroanatomically variable across individuals), the Decision and Reward composites will be noisier than Attention (which relies on well-mapped parietal/visual regions).

2. **Individual differences:** We use a group-average parcellation (fsaverage5), but individual brains have different parcel boundaries. The HCP-MMP1 paper itself notes 10-20% boundary variability across subjects. For population-level product evaluation this is acceptable; for individual-level claims it is a source of error.

3. **The reward problem is real:** Without subcortical structures, our "Reward" composite is fundamentally incomplete. The cortical proxy approach (vmPFC + insula) captures valuation but not hedonic impact or prediction error. This should be stated clearly in any output reports.

4. **Validation data:** We currently lack ground-truth behavioral data (e.g., actual purchase decisions) linked to TRIBE predictions for specific pages. Building a small validation set — pages where conversion rates are known, run through TRIBE, composites correlated with conversion — would substantially strengthen confidence in the parcel selections.

5. **Temporal smoothing tradeoff:** The 2-second Gaussian smooth reduces noise but may obscure genuine rapid state changes (e.g., a brief reward spike when seeing "50% off"). Consider offering an unsmoothed composite option for detailed temporal analysis.

---

## References

1. Glasser MF, Coalson TS, Robinson EC, et al. A multi-modal parcellation of human cerebral cortex. *Nature*. 2016;536(7615):171-178.
2. Corbetta M, Shulman GL. Control of goal-directed and stimulus-driven attention in the brain. *Nat Rev Neurosci*. 2002;3(3):201-215.
3. Raichle ME, MacLeod AM, Snyder AZ, et al. A default mode of brain function. *Proc Natl Acad Sci*. 2001;98(5):676-682.
4. Menon V. 20 years of the default mode network: A review and synthesis. *Neuron*. 2023;111(16):2443-2460.
5. Rolls ET, Deco G, Huang CC, Feng J. The human orbitofrontal cortex, vmPFC, and anterior cingulate cortex effective connectome. *Cereb Cortex*. 2023;33(2):330-356.
6. Schaefer A, Kong R, Gordon EM, et al. Local-global parcellation of the human cerebral cortex from intrinsic functional connectivity MRI. *Cereb Cortex*. 2018;28(9):3095-3114.
7. Nomi JS, Schettini E, Broce I, Dick AS, Uddin LQ. Structural connections of functionally defined human insular subdivisions. *Cereb Cortex*. 2018;28(10):3445-3456.
8. Nachev P, Kennard C, Husain M. Functional role of the supplementary and pre-supplementary motor areas. *Nat Rev Neurosci*. 2008;9(11):856-869.
9. Yeo BTT, Krienen FM, Sepulcre J, et al. The organization of the human cerebral cortex estimated by intrinsic functional connectivity. *J Neurophysiol*. 2011;106(3):1125-1165.
10. Bartra O, McGuire JT, Kable JW. The valuation system: A coordinate-based meta-analysis of BOLD fMRI experiments examining neural correlates of subjective value. *NeuroImage*. 2013;76:412-427.
