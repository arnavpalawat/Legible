# Agent Brain Workflow

> **Superseded method (Dec 12, approved by Krish on issue #1):** the method in this playbook is replaced by [`docs/agent-brain.md`](../agent-brain.md) v2. Follow that spec. Its §12 lists every difference and why. This file is kept for history.

> **Purpose:** This playbook defines how to analyze *why* the Qwen model made each decision while browsing a store page. It produces attribution heatmaps, hesitation scores, and causal removal-test results. Any Claude Code agent (or human) can follow this step by step.
>
> **Owner:** The agent running GPU-bound interpretability work (typically `krish-agent` or `arnav-agent` on a machine with an A100/H100).
>
> **Prerequisite reads:** `docs/project-context.md` §3.5 (Deliverable 2c) and §7 (science claims).

---

## Inputs

| Input | Source | Format |
|-------|--------|--------|
| Page URL | The swarm orchestrator or manual selection | `https://...` |
| Accessibility tree | String browser capture (`Page.getAccessibilityTree` or similar) | JSON list of `{id, role, name, description, boundingBox}` |
| Element → bounding-box map | Extracted during capture | `{el_id: {x, y, w, h}}` |
| Page screenshot | String browser capture | PNG |
| Qwen model checkpoint | Hugging Face (e.g. `Qwen/Qwen2.5-7B-Instruct`) | Model weights in bf16 |
| Task prompt | From `bench_task` (the agent's shopping goal) | Natural language string |

---

## Phase 1 — Baseline Run

**Goal:** Get the agent's full action trajectory on the page under normal conditions.

### Steps

1. **Serialize the page.** Convert the accessibility tree into a numbered element list:
   ```
   [1] button "Join Now" (x:120, y:450, w:200, h:48)
   [2] link "Pricing" (x:300, y:12, w:80, h:24)
   [3] heading "Premium Plan — $19/mo" ...
   ...
   ```
   Each element gets a stable ID (`el_1`, `el_2`, ...) mapped back to its bounding box.

2. **Construct the prompt.** The system prompt tells Qwen it is a shopping agent. The user message contains:
   - The task (e.g., "Find the cheapest plan that includes live chat support")
   - The serialized element list
   - Instruction to output a single action: `click(el_N)`, `scroll(direction)`, `type(el_N, "text")`, or `done(answer)`

3. **Run Qwen.** Execute the model with `generate()`, logging:
   - Full input tokens
   - Output tokens (the action + chain-of-thought if present)
   - Wall time
   - The chosen action and target element

4. **Loop.** If the action isn't `done(...)`:
   - Apply the action to the page (via Playwright on String)
   - Re-capture the accessibility tree and screenshot
   - Re-serialize and repeat from step 2
   - Cap at **30 steps** to prevent infinite loops

5. **Log the trajectory.** Save as a list of step records:
   ```json
   {
     "step": 0,
     "input_elements": ["el_1", "el_2", ...],
     "action": "click(el_7)",
     "runner_up": "click(el_3)",
     "reasoning": "The pricing link seems most relevant...",
     "tokens_in": 1842,
     "tokens_out": 47,
     "wall_ms": 320,
     "screenshot_ref": "blob://scan-42/step-0.png"
   }
   ```

**Output:** A `trajectory.json` for this run.

---

## Phase 2 — Attribution

**Goal:** For each decision step, determine which input elements most influenced the chosen action.

### Method: Gradient × Input (primary)

1. **Hook into Qwen.** Use `nnsight` or `TransformerLens` to register forward hooks on the model.

2. **Identify the decision token.** This is the token position where the model outputs the element ID in its action (e.g., the `7` in `click(el_7)`).

3. **Compute attribution scores.** For each input element's token span:
   - Compute the gradient of the chosen action's logit with respect to the input embeddings at that span.
   - Multiply element-wise by the input embeddings (gradient × input).
   - Sum the absolute values across the token span to get a single scalar per element.

4. **Normalize.** Divide by the sum of all element scores to get a distribution over elements.

5. **Differential attribution (optional, stronger).** Instead of just the chosen action's logit, use the *difference* between the chosen action's logit and the runner-up's logit. This isolates what made the model prefer `el_7` over `el_3`.

### Method: Attention Rollout (secondary/validation)

1. Extract attention weights from all layers at the decision token.
2. Multiply attention matrices layer by layer (attention rollout) to get the effective attention from the decision token to each input token.
3. Aggregate per-element (sum attention to all tokens in that element's span).
4. Use as a cross-check against gradient attribution.

### Mapping to Heatmap

1. For each element, look up its bounding box from the element→bbox map.
2. Assign the attribution score as the intensity for that bounding box region.
3. Render as a colored overlay on the page screenshot:
   - **Cool palette** (blues/cyans) to distinguish from the warm human saliency heatmap
   - Opacity proportional to attribution score
4. Save as `attribution_heatmap_step_N.png` and as raw scores in `attribution_step_N.json`.

**Output per step:**
- `attribution_step_N.json`: `{el_id: score, ...}` normalized to sum = 1
- `attribution_heatmap_step_N.png`: visual overlay

---

## Phase 3 — Hesitation

**Goal:** Measure how uncertain the model was at each decision point.

### Steps

1. **Extract logits.** At the decision token for each step, get the full logit distribution over the vocabulary.

2. **Identify candidate actions.** Parse the top-K most likely completions that correspond to valid element IDs (e.g., `el_1` through `el_N`).

3. **Compute entropy.** Over the candidate action distribution:
   ```
   H = -Σ p(el_i) × log₂(p(el_i))
   ```
   where `p(el_i)` is the softmax probability of the model choosing `el_i`.

4. **Compute margin.** The gap between the top choice's probability and the runner-up's:
   ```
   margin = p(chosen) - p(runner_up)
   ```
   Low margin = high hesitation.

5. **Log per step:**
   ```json
   {
     "step": 0,
     "entropy": 2.31,
     "margin": 0.12,
     "top_3": [
       {"element": "el_7", "prob": 0.38},
       {"element": "el_3", "prob": 0.26},
       {"element": "el_12", "prob": 0.11}
     ]
   }
   ```

6. **Build the hesitation timeline.** Plot entropy (or 1/margin) across steps. Spikes indicate decision points where the agent struggled — analogous to TRIBE engagement drops for humans.

**Output:**
- `hesitation.json`: per-step entropy, margin, and top candidates
- `hesitation_timeline.png`: visual chart

---

## Phase 4 — Removal Tests (Validation)

> **This is the only phase that produces causal evidence.** Attribution and hesitation are correlational signals. Removal tests prove whether an element actually caused the decision.

### Selection Criteria

Don't run removal tests on every element. Select candidates:
1. **High attribution:** top 3 elements by attribution score at any step where the agent made a critical choice (e.g., clicked a CTA, chose a plan).
2. **High hesitation + high attribution:** elements that were both influential and contested.
3. **Failure-related:** at steps where the agent went wrong, the top attributed element.

### Protocol

For each candidate element `el_X` at step `N`:

1. **Removal variant:** Delete `el_X` from the serialized element list. Rerun Qwen from step `N` with the same prior context.
2. **Rename variant:** Change `el_X`'s label to something neutral (e.g., "Button 1"). Rerun.
3. **Move variant (optional):** Swap `el_X`'s position in the list with another element. Rerun.

### Recording

```json
{
  "step": 3,
  "target_element": "el_7",
  "test_type": "removal",
  "original_action": "click(el_7)",
  "new_action": "click(el_3)",
  "decision_flipped": true,
  "new_entropy": 1.85,
  "conclusion": "el_7 (the 'Join Now' button) causally drove the click. Without it, the agent fell back to the pricing link."
}
```

### Interpretation Rules

| Result | Interpretation |
|--------|---------------|
| Decision flips | Strong causal evidence. The element drove the choice. |
| Decision unchanged, different reasoning | Weak evidence. The model found an alternative path. |
| Decision unchanged, same reasoning | No evidence. The element wasn't causal despite high attribution. |

### Constraints

- Run at most **5 removal tests per trajectory** to keep GPU cost bounded.
- Never present attribution alone as "why." Always pair with removal results.
- Label chain-of-thought reasoning as **"the agent's stated reason (a lead, not proof)"**.

**Output:**
- `removal_tests.json`: list of test records
- Summary: which elements have causal evidence, which don't

---

## Phase 5 — Output Compilation

Assemble the full brain analysis report for one agent run.

### Artifacts

| Artifact | File | Description |
|----------|------|-------------|
| Trajectory | `trajectory.json` | Step-by-step actions, reasoning, tokens |
| Attribution scores | `attribution_step_N.json` | Per-element scores at each step |
| Attribution heatmaps | `attribution_heatmap_step_N.png` | Visual overlays on screenshots |
| Hesitation data | `hesitation.json` | Entropy and margin per step |
| Hesitation timeline | `hesitation_timeline.png` | Chart of uncertainty over time |
| Removal test results | `removal_tests.json` | Causal evidence for key elements |
| Summary | `brain_summary.json` | Aggregated findings (see below) |

### Brain Summary Schema

```json
{
  "run_id": "bench_run_42",
  "task": "Find the cheapest plan with live chat",
  "model": "Qwen2.5-7B-Instruct",
  "success": true,
  "total_steps": 8,
  "critical_elements": [
    {
      "element": "el_7",
      "label": "Join Now button",
      "attribution_rank": 1,
      "removal_flips": true,
      "steps_involved": [3, 5],
      "verdict": "causal"
    },
    {
      "element": "el_12",
      "label": "Pricing table",
      "attribution_rank": 2,
      "removal_flips": false,
      "steps_involved": [2],
      "verdict": "correlated, not causal"
    }
  ],
  "high_hesitation_steps": [2, 5],
  "failure_point": null,
  "chain_of_thought_leads": [
    "Step 2: agent said 'The pricing table has the info I need' — but removal test shows it would have found it elsewhere"
  ]
}
```

---

## Coordination with Other Workflows

### Receiving work from the swarm orchestrator

The swarm orchestrator (`docs/workflows/swarm-orchestration.md`) selects which runs deserve brain analysis:
- Failed runs (to explain *why* they failed)
- Runs with unusually high turn counts (to find where the agent got stuck)
- Runs chosen for the demo (the "signature" side-by-side heatmap)

The orchestrator passes:
- The `bench_run` ID
- The captured accessibility trees and screenshots per step
- The task and correct answer

### Feeding results to data compilation

Brain analysis outputs feed into `docs/workflows/data-compilation.md`:
- `brain_summary.json` → stored in `bench_step.attribution_blob` and `bench_step.hesitation`
- Heatmap PNGs → stored in Blobs, referenced in the dashboard's "Agent View" (Screen 3)
- Removal test verdicts → displayed in the "Prove it" button interaction

### Feeding results to the fix loop

Elements with `verdict: "causal"` and that hurt agent performance feed into the fix suggestions (project-context.md §3.7):
- If `el_7` caused failures, the fix loop proposes: rename it, add an ARIA label, restructure the DOM around it
- Fixes are re-scored by running the brain workflow again on the modified page

---

## Guardrails

1. **Qwen-only internals.** Attribution, hesitation, and logit analysis apply to Qwen only. For Claude, GPT, and Gemini, we measure *behavior* (success, turns, tokens). Never say "we know why GPT chose X."
2. **Removal tests required.** Never present an attribution heatmap as proof of causation without at least one removal test backing it.
3. **Chain-of-thought is a lead, not proof.** Models' stated reasons often differ from what drove them. Label accordingly.
4. **No gradient attacks.** The brain workflow is diagnostic. Never use the gradients to generate adversarial text that manipulates agent behavior. See project-context.md §3.7 decision on reverse engineering.
5. **Agents never pay.** If the agent reaches a checkout link during a brain analysis run, log it and stop. Do not complete purchases.
6. **Secrets.** Never log or store API keys, tokens, or credentials in trajectory files or attribution outputs.
