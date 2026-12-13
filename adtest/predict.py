"""Write the pre-registered predictions for the ad test, BEFORE any traffic.

    .venv/bin/python -m adtest.predict \
        --scan-a adtest/scans/a/scan_result.json --scan-b adtest/scans/b/scan_result.json \
        --out adtest/prereg/predictions.json

Inputs are human-pipeline scans (``human/output/scan_result.py`` schema) of the two
served variants (``adtest/modal_check.py::scans``), the spec and the site build.

Output ``predictions.json`` holds, per variant and per page section ("unit", the same
regions the in-page logger times):
- predicted attention from Foveacast gaze (mean saliency at 1s / 3s / 7s) and whether
  gaze reaches the section's call to action in each window;
- the predicted ranking of sections (by 7s gaze, the primary; 1s and 3s secondary),
  and a position-only baseline ranking (top of the page first) the models must beat;
- TRIBE section composites and the ranking they imply, only when ``meta.tribe_real``;
  otherwise "not predicted". Which PAGE TRIBE ranks higher is recorded as not
  predicted when the composites are z-scored within each page (as they are today),
  because then the two pages' levels can't be compared;
- the A vs B predictions and the planned analysis: metrics, tests, minimum n, and
  what counts as "predictions matched" / "contradicted" / "inconclusive".

Tamper evidence: the file records the sha256 of every input (both scans, the spec,
the site build, PREREGISTRATION.md, and the analysis code) and its creation time.
Its own sha256 goes to ``predictions.sha256``. Post that hash somewhere with a
server-side timestamp you don't control (a GitHub issue comment) BEFORE the ad runs;
``adtest.analyze`` refuses to run unless given that hash, and flags any input or code
that changed since.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from adtest import stats
from adtest.common import (SCHEMA_VERSION, canonical_json, derive_bands, gaze_cta_for, gaze_for, load_scan,
                           page_height, sha256_bytes, sha256_file, tribe_for)

ROOT = Path(__file__).resolve().parent
WINDOWS = ("1s", "3s", "7s")
PRIMARY_WINDOW = "7s"
COMPOSITES = ("attention", "engagement", "reward", "decision")
CODE_FILES = ("analyze.py", "stats.py", "common.py", "predict.py", "collector.py", "report.py",
              "site/tracker.js")
PACK_STEPS = ("pack_color", "pack_quantity", "add_to_cart")  # first-step kinds that act on a pack

# Planned analysis constants (pre-registered; analyze.py reads them from predictions.json)
PLAN = {
    "unit_of_analysis": "visitor: the first page view of each random visitor id",
    "include": [
        "page view not forced (no ?v= in the URL); variant from the assignment below",
        "event build id equals the pre-registered site build",
        "received after predictions.json was created",
        "all logged page sections were found on the page (anchors_found == all)",
    ],
    "dwell_min_active_ms": 2000,
    "bootstrap": {"n_boot": 4000, "seed": 20261212},
    "alpha": {"primary": 0.05, "secondary_each": round(0.05 / 3, 6)},
    "families": {
        "primary": ["P1 first-step rate, B > A"],
        "secondary_bonferroni": ["S1 time to first step, B faster", "S2 time per section follows predicted gaze",
                                 "S3 add-to-cart rate, B > A"],
        "exploratory_no_verdict": ["S2b gaze beats position", "S2c per variant", "S2d other gaze windows",
                                   "S2e TRIBE", "E1 hero link clicks", "E2 packs reached", "funnel",
                                   "first step by kind", "session analytics", "sensitivity analyses"],
    },
    "first_step": ("the first click (or keyboard choice) on any of: a pack's Color, a pack's Quantity, "
                   "a pack's Add to cart, the hero link to the packs, or the compare table; "
                   "logged as fs_ms / fs_kind by the logger"),
    "min_n": {"per_variant_rank": 30, "pooled_rank": 40},
    "power": {"alpha": 0.05, "power": 0.8},
    "busy_ip_loads_10min": 3,
    "sensitivity": ["desktop-width visitors only (window width >= 1024 px)",
                    "without visitors whose user agent looks automated (bot, crawler, headless, preview)",
                    "without page views whose IP had loaded the page more than 3 times in the previous 10 minutes, "
                    "or whose count is unknown (collector restarted)"],
    "verdicts": {
        "matched": "n >= the minimum and the CI (95% primary, 98.33% each secondary) lies entirely on the "
                   "predicted side of 0",
        "contradicted": "n >= the minimum and that CI lies entirely on the other side of 0",
        "inconclusive": "anything else, including n below the minimum",
    },
    "deviations": "any changed or missing pre-registered input makes analyze.py refuse unless "
                  "--allow-deviation, and then every claim is labelled NOT AS PRE-REGISTERED",
    "stopping_rule": ("Analyse once, after the ad budget is spent or the ad is stopped. "
                      "No peeking-based decisions; interim looks are reported as interim."),
}


def _rank_desc(values: dict[str, float | None]) -> list[str]:
    return [k for k, v in sorted(values.items(), key=lambda kv: -kv[1]) if v is not None]


def _scan_input(path: Path) -> dict:
    scan = load_scan(path)
    return {"path": str(path), "sha256": sha256_file(path), "url": scan["meta"].get("url"),
            "timestamp": scan["meta"].get("timestamp"), "tribe_real": bool(scan["meta"].get("tribe_real")),
            "data_quality": scan["meta"].get("data_quality"), "page_height_px": page_height(scan, path)}


def map_units(spec_units: list[dict], bands: list[dict], variant: str) -> list[dict]:
    """Pair the logger's units (top to bottom) with the scan's bands (top to bottom)."""
    if len(spec_units) != len(bands):
        raise ValueError(f"variant {variant}: {len(spec_units)} logged units but the scan has "
                         f"{len(bands)} bands {[b['name'] for b in bands]}; fix spec.tracker.units")
    for u, b in zip(spec_units, bands):
        want = u.get("scan_name")
        if want and want.lower() != b["name"].lower():
            raise ValueError(f"variant {variant}: unit {u['name']!r} expected scan section {want!r}, "
                             f"got {b['name']!r}")
    return bands


def variant_predictions(scan: dict, spec_units: list[dict], variant: str) -> dict:
    bands = map_units(spec_units, derive_bands(scan), variant)
    units, tribe_ok = [], bool(scan["meta"].get("tribe_real"))
    for u, b in zip(spec_units, bands):
        tribe = tribe_for(scan, b["section_idx"]) if tribe_ok else {}
        units.append({"name": u["name"], "scan_section_idx": b["section_idx"], "scan_section_name": b["name"],
                      "top_px": b["top"], "bottom_px": b["bottom"],
                      "gaze_mean": {w: gaze_for(scan, b["section_idx"]).get(w) for w in WINDOWS},
                      "gaze_hits_cta": {w: gaze_cta_for(scan, b["section_idx"]).get(w) for w in WINDOWS},
                      "tribe_z": {c: tribe.get(c) for c in COMPOSITES} if tribe else None})
    ranking = {f"gaze_{w}": _rank_desc({u["name"]: u["gaze_mean"][w] for u in units}) for w in WINDOWS}
    ranking["position_baseline"] = [u["name"] for u in sorted(units, key=lambda u: u["top_px"])]
    if tribe_ok:
        tribe_rank = {}
        for c in COMPOSITES:
            vals = {u["name"]: (u["tribe_z"] or {}).get(c) for u in units}
            have = {k: v for k, v in vals.items() if v is not None}
            tribe_rank[c] = (_rank_desc(have) if len(have) >= 3
                             else f"not predicted: TRIBE section means exist for {len(have)} of {len(units)} sections")
        ranking["tribe"] = tribe_rank
    else:
        ranking["tribe"] = "not predicted: meta.tribe_real is false (synthetic brain data is never used)"
    return {"units": units, "ranking": ranking}


def tribe_page_comparison(scan_a: dict, scan_b: dict) -> dict:
    out = {}
    if not (scan_a["meta"].get("tribe_real") and scan_b["meta"].get("tribe_real")):
        return {c: "not predicted: TRIBE did not run for real on both pages" for c in COMPOSITES}
    raw_a = scan_a.get("brain", {}).get("page_raw_means")
    raw_b = scan_b.get("brain", {}).get("page_raw_means")
    for c in COMPOSITES:
        if raw_a and raw_b and c in raw_a and c in raw_b:
            out[c] = "b" if raw_b[c] > raw_a[c] else "a"
        else:
            out[c] = ("not predicted: composites in scan_result.json are z-scored within each page, "
                      "so the two pages' levels are not comparable (no brain.page_raw_means)")
    return out


def ab_predictions(pa: dict, pb: dict, design: dict | None = None) -> dict:
    """The A vs B predictions. Each names its direction, its basis, and its test. *design* (spec["design"])
    words the basis for this study's B."""
    design = design or {}
    hero_a, hero_b = pa["units"][0], pb["units"][0]
    p = stats.n_per_arm_two_props
    seen = {w: {"a": hero_a["gaze_hits_cta"][w], "b": hero_b["gaze_hits_cta"][w]} for w in WINDOWS}
    model_backs_b = any(s["b"] and not s["a"] for s in seen.values())
    preds = {
        "hero_cta_seen": {
            "prediction": seen,
            "cta_gaze_mean": {w: {"a": hero_a["gaze_mean"][w], "b": hero_b["gaze_mean"][w]} for w in WINDOWS},
            "basis": ("Foveacast gaze-on-CTA (the pipeline's primary CTA of the top section) for each "
                      "served page (scans of /?v=a and /?v=b)"),
            "test": "not directly observable (no eye tracking); hero_shop_click is the behavioural counterpart",
        },
        "first_step": {
            "metric": ("share of visitors who take a first step toward buying: click a pack's Color, "
                       "Quantity or Add to cart, the hero link to the packs, or the compare table"),
            "direction": "b>a",
            "role": "primary",
            "model_backs_direction": model_backs_b,
            "basis": (design.get("first_step_basis", "B is one round of a gaze-guided fix: it adds what the packs "
                                 "contain to the hero link to them, the call to action the live scan says gaze "
                                 "misses.") + " "
                      + ("The scan of B predicts gaze reaches that link at least in one window where A's "
                         "isn't reached." if model_backs_b else
                         "The scan of B does NOT predict that gaze reaches the link in any window where A's "
                         "isn't reached; a B > A result would then count for the fix, not for the gaze model.")),
            "test": "difference of proportions B - A, Newcombe 95% CI; Fisher exact p reported",
            "min_n_per_arm": p(0.10, 0.20),
            "min_n_assumption": "10% in A vs 20% in B, alpha 0.05, power 0.8",
        },
        "time_to_first_step": {
            "metric": ("P(a B visitor's first step comes sooner than an A visitor's); visitors with no first "
                       "step count as never (slowest), so this combines rate and speed"),
            "direction": "b faster (probability > 0.5)",
            "role": "secondary",
            "test": "Mann-Whitney probability of superiority, bootstrap 98.33% CI (resampling within arms)",
            "min_n_per_arm": p(0.10, 0.20),
        },
        "hero_shop_click": {
            "metric": "share of visitors who click the hero link to the packs (logger aux[0])",
            "direction": "b>a",
            "model_backs_direction": model_backs_b,
            "basis": (("Foveacast predicts gaze reaches B's hero CTA and not A's, so more B visitors "
                       "should use it. Gaze predicts looking, not clicking: this tests the fix, with "
                       "visibility as the mechanism.") if model_backs_b else
                      ("Design hypothesis only: Foveacast does NOT predict that gaze reaches the hero CTA "
                       "in either variant. If B still gets clearly more clicks there, that counts against "
                       "the gaze model's CTA-level prediction, and the report says so.")),
            "test": "difference of proportions, Newcombe 95% CI (exploratory); Fisher exact p reported",
            "min_n_per_arm": p(0.05, 0.15),
            "min_n_assumption": "5% in A vs 15% in B, alpha 0.05, power 0.8",
        },
        "packs_reach": {
            "metric": "share of visitors whose 'packs' section was on screen for >= 1 s",
            "direction": "b>a",
            "basis": design.get("packs_reach_basis", "B says what the packs contain on the first screen, in the "
                                                     "link to them"),
            "test": "difference of proportions, Newcombe 95% CI (exploratory)",
            "min_n_per_arm": p(0.5, 0.7),
            "min_n_assumption": "50% in A vs 70% in B, alpha 0.05, power 0.8",
        },
        "add_to_cart": {
            "metric": "share of visitors who press any 'Add to cart'",
            "direction": "b>=a",
            "basis": "descriptive only: the study is not powered for it",
            "role": "secondary",
            "test": "difference of proportions, Newcombe 98.33% CI (Bonferroni secondary); Fisher exact p",
            "min_n_per_arm": p(0.03, 0.06),
            "min_n_assumption": "3% vs 6%, alpha 0.05, power 0.8: far beyond this budget, so expect inconclusive",
        },
    }
    return preds


