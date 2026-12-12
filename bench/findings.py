"""Agent side -> shared suggestion layer: turn WhopBench runs and agent-brain results into Findings.

This is the agent side's own data path. The human side has its own adapter; only suggest/ is shared.

    bench_findings(runs, tasks)       graded RunResult dicts -> behavior findings (what Claude actually did)
    brain_findings(result, snapshot)  a brain result.json -> one intervention finding for a hero edit that held

Science wording (project-context §7): bench findings are behavior; brain findings are Qwen only, and are
labelled as an open model's response to a page edit. Neither is mind reading.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from statistics import median
from typing import Callable

from bench.to_brain import match_click, pick_decision
from suggest.schema import Anchor, Finding

_LOST = {"lost", "gave_up", "timeout"}
_ACCESS = {"not_exposed", "tool_error"}


def _severity(rate: float) -> str:
    return "critical" if rate >= 0.5 else "warning" if rate >= 0.2 else "info"


def _load_json(path: str) -> dict | None:
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def _wrong_click_anchor(run: dict, page_url: str, load: Callable[[str], dict | None]) -> tuple[Anchor, bool]:
    """Anchor at the clicked element of the run's first wrong decision. Returns (anchor, identical_labels)."""
    pick = pick_decision(run)
    if pick is None:
        return Anchor(page_url=page_url), False
    step = run["steps"][pick.index]
    url = page_url  # step["url"] is the page AFTER the click, not the page the click happened on
    snap = load(step["snapshot"]) if step.get("snapshot") else None
    label = (step.get("clicked_text") or "").split(" = ")[0]
    if not snap:
        return Anchor(page_url=url, element_text=label), False
    m = match_click(snap, step.get("clicked_text", ""), element=str((step.get("args") or {}).get("element", "")))
    identical = m.method in ("ambiguous", "exact+context") and len(m.candidates) > 1
    item = next((i for i in snap.get("items", []) if m.ref and i.get("ref") == m.ref), None)
    return Anchor(page_url=snap.get("url") or url, bbox=tuple(item["bbox"]) if item else None,
                  element_text=m.text or label), identical


def bench_findings(runs: list[dict], tasks: dict[str, dict],
                   load_snapshot: Callable[[str], dict | None] = _load_json,
                   friction_flag: float = 2.0) -> list[Finding]:
    """One finding per (task, channel, model, problem) with a nonzero rate. Runs must already be graded."""
    groups: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for r in runs:
        groups[(r["task_id"], r["channel"], r["model"])].append(r)
    out: list[Finding] = []
    for (task_id, channel, model), rs in sorted(groups.items()):
        task = tasks.get(task_id, {})
        page = task.get("url", "")
        n = len(rs)
        who = f"AI shopper ({model}) via {'the browser' if channel == 'browser' else 'the store MCP'}"
        base = dict(side="agent", claim="behavior", source="bench")
        ev = {"task_id": task_id, "channel": channel, "model": model, "runs": n,
              "prompt": task.get("prompt", ""), "expected": task.get("expected_plan", "")}

        wrong = [r for r in rs if r.get("failure") == "wrong_plan"]
        if wrong:
            anchor, identical = (_wrong_click_anchor(wrong[0], page, load_snapshot) if channel == "browser"
                                 else (Anchor(page_url=page), False))
            issue = "cta_unclear" if identical else "plans_hard_to_compare"
            rate = len(wrong) / n
            out.append(Finding(
                finding_id=f"agent:wrong_plan:{task_id}:{channel}:{model}", issue=issue,
                title="AI shopper picked the wrong plan",
                detail=(f"Asked to \"{task.get('prompt', '')}\", it ended at the wrong plan's checkout"
                        + (f" after clicking \"{anchor.element_text}\"" if anchor.element_text else "")
                        + (", a label shared by several plans." if identical else ".")),
                severity=_severity(rate), anchor=anchor, confidence=min(1.0, n / 10),
                summary=f"{who} picked the wrong plan in {len(wrong)} of {n} runs",
                evidence={**ev, "rate": rate, "first_wrong_steps": [r.get("first_wrong_step") for r in wrong]},
                **base))

        lost = [r for r in rs if r.get("failure") in _LOST]
        if lost:
            rate = len(lost) / n
            out.append(Finding(
                finding_id=f"agent:lost:{task_id}:{channel}:{model}", issue="key_info_hidden",
                title="AI shopper couldn't find what it needed",
                detail=f"Asked to \"{task.get('prompt', '')}\", it ran out of turns or gave up without a checkout.",
                severity=_severity(rate), anchor=Anchor(page_url=page), confidence=min(1.0, n / 10),
                summary=f"{who} didn't reach a checkout in {len(lost)} of {n} runs",
                evidence={**ev, "rate": rate, "failures": [r.get("failure") for r in lost]}, **base))

        access = [r for r in rs if r.get("failure") in _ACCESS]
        if access:
            rate = len(access) / n
            out.append(Finding(
                finding_id=f"agent:access:{task_id}:{channel}:{model}", issue="agent_access",
                title="AI shopper couldn't use the store's tools",
                detail="The store's data or checkout wasn't available to the agent, or the tools errored.",
                severity=_severity(rate), anchor=Anchor(page_url=page), confidence=min(1.0, n / 10),
                summary=f"{who} couldn't use the store's tools in {len(access)} of {n} runs",
                evidence={**ev, "rate": rate, "failures": [r.get("failure") for r in access]}, **base))

        ok = [r for r in rs if r.get("success") and r.get("shortest_turns")]
        if ok:
            fr = median(r["turns"] / r["shortest_turns"] for r in ok)
            if fr >= friction_flag:
                out.append(Finding(
                    finding_id=f"agent:friction:{task_id}:{channel}:{model}", issue="checkout_friction",
                    title="AI shoppers take the long way to checkout",
                    detail=f"Successful runs took a median {fr:.1f}x the shortest path.",
                    severity="warning" if fr >= 3 else "info", anchor=Anchor(page_url=page),
                    confidence=min(1.0, len(ok) / 10),
                    summary=f"{who} took {fr:.1f}x the shortest path on successful runs",
                    evidence={**ev, "friction": fr, "turns": [r["turns"] for r in ok],
                              "shortest": ok[0]["shortest_turns"]}, **base))
    return out


