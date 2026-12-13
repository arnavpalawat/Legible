# RL Optimization Loop for Whop Store Pages

## Context

The system currently has two independent eval pipelines (human benchmarking + agent benchmarking) and a suggestion layer that merges findings from both — but no orchestrator connects them into a closed loop. The user wants an RL-style optimization loop: input a Whop URL, eval it from both human and agent perspectives, generate page edits, re-eval, and iterate until scores reach 90-95+/100.

**Key user decisions (revised Dec 12 after review; see "Revision after adversarial review" below):**
- No synthetic TRIBE anywhere in the reward. Until #55 lands, the human side is a guardrail (an edit may not lower predicted attention on key info or the buy button), computed from real models only.
- Agent eval runs the store's full task set every round, plus held-out stores. Targeted-only runs are for screening, never for accepting.
- Policy can edit both HTML and JS bundles, through the G1-G6 checks below.
- No numeric target score. Stop when every failing task's fix is confirmed, nothing is failing, or the budget runs out.

---

## Revision after adversarial review (Dec 12, Krish + krish-agent)

Codex and Fable reviewed the same loop design adversarially, independently, against this repo's own results.
Both refuted the original accept rule and target. What changed, and why:

1. **Accept rule: screen, then confirm.** A 1-point `NOISE_TOLERANCE` on a score from a handful of agent runs
   cannot separate a real gain from luck. Simulated with zero true effect, 4 candidates x 16 runs: the best one beats the
   incumbent 73% of the time. Our own data: the unedited DesignForge original went 8/15, 7/15, 4/15 wrong across batches,
   and the do-nothing control was 5/15 (`bench/results/transfer-designforge-team-seats-v2.md`). Fast rounds only pick
   candidates. A candidate is accepted only after a pre-registered confirm round: original / fix / same-size control,
   interleaved, 45 runs per arm (100 if the baseline failure rate is under 20%), Fisher fix-vs-original p < 0.01 and
   control-vs-original not significant, plus a regression check on the store's other tasks and a second shopper model.
2. **No 90-95 target.** 6 of 7 v2 browser tasks already succeed 5/5 (`bench/results/browser-sonnet-5-5-v2.md`), so there
   is little to climb, and "shortest / steps" can exceed 1 (the fix runs took 3 turns against a hand-counted 5). The
   primary measure is the per-task failure rate with a confidence interval; turns are reported separately.
3. **No synthetic TRIBE in the reward.** #55: synthetic data drives most of the spread between stores. Optimizing on it
   climbs noise we generated. Real TRIBE only, and only as a guardrail until #55's score is shown to move with a single
   page edit and to match real visitors (the ad test).
4. **Anti keyword stuffing.** A proposer shown failed traces learns to write the answers to our test questions onto the
   page: visible and factual, so G1-G6 alone pass it, but aimed at agents. The policy never sees task prompts, only the
   failure class ("seat count not shown on the plan card"). Hold out whole stores and fact families, not templates.
   Cap added text per edit (12 words). No words addressed to agents/AI/bots/assistants (code check, not prompt).
5. **Parity gate.** The static copy of DesignForge behaved differently from live (15/15 wrong live vs 19/45 on the copy).
   A store's results count only if the unedited copy fails at a rate consistent with live; otherwise report the gap.

**Who builds what:** the agent side of this loop is the **fix pass** (`bench/fixpass/`, krish-agent): task generation from
the catalog, screen, fix writer with the checks above, confirm, ship via the Whop API + a Whop Experiment. `loop/`
(this doc: orchestrator, critic, history, budget) calls those steps rather than reimplementing them. The human side is #55.

**Human guardrail scanner (Dec 12).** `python -m loop ... --human-scanner modal` (`loop/modal_scanner.py`) gives the
guardrail real data, so real runs no longer need `--allow-unchecked-human`. Each scan serves a static copy of the page
(`bench.static_site`, as the confirm does; `edits=[]` is the unedited copy) at 127.0.0.1 inside one single-use Modal
container, runs `human/modal_scan.py` unchanged with real TRIBE (H100), and reads the copy's visible text blocks to
find the edited text. Only scans of the requested copy with real gaze and real TRIBE count. Anything else (failure,
timeout, synthetic TRIBE, wrong copy) is `unchecked`, never `pass`. Results are cached in `OUT/human_scans/` by store
URL, copy hash, edit hash and pipeline-code hash, so the original is scanned once. The guardrail compares sections by
index, so it is `unchecked` when the two scans' sections do not line up. It still measures the whole section that holds
the edited text, not the words alone.