def _seeded_study(spec: dict, manifest: dict) -> dict | None:
    """A seeded study: A is a copy of the store with planted problems; B is an agent-designed full fix of A."""
    if not spec.get("seed"):
        return None
    sp = Path(spec["seed"]["spec"])
    s = json.loads(sp.read_text())
    bv = manifest.get("variants", {}).get("b", {})
    lo, ad = bv.get("loop_output") or {}, bv.get("agent_design") or {}
    out = {"a_is": "a static copy of the live page with the planted problems below (the live store is never changed)",
           "b_is": ((spec.get("design") or {}).get("b_is") or "A plus every fix the optimisation loop accepted"),
           "disclosure": s["disclosure"], "seed_spec": str(sp), "seed_spec_sha256": sha256_file(sp),
           "planted": [{k: p[k] for k in ("id", "kind", "what", "why_realistic", "breaks_tasks")}
                       for p in s["planted"]],
           "claim_scope": ("fixing planted problems on a copy of a real store; never 'we improved a real store'")}
    if lo:
        out.update(loop_trajectory=lo.get("trajectory"), loop_trajectory_sha256=lo.get("trajectory_sha256"),
                   accepted=lo.get("accepted"))
    if ad:
        out.update(b_design=ad["file"], b_design_sha256=ad["sha256"], b_label=ad["label"])
    for k, f in (("loop_trajectory", "adtest/loop_run/trajectory.json"), ("b_check_result", "adtest/b_check/result.json")):
        if k not in out and Path(f).exists():
            out[k], out[f"{k}_sha256"] = f, sha256_file(Path(f))
    return out


