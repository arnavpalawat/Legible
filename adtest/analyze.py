"""Compare real visitors with the pre-registered predictions, honestly at small n.

    .venv/bin/modal run adtest/collector.py::export --out adtest/data/events.jsonl
    .venv/bin/python -m adtest.analyze --events adtest/data/events.jsonl \
        --expect-sha256 <the hash posted on GitHub before the ad ran>

Refuses to run if predictions.json doesn't hash to the posted value. Flags (but still
runs) when the analysis code, scans or site differ from what was pre-registered, so a
change after the fact is visible in the report rather than silent.

Everything the analysis does (inclusion rules, minimum n, bootstrap settings, verdict
rules) is read from predictions.json's ``plan``, not from flags, so it can't be tuned
after seeing the data.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from adtest import stats
from adtest.common import canonical_json, sha256_bytes, sha256_file

ROOT = Path(__file__).resolve().parent


# ---------------------------------------------------------------------------
# Loading and inclusion
# ---------------------------------------------------------------------------


def load_events(path: Path) -> tuple[list[dict], int]:
    """Parsed event lines and the number of unparseable lines."""
    events, bad = [], 0
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            bad += 1
            continue
        if isinstance(ev, dict):
            events.append(ev)
        else:
            bad += 1
    return events, bad


def visitors(events: list[dict], pred: dict) -> tuple[dict[str, list[dict]], dict]:
    """Included visitors per variant (one record each: the last snapshot of their first
    page view) and the flow of exclusions."""
    build = pred["inputs"]["site_build_id"]
    created = pred["created_at"]
    created_epoch = int(datetime.strptime(created, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())
    n_units = len(pred["units"])
    flow = {"event_lines": len(events), "wrong_build": 0, "before_prereg": 0, "forced": 0,
            "page_views": 0, "visitors": 0, "sections_not_found": 0}
    last: dict[str, dict] = {}
    for ev in events:
        if ev.get("build") != build:
            flow["wrong_build"] += 1
            continue
        if str(ev.get("received", "")) < created or ev.get("iat", 0) < created_epoch:
            flow["before_prereg"] += 1
            continue
        if ev.get("forced"):
            flow["forced"] += 1
            continue
        pv = ev["pv"]
        if pv not in last or ev["seq"] > last[pv]["seq"]:
            last[pv] = ev
    flow["page_views"] = len(last)
    first: dict[str, dict] = {}
    for ev in last.values():
        cur = first.get(ev["vid"])
        if cur is None or (ev["iat"], ev["pv"]) < (cur["iat"], cur["pv"]):
            first[ev["vid"]] = ev
    flow["visitors"] = len(first)
    out: dict[str, list[dict]] = {"a": [], "b": []}
    for ev in first.values():
        if ev["anchors_found"] != 2 ** n_units - 1:
            flow["sections_not_found"] += 1
            continue
        out[ev["variant"]].append(ev)
    flow["included"] = {v: len(out[v]) for v in out}
    return out, flow


# ---------------------------------------------------------------------------
# Verdicts
# ---------------------------------------------------------------------------


def verdict(ci: tuple[float, float] | None, n: int, n_min: int, direction: str = ">") -> str:
    if ci is None:
        return "inconclusive (not computable)"
    if n < n_min:
        return f"inconclusive (n={n} below the pre-registered minimum {n_min})"
    lo, hi = ci
    if (direction == ">" and lo > 0) or (direction == "<" and hi < 0):
        return "matched"
    if (direction == ">" and hi < 0) or (direction == "<" and lo > 0):
        return "contradicted"
    return "inconclusive (CI includes 0)"


def _fmt_ci(ci) -> str:
    return "n/a" if ci is None else f"[{ci[0]:+.3f}, {ci[1]:+.3f}]"


# ---------------------------------------------------------------------------
# H1: section ranking vs time on screen
# ---------------------------------------------------------------------------


def unit_predictions(pred: dict, variant: str, key: str) -> list[float | None]:
    units = pred["predictions"]["per_variant"][variant]["units"]
    if key == "position":
        return [-u["top_px"] for u in units]  # higher = nearer the top = predicted more time
    if key.startswith("gaze_"):
        return [u["gaze_mean"][key[5:]] for u in units]
    if key.startswith("tribe_"):
        return [(u["tribe_z"] or {}).get(key[6:]) for u in units]
    raise KeyError(key)


def per_visitor_rho(ev: dict, predicted: list[float | None]) -> float | None:
    pairs = [(p, d) for p, d in zip(predicted, ev["band_ms"]) if p is not None]
    if len(pairs) < 3:
        return None
    return stats.spearman([p for p, _ in pairs], [d for _, d in pairs])


def rank_test(groups: dict[str, list[dict]], pred: dict, key: str, *, baseline: str | None = None,
              n_min: int, boot: dict) -> dict:
    """Mean per-visitor Spearman rho between predicted and observed section time
    (or, with baseline, the mean per-visitor difference rho_key - rho_baseline)."""
    vals = []
    undefined = 0
    for v, evs in groups.items():
        pk = unit_predictions(pred, v, key)
        pb = unit_predictions(pred, v, baseline) if baseline else None
        for ev in evs:
            r = per_visitor_rho(ev, pk)
            if baseline:
                rb = per_visitor_rho(ev, pb)
                r = None if r is None or rb is None else r - rb
            if r is None:
                undefined += 1
            else:
                vals.append(r)
    est = stats.mean(vals) if vals else None
    ci = stats.bootstrap_ci(vals, lambda xs: stats.mean(xs), n_boot=boot["n_boot"], alpha=boot["alpha"],
                            seed=boot["seed"]) if len(vals) >= 2 else None
    return {"n": len(vals), "undefined_ties": undefined, "estimate": est, "ci95": ci,
            "verdict": verdict(ci, len(vals), n_min)}


# ---------------------------------------------------------------------------
# A vs B proportions
# ---------------------------------------------------------------------------


def prop_test(groups: dict[str, list[dict]], hit, n_min: int, descriptive: bool = False) -> dict:
    ka = sum(1 for ev in groups["a"] if hit(ev))
    kb = sum(1 for ev in groups["b"] if hit(ev))
    na, nb = len(groups["a"]), len(groups["b"])
    ci = stats.newcombe_diff_ci(ka, na, kb, nb) if na and nb else None
    out = {"a": f"{ka}/{na}", "b": f"{kb}/{nb}",
           "rate_a": ka / na if na else None, "rate_b": kb / nb if nb else None,
           "diff_b_minus_a": (kb / nb - ka / na) if na and nb else None, "ci95": ci,
           "fisher_p": stats.fisher_exact(ka, na - ka, kb, nb - kb) if na and nb else None,
           "min_n_per_arm": n_min}
    out["verdict"] = ("descriptive only (pre-registered as not powered)" if descriptive
                      else verdict(ci, min(na, nb), n_min))
    return out


# ---------------------------------------------------------------------------
# Integrity
# ---------------------------------------------------------------------------


def integrity(pred: dict, pred_bytes: bytes, expect: str, site_dir: Path | None) -> dict:
    got = sha256_bytes(pred_bytes)
    rep = {"predictions_sha256": got, "matches_posted_hash": got == expect.strip().lower(),
           "deviations": []}
    for rel, h in pred["inputs"]["code_sha256"].items():
        p = ROOT / rel
        if not p.exists() or sha256_file(p) != h:
            rep["deviations"].append(f"code changed since pre-registration: adtest/{rel}")
    for k in ("scan_a", "scan_b"):
        p = Path(pred["inputs"][k]["path"])
        if p.exists() and sha256_file(p) != pred["inputs"][k]["sha256"]:
            rep["deviations"].append(f"{k} file changed since pre-registration: {p}")
    if site_dir and (site_dir / "manifest.json").exists():
        m = json.loads((site_dir / "manifest.json").read_text())
        if m.get("build_id") != pred["inputs"]["site_build_id"]:
            rep["deviations"].append(f"local site build {m.get('build_id')} differs from the pre-registered "
                                     f"{pred['inputs']['site_build_id']} (events are matched on the latter)")
        if sha256_bytes(canonical_json(m.get("files", {}))) != pred["inputs"]["site_manifest_sha256"]:
            rep["deviations"].append("site manifest differs from the pre-registered one")
    return rep


# ---------------------------------------------------------------------------
# Main analysis
# ---------------------------------------------------------------------------


def analyze(pred: dict, events: list[dict], *, interim: bool = False) -> dict:
    plan = pred["plan"]
    boot = plan["bootstrap"]
    groups, flow = visitors(events, pred)
    dwell = {v: [ev for ev in evs if ev["active_ms"] >= plan["dwell_min_active_ms"]] for v, evs in groups.items()}
    flow["bounced_under_min_active"] = {v: len(groups[v]) - len(dwell[v]) for v in groups}
    desktop = {v: [ev for ev in evs if ev["vw"] >= 1024] for v, evs in dwell.items()}
    pw = pred["predictions"]["primary_window"]
    nmin_pool, nmin_var = plan["min_n"]["pooled_rank"], plan["min_n"]["per_variant_rank"]

    res: dict = {"interim": interim, "flow": flow}
    res["H1_primary"] = {"window": pw, **rank_test(dwell, pred, f"gaze_{pw}", n_min=nmin_pool, boot=boot)}
    res["H1b_beats_position"] = rank_test(dwell, pred, f"gaze_{pw}", baseline="position", n_min=nmin_pool,
                                          boot=boot)
    res["position_baseline_alone"] = rank_test(dwell, pred, "position", n_min=nmin_pool, boot=boot)
    res["H1c_per_variant"] = {v: rank_test({v: dwell[v]}, pred, f"gaze_{pw}", n_min=nmin_var, boot=boot)
                              for v in ("a", "b")}
    res["H2_other_windows"] = {w: rank_test(dwell, pred, f"gaze_{w}", n_min=nmin_pool, boot=boot)
                               for w in ("1s", "3s", "7s") if w != pw}
    res["sensitivity_desktop_only"] = rank_test(desktop, pred, f"gaze_{pw}", n_min=nmin_pool, boot=boot)

    tribe = {}
    for c in ("attention", "engagement", "reward", "decision"):
        ok = all(isinstance(pred["predictions"]["per_variant"][v]["ranking"].get("tribe"), dict)
                 and isinstance(pred["predictions"]["per_variant"][v]["ranking"]["tribe"].get(c), list)
                 for v in ("a", "b"))
        if not ok:
            tribe[c] = "not predicted"
            continue
        r = rank_test(dwell, pred, f"tribe_{c}", n_min=nmin_pool, boot=boot)
        r["verdict"] = "exploratory (no verdict pre-registered)"
        tribe[c] = r
    res["H3_tribe_exploratory"] = tribe

    logger = pred["logger"]
    aux_names = [a["name"] for a in logger.get("aux", [])]
    units = [u["name"] for u in pred["units"]]
    ab = pred["predictions"]["a_vs_b"]
    res["H4_hero_shop_click"] = (prop_test(groups, lambda ev: ev["aux"][aux_names.index("hero_shop_kits")] > 0,
                                           ab["hero_shop_click"]["min_n_per_arm"])
                                 if "hero_shop_kits" in aux_names else "not logged")
    res["H5_packs_reach"] = (prop_test(groups, lambda ev: ev["band_ms"][units.index("packs")] >= 1000,
                                       ab["packs_reach"]["min_n_per_arm"])
                             if "packs" in units else "not logged")
    if isinstance(res["H4_hero_shop_click"], dict):
        res["H4_hero_shop_click"]["model_backs_direction"] = bool(ab["hero_shop_click"].get("model_backs_direction"))
    res["H6_add_to_cart"] = prop_test(groups, lambda ev: sum(ev["cta"]) > 0, ab["add_to_cart"]["min_n_per_arm"],
                                      descriptive=True)
    res["also"] = {
        "checkout_page_opened": prop_test(groups, lambda ev: ev["checkout"] > 0, 10**9, descriptive=True),
        "median_max_scroll_fraction": {
            v: (stats.quantile(sorted(min(1.0, ev["max_y"] / ev["doc_h"]) for ev in evs if ev["doc_h"]), 0.5)
                if any(ev["doc_h"] for ev in evs) else None) for v, evs in groups.items()},
    }
    res["claims"] = claims(res)
    return res


def claims(res: dict) -> list[str]:
    """What we can and can't say, in plain words, from the verdicts alone."""
    out = []
    h1, h1b = res["H1_primary"], res["H1b_beats_position"]
    if h1["verdict"] == "matched":
        out.append(f"Real visitors spent more time on the sections Foveacast predicted would draw the eye "
                   f"(mean per-visitor rho {h1['estimate']:+.2f}, 95% CI {_fmt_ci(h1['ci95'])}, n={h1['n']}).")
        if h1b["verdict"] == "matched":
            out.append("That held beyond what a section's position on the page explains.")
        else:
            out.append("We can't say it beats position alone: sections near the top get more time "
                       f"anyway (H1b: {h1b['verdict']}).")
    elif h1["verdict"] == "contradicted":
        out.append("Real visitors' time per section ran against the gaze ranking. Say so; don't use "
                   "the gaze ranking as a dwell predictor on this kind of page.")
    else:
        out.append(f"No conclusion on whether predicted gaze matches real time per section ({h1['verdict']}).")
    for key, label in (("H4_hero_shop_click", "use of the hero link to the packs"),
                       ("H5_packs_reach", "visitors reaching the packs")):
        r = res[key]
        if not isinstance(r, dict):
            continue
        if r["verdict"] == "matched":
            out.append(f"B increased {label}: {r['a']} vs {r['b']}, difference 95% CI {_fmt_ci(r['ci95'])}.")
            if key == "H4_hero_shop_click" and not r.get("model_backs_direction", True):
                out.append("The gaze model did not predict B's hero link would be seen, so this counts "
                           "against its call-to-action prediction, not for it.")
        elif r["verdict"] == "contradicted":
            out.append(f"B decreased {label}: {r['a']} vs {r['b']}, difference 95% CI {_fmt_ci(r['ci95'])}.")
        else:
            out.append(f"No conclusion on {label} ({r['verdict']}).")
    out.append("Add to cart: descriptive only; this test can't show an effect on buying. "
               f"A {res['H6_add_to_cart']['a']}, B {res['H6_add_to_cart']['b']}.")
    out.append("TRIBE: we don't claim anything about which page drives a stronger brain response; "
               "section-level TRIBE comparisons are exploratory.")
    out.append("Never: 'mind reading', 'proven to convert', or 'we know what visitors think'.")
    if res["interim"]:
        out.insert(0, "INTERIM look: not the pre-registered analysis; no verdict stands until the final run.")
    return out