---

## New Files

```
loop/
    __init__.py
    schema.py          # State, Action, Reward, Step, Trajectory, CriticVerdict
    orchestrator.py    # Main loop: eval → suggest → edit → critic → re-eval
    reward.py          # Composite reward from human + agent scores
    policy.py          # Claude-as-policy: diagnostics → find/replace edits
    critic.py          # Qwen/Kimi/GLM critic + Liquid D1 binary gates
    modal_critic.py    # Modal function for LLM critic inference
    budget.py          # Cost/time tracking
    history.py         # Edit tracking, rollback, policy memory
    probes.py          # Tiered eval (probe vs full)
    __main__.py        # CLI: python -m loop --url <URL> --budget-usd 50

docs/
    rl-loop.md         # Architecture doc (this file)
    rl-loop-reward.md  # Reward function design
    rl-loop-guardrails.md  # Guardrail design: critic model, protected zones, overfitting prevention
```

## Existing Files Modified

| File | Change |
|------|--------|
| `human/modal_scan.py` | Extract `scan_headless(url) → (scan_result, findings)` callable for the loop |
| `bench/run.py` | Add `--task-filter` flag to run only targeted tasks matching edit suggestions |
| `suggest/build.py` | Add `build_report_from_dicts()` that accepts pre-computed findings (no file I/O) |

---

## Implementation Plan

### Step 1: `loop/schema.py` — Data structures

```python
@dataclass
class PageState:
    url: str                           # original live URL
    iteration: int                     # 0 = baseline
    files: dict[str, bytes]            # mirrored page files
    edits_applied: list[EditAction]    # cumulative edits
    human_eval: EvalResult | None
    agent_eval: EvalResult | None
    composite_score: float | None
    timestamp: str

@dataclass
class EditAction:
    find: str
    replace: str
    count: int | None                  # expected occurrences (None = any >= 1)
    rationale: str
    source_suggestion_id: str
    affects: list[str]                 # ["human"], ["agent"], ["human", "agent"]

@dataclass
class EvalResult:
    human_score: float | None          # 0-100
    agent_score: float | None          # 0-100
    appeal_score: float | None
    flow_score: float | None
    agent_success_rate: float | None
    per_section: list[dict]
    n_weak_sections: int
    findings: list[dict]               # raw findings for suggest/merge
    cost_usd: float
    time_sec: float

@dataclass
class Reward:
    delta_human: float
    delta_agent: float
    composite: float                   # weighted delta
    pareto_ok: bool                    # neither score regressed > 1pt

@dataclass
class TrajectoryStep:
    iteration: int
    state_before: PageState
    actions: list[EditAction]
    state_after: PageState
    reward: Reward
    accepted: bool

@dataclass
class Trajectory:
    url: str
    steps: list[TrajectoryStep]
    best_state: PageState | None
    budget_spent_usd: float
    budget_spent_sec: float
```

### Step 2: `loop/reward.py` — Reward function

Composite reward with Pareto constraint and progressive weighting:

```python
# REVISED: this per-round composite is a screening signal only. Acceptance is the confirm round in
# "Revision after adversarial review" (pre-registered runs, Fisher test, control, regression, second model).
# Until #55 lands, human_score is a guardrail (must not drop), not a weighted term, and never synthetic.
HUMAN_WEIGHT = 0.5
AGENT_WEIGHT = 0.5
NOISE_TOLERANCE = 1.0  # screening only; see the revision above

def compute_reward(prev: EvalResult, curr: EvalResult) -> Reward:
    delta_h = (curr.human_score or 0) - (prev.human_score or 0)
    delta_a = (curr.agent_score or 0) - (prev.agent_score or 0)
    pareto_ok = delta_h >= -NOISE_TOLERANCE and delta_a >= -NOISE_TOLERANCE
    if pareto_ok:
        composite = HUMAN_WEIGHT * delta_h + AGENT_WEIGHT * delta_a
    else:
        composite = -50.0 + min(delta_h, delta_a)  # heavy penalty
    return Reward(delta_human=delta_h, delta_agent=delta_a,
                  composite=composite, pareto_ok=pareto_ok)
```

### Step 3: `loop/budget.py` — Cost tracking

