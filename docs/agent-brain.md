# Agent brain (deliverable 2c): design

Owner: Krish. Status: **design, nothing built yet.** This expands `project-context.md` §3.5. Anything marked *unverified* is an assumption we test before building on it.

## 1. What it answers

For one decision by the Qwen shopping agent on a store page:

1. **What were its options, and how sure was it?** We score every element it could have chosen. The scores give **hesitation**: high when two or more options score close together.
2. **Which page elements moved the choice?** This is **attribution**. We draw it as a heatmap over the page screenshot. Elements that pushed toward the chosen option are one colour; elements that pushed toward the runner-up are another.
3. **Is that true?** This is the **removal test**. Delete the top elements, rerun, and see whether the choice flips. Only removal results count as evidence. The heatmap is a lead.

Pitch wording follows §7: "which elements drove the model's choice, confirmed by removal tests". Never say "what the agent saw", "what it was thinking", or anything about closed models' internals.

## 2. Two passes: run fast, explain afterwards

| Pass | Engine | Does | Gradients |
|---|---|---|---|
| **Run** | Qwen on vLLM | Shops the store (Playwright, DOM channel). Logs every step exactly | No |
| **Explain** | Same weights on HF `transformers` | Replays a logged step's exact prompt, then scores options, attributes and runs removal tests | Yes |

Why split: no hooks slow the runs, and we can re-explain any logged step later. Only the steps we care about (wrong turns, high hesitation, demo steps) get the expensive pass.

**Check (unverified):** vLLM and HF numerics differ slightly. In the explain pass, confirm HF's top option matches the action the run actually took. If it doesn't, mark the step "not reproduced" and leave it out.

## 3. What the agent sees and does

- **Observation:** the accessibility tree, one element per line, each with a short stable ID:
  ```
  [e12] button "Join — $29/mo"
  [e13] button "Join annual — $249/yr"
  [e14] link "Refund policy"
  ```
- **The step log** stores, per element: its ID, its **character span in the prompt**, its bounding box, and whether it was visible on screen. It also stores the full prompt string and a screenshot.
- **Text-only, not vision.** Attribution maps cleanly to elements through the spans. Screenshot patches would make that much harder.
- **Action first, no reasoning before it.** The output is `click(e13)`, then optionally a one-line reason *after* the action.
  - Why: if the model reasons first, the action depends mostly on its own reasoning text, and the attribution lands there instead of on the page.
  - Cost: this probably lowers Qwen's success rate. **Unverified, and the biggest risk; see §8.**
- Qwen3-style "thinking" is off for the same reason.

## 4. Option scores and hesitation

- **Candidates:** all interactive elements on the page, plus `scroll` and `done`.
- **Score:** for each candidate, the log-probability of its full action string (`click(e13)`) given the prompt.
  - Element IDs span several tokens, so we score whole strings, not one token.
  - Compute the prompt's KV cache once, then score all candidates in one batch. This is a forward pass only, so it's cheap.
- **Distribution:** softmax over the candidate scores gives p(option).
- **Hesitation** = entropy of p ÷ log(number of candidates), from 0 (certain) to 1 (uniform). Also report the **margin**: top score minus runner-up.
- **Agent funnel tie-in:** hesitation per step over a run gives the hesitation chart in the Agent view (§4 of project-context). A spike marks the agent's counterpart to a human engagement drop.

## 5. Attribution: the heatmap

- **Target:** score(chosen) − score(runner-up). Contrastive, so the map answers "why this and not that", not "why anything at all".
- **Method:**
  - **Default: gradient × input** on the input embeddings. One backward pass per step.
  - **Demo and hero steps: integrated gradients** (about 16–32 steps from a zero or pad baseline). More reliable, and about 20× the cost.
  - **Dropped: attention rollout.** It was designed for encoder models, it's unsigned, and attention weights are a weak signal of influence in decoder LLMs. It doesn't earn its place.
- **Per element:** sum the signed token scores over the element's token span. Token spans come from the tokenizer's `offset_mapping` plus the character spans in the step log.
  - Positive means pushed toward the chosen option. Negative means pushed toward the runner-up.
- **Also report** the share of attribution from the task text, the step history and the page. ("This decision came 70% from the page and 30% from the task wording.")
- **Heatmap:** element scores are painted onto their bounding boxes on the screenshot. Elements that aren't visible go in a side list.
  - **Flag** any invisible element with high attribution. That's an agent driven by content a human can't see, which is exactly what the "no hidden content" rule is about.