def _edit_issue(edit: str) -> str:
    e = edit.lower()
    if e.startswith("remove"):
        return "attention_hierarchy"  # a line pulls the choice away from the right option
    if "·" in edit or e.startswith(("surface", "show ")):
        return "key_info_hidden"  # a fact on the page, brought next to the button, changes the choice
    return "cta_unclear"  # a relabel


def _ref_label(ref: str | None, snapshot: dict | None) -> str:
    """'Choose plan (Team)': an option's text plus the heading of its card, so identical buttons read apart."""
    if not ref:
        return "?"
    items = (snapshot or {}).get("items", [])
    it = next((i for i in items if i["ref"] == ref), None)
    if not it:
        return ref
    head = next((i["text"] for i in items if i.get("role") == "heading" and i.get("section_idx") == it.get("section_idx")
                 and i.get("section_idx") is not None), "")
    return f"'{it['text']}' ({head})" if head else f"'{it['text']}'"


def brain_findings(result: dict, snapshot: dict | None = None, issue: str | None = None,
                   verification: dict | None = None, expected_choice: str | None = None) -> list[Finding]:
    """A hero edit that moved the open model's choice while its matched control did not -> one finding.

    A hero that clears the flip bar (flips in >= 0.8 K shuffles) always qualifies. One that moved the choice in
    fewer shuffles qualifies only with a Claude rerun (`verification`) in which the fix lowered the problem rate,
    and its text gives the exact count and says it is below the bar.

    `verification` is the Claude before/after rerun (Verification fields); it is attached as evidence and
    the suggestion layer ranks verified fixes higher. The edit counts as a fix only if it moves the choice to
    `expected_choice` (the right option's label or ref); without that, or if it moves elsewhere, it is evidence only.
    """
    hero = result.get("hero") or {}
    if not hero or hero.get("control_flipped") is not False:  # needs a control that was run and did not flip
        return []
    flipped = bool(hero.get("flipped"))
    counts = hero.get("new_choice_counts") or {}
    dest = hero.get("new_choice") or (max(counts, key=counts.get) if counts else None)
    helped = bool(verification) and verification.get("after") is not None \
        and verification.get("before") is not None and verification["after"] < verification["before"]
    if not flipped and not (helped and dest):
        return []
    ref = hero.get("target_ref")
    items = {i["ref"]: i for i in (snapshot or {}).get("items", [])}
    effects = {e["ref"]: e for e in result.get("elements", [])}
    item = items.get(ref) or effects.get(ref) or {}
    url = (snapshot or {}).get("url") or result.get("url", "")
    flips, eligible = hero.get("flips", 0), hero.get("eligible", 0)
    model = result.get("model", "open model")
    below = "" if flipped else " (below our 8-in-10 bar for calling it a flip)"
    evidence = {"model": model, "task": result.get("task", ""), "choice": result.get("choice", ""),
                "new_choice": dest, "flips": flips, "eligible": eligible, "flipped": flipped,
                "delta_margin_nats": hero.get("delta_margin"), "contrast": result.get("contrast"),
                "control_ref": hero.get("control_ref"), "shuffle_gate": result.get("shuffle_gate")}
    if verification:
        evidence["verification"] = verification
    choice_l, dest_l = _ref_label(result.get("choice"), snapshot), _ref_label(dest, snapshot)
    return [Finding(
        finding_id=f"agent:brain:{result.get('snapshot_id', '')}:{ref}",
        side="agent", issue=issue or _edit_issue(hero.get("edit", "")),
        title="An edit here changed which plan the AI shopper picked",
        detail=(f"In {model}, the edit \"{hero.get('edit', '')}\" moved its choice from {choice_l} to {dest_l} "
                f"in {flips} of {eligible} page orders{below}; a matched control edit did not."),
        severity="critical" if verification else "warning", claim="intervention", source="brain",
        anchor=Anchor(page_url=url, bbox=tuple(item["bbox"]) if item.get("bbox") else None,
                      element_text=item.get("text", "")),
        summary=(f"Open model ({model}): this edit changed its pick in {flips} of {eligible} page orders{below}; "
                 "a same-size control edit didn't"),
        fix=hero.get("edit", "") if expected_choice is not None and dest == expected_choice else "", evidence=evidence,
        confidence=flips / eligible if eligible else 0.0)]