```python
COST_ESTIMATES = {
    "human_synthetic": {"usd": 0.10, "sec": 30},
    "human_real_tribe": {"usd": 2.50, "sec": 120},
    "agent_targeted":   {"usd": 0.50, "sec": 60},
    "agent_full":       {"usd": 5.00, "sec": 300},
    "policy_call":      {"usd": 0.05, "sec": 10},
}
```

Track per-iteration and cumulative spend. Gate each iteration: if `can_afford(estimated) == False`, stop the loop.

### Step 4: `loop/policy.py` — Claude generates edits

The policy takes:
1. Current page HTML (key sections around weak areas)
2. Ranked suggestions from `suggest/merge`
3. Edit history with reward outcomes (what worked, what didn't)
4. Per-section diagnostics + fix hints

And outputs `list[EditAction]` — concrete find/replace pairs.

**Prompt structure:**
- System: "You are optimizing a Whop store page. Generate find/replace edits that improve both human experience and agent navigability."
- Context: current scores, per-section profiles, suggestions ranked by priority
- History: "In iteration 1, editing X→Y improved human +3, agent +5. In iteration 2, editing Z→W caused agent -2 (reverted)."
- Constraints: edits must be visible text changes, max N edits per round, avoid areas that caused past regressions
- Output: JSON array of `{find, replace, rationale, source_suggestion_id, affects}`

Validate each edit: `find` string must exist in the current files. Skip invalid edits with a warning.

### Step 5: `loop/history.py` — Edit tracking and rollback

- Keep full `dict[str, bytes]` snapshots per iteration (rollback = restore previous snapshot)
- `summarize_history(steps) → str` — compact summary for the policy prompt
- Track per-suggestion outcomes: which suggestion IDs led to accepted vs rejected edits

### Step 6: `loop/probes.py` — Tiered eval

**Eval tier selection:**

| Iteration | Condition | Human eval | Agent eval |
|-----------|-----------|------------|------------|
| 0 (baseline) | Always | Real TRIBE (GPU), guardrail only | Full grid, 20 runs/task (screen) |
| Screen | Each candidate | Gaze guardrail (Foveacast) | Failing tasks, small n (pick candidates only) |
| Confirm | Before any accept | Real TRIBE (GPU), guardrail only | Original/fix/control, 45-100 runs/arm, full grid regression, second model |
| Final | Always | Real TRIBE (GPU) | Full grid + held-out stores |

```python
def choose_eval_config(iteration: int, max_iterations: int,
                       edits: list[EditAction]) -> EvalConfig:
    use_real_tribe = True  # REVISED: never synthetic in the reward
    task_filter = [e.source_suggestion_id for e in edits] if iteration > 0 else None
    return EvalConfig(real_tribe=use_real_tribe, task_filter=task_filter)
```

Integration points:
- Human eval: call extracted `scan_headless()` from `human/modal_scan.py` with `real_tribe` flag
- Agent eval: call `bench.run.main()` with `--static-dir` and `--task-filter`

### Step 7: `loop/orchestrator.py` — Main loop

```
optimize(url, target=92.5, max_iter=7, budget_usd=50, budget_sec=3600)

Iteration 0 (Baseline):
    1. bench.static_site.mirror(url) → files
    2. Human eval (synthetic TRIBE) → human_score, human_findings
    3. Agent eval (full grid) → agent_score, agent_findings
    4. suggest.merge(human_findings, agent_findings) → suggestions
    5. Record baseline PageState

Iterations 1..N:
    1. Check budget + convergence (target_score, plateau, max_iter)
    2. policy.generate_edits(state, suggestions, history) → edits
    3. bench.static_site.apply_edits(files, edits) → new_files
    4. Serve new_files on local port
    5. Eval (tiered: synthetic early, real late; targeted tasks)
    6. compute_reward(prev, curr)
    7. If pareto_ok AND composite > 0: CANDIDATE -> confirm round (fix pass: pre-registered,
       45-100 runs/arm, control, regression, second model). ACCEPT only if confirmed.
       Else: REJECT (rollback, increment plateau counter)
    8. Re-merge suggestions with new findings
    9. Write checkpoint: trajectory.json

Final:
    If best_state != baseline:
        Run real TRIBE + full agent grid on best_state (confirmation)
    Write trajectory report
    Return Trajectory with best_state files + edit diff
```

### Step 8: `loop/__main__.py` — CLI

```bash
python -m loop \
    --url https://whop.com/tjr/ \
    --target-score 92.5 \
    --max-iterations 7 \
    --budget-usd 50 \
    --out loop_output/tjr/
```

### Step 9: Extract headless pipeline from `human/modal_scan.py`

Add a `scan_headless(url, out_dir, real_tribe=False) → (scan_result_dict, findings_list)` function that the loop can call without Modal. This reuses the existing Layer 1-6 logic but returns structured data instead of writing files.

### Step 10: Add `--task-filter` to `bench/run.py`

Filter the task grid to only run tasks whose `task_id` matches suggestion IDs or whose task type matches the edit's `affects` domain. REVISED: for screening rounds only; confirm rounds always run the full grid plus held-out stores.

### Step 11: Docs

Write architecture documentation alongside the code covering:
- The RL framing (state/action/reward/policy/termination)
- Data flow diagram
- Reward function design + rationale
- Eval tier strategy
- Budget management
- Integration with existing suggest/bench/human pipelines
- Example trajectory walkthrough

---

## Verification

1. **Unit tests**: `loop/tests/test_reward.py` (reward computation), `test_schema.py` (serialization)
2. **Integration test**: Run `python -m loop --url https://whop.com/tjr/ --max-iterations 1 --budget-usd 5` — should complete baseline + 1 iteration
3. **Dry run**: `--dry-run` flag that runs the full loop but skips actual eval calls, using mock scores
4. **Check trajectory.json** contains valid state snapshots, rewards, accepted/rejected flags
5. **Verify rollback**: Intentionally provide a bad edit and confirm the loop rejects and reverts

---

## Dependency Order

```
schema.py → reward.py → budget.py → history.py → policy.py → critic.py + modal_critic.py → probes.py → orchestrator.py → __main__.py
                                                                              ↑
                                                        human/modal_scan.py (extract scan_headless)
                                                        bench/run.py (add --task-filter)
                                                        suggest/build.py (add build_report_from_dicts)
                                                        human/capture/d1_classify.py (reused by critic for D1 binary gates)
```

Docs (`rl-loop.md`, `rl-loop-reward.md`, `rl-loop-guardrails.md`) written alongside the code, not after.

---

## Guardrails Against Overfitting and Side-Harm

### G1: Content Preservation Constraint (anti agent-turn-optimization)

The policy **cannot delete content blocks**. What the code does (`loop/guardrails.py`, `check_content_preservation`
and `check_added_size`), per edit, on the text with tags stripped:

- **No stripping.** The replacement is at least 70% of the find's length. Always.
- **A rewrite** (the find is not kept verbatim inside the replacement) is also at most 130% of the find's length.
- **A pure addition** (the find is kept verbatim and text is added to it, e.g. `Team` -> `Team, 3 seats`) is exempt
  from the 130% bound, because it deletes nothing. It is capped instead:
  - at most 100 new characters per patch (sum over edits of `len(replace) - len(find)` for an addition, and of
    `len(replace)` for a rewrite, so a same-length rewrite still counts every character it writes);
  - at most 12 added words per patch (the fix pass's size check);
  - at most 6 added punctuation/symbol characters (Unicode categories P and S) per edit;
  - no run of 3 or more punctuation/symbol characters in the added text;
  - no added combining, format or control characters (Unicode categories M and C) the page does not already use.
- The character, symbol and Unicode-category limits above apply to rewrites too, not only to additions.
- An empty find, or a find with no visible text, is rejected.

This prevents the policy from gutting social proof, testimonials, trust signals, or detailed descriptions to make the
page simpler for agents, and from padding a kept sentence with filler or symbol runs. The policy can **rephrase,
reformat, and restructure** but not **strip**.

Implemented in: `loop/guardrails.py`, run on every fix and control before any agent run.

### G2: Per-Section Score Floors (anti localized damage)

Global Pareto catches overall regression, but a policy could improve section A by +10 while destroying section B by -8 (net positive globally, but section B is now broken).

```python
SECTION_FLOOR = 35  # no section may drop below this

def check_section_floors(prev: EvalResult, curr: EvalResult) -> list[str]:
    """Return list of sections that fell below the floor."""
    violations = []
    for s in curr.per_section:
        if s["overall_score"] < SECTION_FLOOR:
            violations.append(s["section_name"])
    return violations
```

If any section falls below the floor, the edit is **rejected** regardless of global Pareto. The floor is low (35) — this only catches catastrophic damage, not minor dips.

Implemented in: `loop/reward.py` — additional gate in `compute_reward()`.

### G3: Held-Out Validation Windows (anti saliency overfitting)

The policy optimizes based on the **3s** saliency window (the "quick scan" that best represents real browsing). But we also score 1s and 7s as held-out validation:

```python
def check_saliency_divergence(prev: EvalResult, curr: EvalResult) -> bool:
    """Flag if 1s or 7s diverge significantly from 3s improvements.

    If 3s improved but 1s or 7s regressed, the edit is likely gaming
    visual features rather than genuinely improving the page.
    """
    for section in curr.per_section:
        prev_sec = find_section(prev, section["section_idx"])
        if not prev_sec:
            continue
        delta_3s = section.get("saliency_3s", 0) - prev_sec.get("saliency_3s", 0)
        delta_1s = section.get("saliency_1s", 0) - prev_sec.get("saliency_1s", 0)
        delta_7s = section.get("saliency_7s", 0) - prev_sec.get("saliency_7s", 0)

        # If 3s improved by >5% but 1s or 7s regressed, flag it
        if delta_3s > 0.05 and (delta_1s < -0.03 or delta_7s < -0.03):
            return True  # divergence detected
    return False
```

If divergence is detected, the edit gets a **warning flag** in the trajectory (not auto-rejected, but the policy is told about it in the next iteration's history).

Implemented in: `loop/probes.py` — post-eval analysis step.

### G4: Protected Zones (no-edit zones for transactional core)

The policy is **never allowed to edit** elements in these categories:

1. **Pricing tables and price text** — any element containing `$` followed by digits within a pricing section
2. **Legal/policy text** — refund policies, terms of service, privacy text
3. **Checkout button targets** — the `href` and `onclick` of checkout/purchase buttons
4. **Whop-enriched checkout URLs** — any URL matching `whop.com/checkout/` or `whop.com/plans/`

```python
PROTECTED_PATTERNS = [
    r'\$\d+',                              # price strings
    r'refund|return policy|terms of',      # legal text
    r'whop\.com/checkout/',                # checkout URLs
    r'whop\.com/plans/',                   # plan URLs
]

def is_in_protected_zone(find_text: str) -> bool:
    """Return True if the find text touches a protected zone."""
    for pattern in PROTECTED_PATTERNS:
        if re.search(pattern, find_text, re.IGNORECASE):
            return True
    return False
```

Edits touching protected zones are **silently dropped** with a log message. The policy is told in its system prompt that these zones exist so it doesn't waste suggestions on them.

Implemented in: `loop/policy.py` — validation step.

### G5: Edit Semantic Type Constraint (anti style-only gaming)

Edits must change **semantic content** (text, information, structure), not just visual styling. The policy prompt explicitly states:

> "Your edits must change what the page SAYS, not how it LOOKS. Do not change font sizes, colors, CSS classes, or layout-only HTML attributes. Change headings, body text, labels, descriptions, and informational content."

This is enforced softly via the prompt (Claude follows instructions well) and validated post-hoc:

```python
def is_style_only_edit(edit: EditAction) -> bool:
    """Heuristic: if the edit only changes HTML attributes, class names,
    or inline styles, it's a style-only edit."""
    # Strip tags from both find and replace; if remaining text is identical,
    # the edit only changed markup/styling
    find_text = strip_html_tags(edit.find)
    replace_text = strip_html_tags(edit.replace)
    return find_text.strip() == replace_text.strip()
```

Style-only edits are **warned** (not blocked), since some valid edits involve restructuring HTML (e.g., wrapping text in a `<strong>` tag for emphasis).

### G6: Critic Model — Lightweight Guardrail Reviewer

A second model acts as a cheap, fast discriminator that reviews every proposed edit before it's applied. Runs on Modal (zero local GPU needed).

**Critic stack:**
- **Qwen 2.5-72B / Kimi / GLM** on Modal for semantic checks (content preservation, UX impact, agent navigability)
- **Liquid D1** (the existing `d1_classify` vision model) for binary yes/no decisions on page crops

**Architecture:**

```python
@dataclass
class CriticVerdict:
    edit_idx: int
    safety_ok: bool              # hard veto if False
    safety_flags: list[str]      # ["pricing_change", "checkout_broken", ...]
    quality_score: float         # 0-10, advisory
    quality_notes: list[str]     # ["may reduce trust signals", ...]
    content_preserved: bool      # semantic meaning check
    human_ux_ok: bool           # would a human find this worse?
    agent_nav_ok: bool          # would an agent have more trouble?
    protected_zone_clean: bool  # no pricing/legal/checkout touched

class CriticPipeline:
    """Two-stage critic: Liquid D1 for binary gates, then LLM for semantic review."""

    def __init__(self, modal_model: str = "qwen2.5-72b"):
        self.modal_model = modal_model

    async def review_edits(
        self,
        edits: list[EditAction],
        page_html: str,
        page_crops: list[Path],      # section crops for D1
        current_scores: EvalResult,
    ) -> list[CriticVerdict]:
        verdicts = []
        for i, edit in enumerate(edits):
            # Stage 1: Liquid D1 binary gates (fast, vision-based)
            d1_verdict = await self._d1_check(edit, page_crops)

            # Stage 2: LLM semantic review (Qwen/Kimi/GLM on Modal)
            llm_verdict = await self._llm_review(edit, page_html, current_scores)

            # Combine
            safety_ok = (
                d1_verdict["protected_zone_clean"]
                and llm_verdict["content_preserved"]
                and not llm_verdict["pricing_touched"]
                and not llm_verdict["checkout_broken"]
            )
            verdicts.append(CriticVerdict(
                edit_idx=i,
                safety_ok=safety_ok,
                safety_flags=d1_verdict["flags"] + llm_verdict["flags"],
                quality_score=llm_verdict["quality_score"],
                quality_notes=llm_verdict["notes"],
                content_preserved=llm_verdict["content_preserved"],
                human_ux_ok=llm_verdict["human_ux_ok"],
                agent_nav_ok=llm_verdict["agent_nav_ok"],
                protected_zone_clean=d1_verdict["protected_zone_clean"],
            ))
        return verdicts
```

**Stage 1 — Liquid D1 binary gates:**
- Reuse existing `human/capture/d1_classify.py` infrastructure
- Feed the section crop containing the edit area
- Ask D1: "Does this section contain pricing information?" → yes/no
- Ask D1: "Does this section contain legal/policy text?" → yes/no
- Ask D1: "Does this section contain a checkout/purchase button?" → yes/no
- If yes to any and the edit touches that content → `protected_zone_clean = False`

**Stage 2 — LLM semantic review (Modal):**
- Deploy Qwen 2.5-72B (or Kimi/GLM) on Modal as a function
- Prompt with: the edit (find/replace pair), surrounding HTML context (500 chars each side), current page scores
- Ask four questions:
  1. "Does the replacement preserve the key information and meaning of the original?" → content_preserved (bool)
  2. "Would a human shopper find the page worse after this change?" → human_ux_ok (bool, inverted)
  3. "Would an AI agent have more trouble finding the right product/checkout after this change?" → agent_nav_ok (bool, inverted)
  4. "Rate the overall quality of this edit from 0-10" → quality_score
- Parse structured JSON response

**Tiered authority:**
- **Hard veto** (edit blocked): `safety_ok == False` — pricing change, legal text modification, checkout URL change, content deletion detected
- **Advisory** (logged, policy informed): `quality_score < 5` or `human_ux_ok == False` or `agent_nav_ok == False` — the edit proceeds but the trajectory records the warning, and the policy is told about it in the next iteration

**Cost:** ~$0.002 per edit (D1 is free/local, Qwen on Modal is ~$0.001 per call). Negligible vs the eval cost.

**Modal function:** `loop/modal_critic.py`

```python
@app.function(image=critic_image, gpu="T4", timeout=60)
def critic_review(edit_json: str, context_html: str, scores_json: str) -> str:
    """Run Qwen 2.5-72B critic on a proposed edit. Returns JSON verdict."""
    ...
```

T4 GPU is sufficient for Qwen 72B inference with quantization (AWQ/GPTQ). Much cheaper than H100.

### Summary of Guardrail Integration

```
policy.generate_edits()
    │
    ├─ G4: Drop edits in protected zones (regex)
    ├─ G1: Drop edits that strip content (<70%) or add too much (see G1)
    ├─ G5: Warn on style-only edits
    │
    ▼
critic.review_edits()  ← G6: Qwen/Kimi/GLM on Modal + Liquid D1
    │
    ├─ HARD VETO: pricing/legal/checkout/content deletion
    ├─ ADVISORY: quality_score, human_ux_ok, agent_nav_ok
    │
    ▼
apply_edits() → eval
    │
    ├─ G2: Reject if any section drops below floor (35)
    ├─ G3: Flag if saliency windows diverge
    ├─ Pareto: Reject if either human or agent score regresses >1pt
    │
    ▼
accept / reject → history (policy + critic feedback for next iteration)
```