- **Memory (unverified):** an 8B model in bf16 is about 16 GB of weights. A backward pass over a prompt of about 6k tokens, with gradient checkpointing, should fit on one 80 GB GPU. Test before relying on it.

## 6. Removal tests: the proof

- **Single test ("Prove it" button):** remove a set of elements from the serialized tree, re-score the candidates (forward pass only), and report whether the choice flipped and how much the margin moved.
  - Removal variants: delete the line; blank its text (keep the role); swap its position with a neighbour.
- **Faithfulness check per store (the number we quote):**
  - Remove the top-k attributed elements, compared with k random elements. Use k = 1, 3, 5, averaged over many steps.
  - **Never remove the chosen element or the runner-up.** That flips the choice trivially and proves nothing.
  - Quote it like this: "Removing the 3 elements our map ranked highest flipped the choice in X% of steps; removing 3 random elements, Y%." If X isn't clearly above Y, the heatmaps aren't trustworthy on that store, and we say so.
- **Limit:** removing a line from the tree isn't the same as changing the real page (layout and visibility change too). Real fixes are tested by the fix loop (§3.7): edit the actual page, re-render it, and rerun the full agent.

## 7. Carrying it over to closed models

The internals are Qwen-only. The path:

1. Qwen attribution and removal find a candidate cause, e.g. "the monthly and annual buttons have near-identical labels".
2. A readable page edit fixes it (§3.7).
3. WhopBench measures before and after on Claude, GPT and Gemini.

The claim is only the measured one: "fixes found through the open model also cut turns for Claude and GPT", with the numbers.

## 8. Build order (each step is usable on its own)

| # | Step | Gate / output |
|---|---|---|
| 0 | **Spike: can Qwen shop action-first?** Qwen 8B on vLLM, 5 WhopBench tasks, DOM channel, no reasoning before actions | Success rate. If it's too low, use the fallback below |
| 1 | Step log + replay in HF, top-option match check | Reproduction rate (target: nearly every step) |
| 2 | Option scores + hesitation (forward only) | Hesitation chart for a run |
| 3 | Gradient × input per element + screenshot heatmap | Heatmap JSON + image |
| 4 | Removal tests + top-k vs random check | The per-store faithfulness number |
| 5 | Integrated gradients for hero steps; app hookup | Demo screens |
| 6 | *Optional:* logit lens (the layer where the choice forms) | Only if 0–5 are done |

**Fallback if step 0 fails: single-decision probes.** Skip full runs. Show Qwen one store page plus one task ("pick a plan for a student on a budget") and explain that single choice. It's cleaner to attribute, needs no browsing loop, and is enough for the 1:30–2:05 demo beat. Pre-compute these either way.

## 9. Output format (per explained step)

```json
{
  "run_id": "…", "step": 4, "url": "…", "screenshot": "…png",
  "task": "…", "action": "click(e13)", "reproduced": true,
  "candidates": [{"id": "e13", "logp": -0.4, "p": 0.67}, {"id": "e12", "logp": -1.2, "p": 0.30}],
  "hesitation": 0.41, "margin": 0.8, "runner_up": "e12",
  "attribution_method": "grad_x_input",
  "elements": [{"id": "e14", "score": 0.22, "bbox": [x, y, w, h], "visible": true}],
  "context_share": {"task": 0.18, "history": 0.07, "page": 0.75},
  "removal_tests": [{"removed": ["e14", "e9"], "mode": "delete", "flipped": true, "new_choice": "e12", "margin_delta": -1.1}]
}
```

## 10. Where it runs

- One rented 80 GB GPU (A100/H100) runs both vLLM (Qwen runs) and HF (explain), sharing memory. The same box could also serve TRIBE.
- Code lives in `brain/` (Python): `runner/` (Playwright + vLLM agent loop and step logs), `explain/` (scoring, attribution, removal), `api/` (returns the JSON above to the app).
- **Traffic:** our runs only touch stores whose owner agreed, or our own copies (§3.4 consent rules). The rate is capped.

## 11. Open questions

1. **GPU spend:** which provider and what budget? Nothing gets rented without an explicit go.
2. **Qwen variant:** an 8B text model, non-thinking. Check which version is current before committing to one.
3. **Runner:** does the brain use its own Qwen runner (proposed here), or the swarm's traces? The swarm runs on String; it would have to log the exact prompt and element spans for us to reuse them.