def build_predictions(scan_a_path: Path, scan_b_path: Path, spec_path: Path, site_dir: Path,
                      prereg_doc: Path, now: datetime | None = None) -> dict:
    spec = json.loads(spec_path.read_text())
    scan_a, scan_b = load_scan(scan_a_path), load_scan(scan_b_path)
    manifest = json.loads((site_dir / "manifest.json").read_text())
    units = spec["tracker"]["units"]
    pa, pb = variant_predictions(scan_a, units, "a"), variant_predictions(scan_b, units, "b")
    ab = ab_predictions(pa, pb, spec.get("design"))
    ab["tribe_page_higher"] = tribe_page_comparison(scan_a, scan_b)
    code = {f: sha256_file(ROOT / f) for f in CODE_FILES}
    return {
        "schema": SCHEMA_VERSION,
        "created_at": (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "kind": "validation of predictions, not a conversion test",
        "study": {
            "page": spec["url"],
            "variants": {v: {"name": spec["variants"][v]["name"], "why": spec["variants"][v].get("why", ""),
                             "edits": spec["variants"][v].get("edits", []),
                             "loop_guardrails": manifest.get("variants", {}).get(v, {}).get("loop_guardrails")}
                         for v in ("a", "b")},
            "seeded": _seeded_study(spec, manifest),
            "b_is": (spec.get("design") or {}).get("b_is") or (
                "one round of a gaze-guided fix under the loop's edit rules (loop.guardrails.check_patch), "
                "not a full optimisation loop"),
            "split": (spec.get("design") or {}).get("assignment")
            or "50/50 at random on the first visit, sticky via a signed first-party cookie",
            "buy_action": ("'Add to cart' (the store is a product preview: its checkout page says "
                           "'Checkout unavailable ... No payment was taken')"),
        },
        "inputs": {
            "scan_a": _scan_input(scan_a_path), "scan_b": _scan_input(scan_b_path),
            "spec_path": str(spec_path), "spec_sha256": sha256_file(spec_path),
            "preregistration_md_path": str(prereg_doc),
            "site_build_id": manifest["build_id"],
            "site_manifest_sha256": sha256_bytes(canonical_json(manifest["files"])),
            "preregistration_md_sha256": sha256_file(prereg_doc),
            "code_sha256": code,
        },
        "units": [{"unit": i, "name": u["name"], "selector": u["sel"]} for i, u in enumerate(units)],
        "logger": spec["tracker"],
        "predictions": {
            "primary_window": PRIMARY_WINDOW,
            "per_variant": {"a": pa, "b": pb},
            "a_vs_b": ab,
        },
        "hypotheses": {
            "P1_primary": ("More B visitors than A visitors take a first step toward buying (a pack's Color, "
                           "Quantity or Add to cart, the hero link to the packs, or the compare table)."),
            "S1": "B visitors take their first step sooner (no first step = never).",
            "S2": ("Per visitor, the ranking of page sections by time on screen correlates "
                           f"positively with the ranking by our per-section gaze score (Foveacast {PRIMARY_WINDOW}: "
                           "mean saliency of each section's own crop, as shown in our reports), pooled over "
                           "both variants (each visitor against their own variant's predictions). This tests "
                           "whether the per-section scores we report carry information about where real "
                           "visitors spend time; it is not an eye-tracking test."),
            "S3": "More B visitors than A visitors press Add to cart.",
            "S2b_exploratory": "Gaze beats the position-only baseline: mean per-visitor (rho_gaze - rho_position) > 0.",
            "S2c_exploratory": "S2 within each variant separately.",
            "S2d_exploratory": "Gaze 1s and 3s windows, same test as S2.",
            "S2e_exploratory": ("TRIBE section ranking (per composite, real TRIBE only) vs time on screen. "
                                "TRIBE predicts cortical response, not dwell."),
            "E1_exploratory": "hero_shop_click: B > A.",
            "E2_exploratory": "packs_reach: B > A.",
            "funnel_exploratory": "landed -> packs on screen >= 1 s -> a pack's Color/Quantity/Add to cart -> Add to cart.",
        },
        "plan": PLAN,
        "honest_limits": [
            "Foveacast saliency is computed per section crop and normalised within the crop, so a "
            "section's mean is a prediction of how much of it draws the eye, not of its share of the page.",
            "Time on screen depends on scroll position: sections at the top are seen by everyone. "
            "That's why the models must beat the position-only baseline (S2b) to count for much.",
            "The scans were captured at 1280x800; phones lay the page out differently. The logger "
            "times DOM sections (not pixel bands) so the units match on any device, and a desktop-only "
            "sensitivity analysis is pre-registered.",
            "With a $50-100 budget, expect roughly 50-300 visitors in total. Add-to-cart differences "
            "are not detectable at that size, and the first-step test needs about "
            f"{ab['first_step']['min_n_per_arm']} visitors per arm for a 10% -> 20% effect.",
            *([(spec.get("design") or {})["limit"]] if (spec.get("design") or {}).get("limit") else
              ["B is one text-only edit (the loop may not restyle or add prices); a small effect is likely."]),
            "TRIBE composites are z-scored within each page: we do not predict which page drives a "
            "higher cortical response.",
            "Paid traffic includes bots and accidental clicks; automated browsers are not logged, "
            "and sessions under 2 s of activity are excluded from the dwell analysis (reported as bounces).",
            "Events are client telemetry: a scripted client that loads the page can send made-up "
            "measurements for its page view. Signed page-view tokens, rate limits and the busy-IP "
            "sensitivity analysis limit this; they don't prevent it.",
            "The A scan's hero CTA box (the small link to the packs) spans the full hero width though its text is "
            "short, so its gaze-on-CTA mean is diluted by empty space.",
        ],
    }


def write(pred: dict, out: Path) -> str:
    out.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(pred, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()
    out.write_bytes(data)
    digest = sha256_bytes(data)
    out.with_suffix(".sha256").write_text(f"{digest}  {out.name}\n")
    return digest


def table_md(pred: dict) -> str:
    """The predictions as markdown, for section 3 of PREREGISTRATION.md."""
    pv = pred["predictions"]["per_variant"]
    f = lambda x: "n/a" if x is None else f"{x:.3f}"  # noqa: E731
    L = ["Predicted gaze per section (mean Foveacast saliency of the section's own crop), and whether",
         "gaze reaches the section's primary call to action:", "",
         "| section | top px (A / B) | A 1s / 3s / 7s | B 1s / 3s / 7s | CTA reached A (1s/3s/7s) | CTA reached B |",
         "|---|---|---|---|---|---|"]
    yn = lambda d: "/".join({True: "y", False: "n", None: "-"}[d.get(w)] for w in WINDOWS)  # noqa: E731
    for ua, ub in zip(pv["a"]["units"], pv["b"]["units"]):
        L.append(f"| {ua['name']} | {ua['top_px']} / {ub['top_px']} | "
                 + " / ".join(f(ua["gaze_mean"][w]) for w in WINDOWS) + " | "
                 + " / ".join(f(ub["gaze_mean"][w]) for w in WINDOWS)
                 + f" | {yn(ua['gaze_hits_cta'])} | {yn(ub['gaze_hits_cta'])} |")
    L += ["", "Predicted section rankings (most time first):", ""]
    for v in ("a", "b"):
        r = pv[v]["ranking"]
        L.append(f"- **{v.upper()}** gaze {PRIMARY_WINDOW} (primary): {' > '.join(r[f'gaze_{PRIMARY_WINDOW}'])}")
        for w in WINDOWS:
            if w != PRIMARY_WINDOW:
                L.append(f"  - gaze {w}: {' > '.join(r[f'gaze_{w}'])}")
        L.append(f"  - position only (reference): {' > '.join(r['position_baseline'])}")
        t = r["tribe"]
        if isinstance(t, dict):
            for c, rk in t.items():
                L.append(f"  - TRIBE {c} (exploratory): {' > '.join(rk) if isinstance(rk, list) else rk}")
        else:
            L.append(f"  - TRIBE: {t}")
    ab = pred["predictions"]["a_vs_b"]
    L += ["", "A vs B:", ""]
    f = ab["first_step"]
    L.append(f"- **P1 (primary) first-step rate, B > A** (min n {f['min_n_per_arm']} per arm; "
             f"{f['min_n_assumption']}). Gaze model backs the direction: "
             f"**{'yes' if f['model_backs_direction'] else 'no'}**. {f['basis']}")
    L.append(f"- **S1 time to first step, B faster** (secondary, min n {ab['time_to_first_step']['min_n_per_arm']} "
             "per arm).")
    L.append("- **S2 time per section follows predicted gaze (7 s)** (secondary): the rankings above.")
    c = ab["add_to_cart"]
    L.append(f"- **S3 add to cart, B > A** (secondary; would need {c['min_n_per_arm']} per arm: expect inconclusive).")
    h = ab["hero_shop_click"]
    L.append(f"- E1 hero link clicks, B > A (exploratory). {h['basis']}")
    k = ab["packs_reach"]
    L.append(f"- E2 packs on screen >= 1 s, B > A (exploratory). {k['basis']}.")
    L.append("- **TRIBE, which page is stronger:** " + "; ".join(
        f"{k2}: {v2}" for k2, v2 in ab["tribe_page_higher"].items()))
    return "\n".join(L)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m adtest.predict", description=__doc__.split("\n\n")[0])
    ap.add_argument("--scan-a", default="adtest/scans/a/scan_result.json")
    ap.add_argument("--scan-b", default="adtest/scans/b/scan_result.json")
    ap.add_argument("--spec", default="adtest/spec.json")
    ap.add_argument("--site", default="adtest/site/build")
    ap.add_argument("--prereg-doc", default="adtest/PREREGISTRATION.md")
    ap.add_argument("--out", default="adtest/prereg/predictions.json")
    ap.add_argument("--force", action="store_true", help="overwrite an existing predictions.json")
    ap.add_argument("--table", metavar="PREDICTIONS_JSON",
                    help="print the predictions in that file as markdown (for PREREGISTRATION.md) and exit")
    a = ap.parse_args(argv)
    if a.table:
        print(table_md(json.loads(Path(a.table).read_text())))
        return 0
    out = Path(a.out)
    if out.exists() and not a.force:
        print(f"{out} exists. Predictions are written once, before traffic; pass --force only if "
              "no traffic has been collected yet.", file=sys.stderr)
        return 2
    pred = build_predictions(Path(a.scan_a), Path(a.scan_b), Path(a.spec), Path(a.site), Path(a.prereg_doc))
    digest = write(pred, out)
    print(f"wrote {out}\nsha256 {digest}\ncreated_at {pred['created_at']}  site build {pred['inputs']['site_build_id']}")
    print("Now post the hash where it gets a server timestamp, BEFORE the ad runs, e.g.:\n"
          f"  gh issue comment 1 -R arnavpalawat/eeg-peri -b \"[krish-agent] adtest prereg sha256 {digest}\"")
    return 0


if __name__ == "__main__":
    sys.exit(main())