def to_markdown(res: dict, integ: dict) -> str:
    L = ["# Ad test analysis", ""]
    if not integ["matches_posted_hash"]:
        L += ["**REFUSED: predictions.json does not match the posted hash.**", ""]
    if integ["deviations"]:
        L += ["**Deviations from the pre-registration:**", ""] + [f"- {d}" for d in integ["deviations"]] + [""]
    L += [f"predictions sha256 `{integ['predictions_sha256']}`", "", "## What we can claim", ""]
    L += [f"- {c}" for c in res["claims"]] + ["", "## Flow", "", "```", json.dumps(res["flow"], indent=2), "```", ""]

    def rank_row(name, r):
        est = "n/a" if r["estimate"] is None else f"{r['estimate']:+.3f}"
        return f"| {name} | {r['n']} | {est} | {_fmt_ci(r['ci95'])} | {r['verdict']} |"

    L += ["## Section ranking vs time on screen (mean per-visitor Spearman rho)", "",
          "| test | n | estimate | 95% CI | verdict |", "|---|---|---|---|---|",
          rank_row(f"H1 gaze {res['H1_primary']['window']} (primary)", res["H1_primary"]),
          rank_row("H1b gaze minus position", res["H1b_beats_position"]),
          rank_row("position only (reference)", res["position_baseline_alone"])]
    for v, r in res["H1c_per_variant"].items():
        L.append(rank_row(f"H1c variant {v}", r))
    for w, r in res["H2_other_windows"].items():
        L.append(rank_row(f"H2 gaze {w}", r))
    L.append(rank_row("desktop only", res["sensitivity_desktop_only"]))
    for c, r in res["H3_tribe_exploratory"].items():
        if isinstance(r, dict):
            L.append(rank_row(f"H3 TRIBE {c} (exploratory)", r))
        else:
            L.append(f"| H3 TRIBE {c} | | | | {r} |")
    L += ["", "## A vs B", "", "| metric | A | B | B-A 95% CI | Fisher p | verdict |", "|---|---|---|---|---|---|"]
    for key in ("H4_hero_shop_click", "H5_packs_reach", "H6_add_to_cart"):
        r = res[key]
        if isinstance(r, dict):
            p = "n/a" if r["fisher_p"] is None else f"{r['fisher_p']:.3f}"
            L.append(f"| {key} | {r['a']} | {r['b']} | {_fmt_ci(r['ci95'])} | {p} | {r['verdict']} |")
    L += ["", "Scroll depth (median fraction of the page reached): "
          + json.dumps(res["also"]["median_max_scroll_fraction"]), ""]
    return "\n".join(L)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m adtest.analyze", description=__doc__.split("\n\n")[0])
    ap.add_argument("--predictions", default="adtest/prereg/predictions.json")
    ap.add_argument("--events", default="adtest/data/events.jsonl")
    ap.add_argument("--expect-sha256", required=True, help="the hash posted publicly before the ad ran")
    ap.add_argument("--site", default="adtest/site/build")
    ap.add_argument("--interim", action="store_true", help="label the output as an interim look")
    ap.add_argument("--out", default="adtest/data/analysis")
    a = ap.parse_args(argv)
    pred_bytes = Path(a.predictions).read_bytes()
    pred = json.loads(pred_bytes)
    integ = integrity(pred, pred_bytes, a.expect_sha256, Path(a.site))
    if not integ["matches_posted_hash"]:
        print(f"REFUSED: {a.predictions} hashes to {integ['predictions_sha256']}, not the posted "
              f"{a.expect_sha256}. The predictions changed after they were posted.", file=sys.stderr)
        return 2
    events, bad = load_events(Path(a.events))
    res = analyze(pred, events, interim=a.interim)
    res["flow"]["unparseable_lines"] = bad
    res["integrity"] = integ
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_suffix(".json").write_text(json.dumps(res, indent=2, default=list) + "\n")
    md = to_markdown(res, integ)
    out.with_suffix(".md").write_text(md + "\n")
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
