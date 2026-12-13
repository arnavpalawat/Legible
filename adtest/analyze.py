"""Compare real visitors with the pre-registered predictions, honestly at small n.

    .venv/bin/modal run adtest/collector.py::export --out adtest/data/events.jsonl
    .venv/bin/python -m adtest.analyze --events adtest/data/events.jsonl

Refuses to run unless the sha256 of predictions.json was posted on GitHub issue #1 (the
server-timestamped witness; traffic before that comment doesn't count). Refuses, too, when
any pre-registered input (analysis code, scans, spec, PREREGISTRATION.md, site build) is
missing or changed, unless ``--allow-deviation`` is given; then every claim is labelled
"NOT AS PRE-REGISTERED".

Everything the analysis does (inclusion rules, minimum n, alpha levels, bootstrap settings,
verdict rules) is read from predictions.json's ``plan``, not from flags, so it can't be tuned
after seeing the data.

Verdict families (pre-registered):
- primary, alpha 0.05: P1, the share of visitors who take a first step toward buying
  (a pack's Color/Quantity/Add to cart, the hero link to the packs, the compare table), B > A;
- secondary, Bonferroni alpha 0.05/3 each: S1 time to first step (B sooner), S2 time per
  section follows predicted gaze (7s), S3 Add to cart B > A;
- everything else (funnel, session analytics, other windows, TRIBE, sensitivity) is
  exploratory: estimates and CIs, no verdict.

It also writes the report page (``adtest.report``): session replays (rrweb) and pointer
timelines next to the predicted gaze, and real-pointer heatmaps for A and B side by side
with Foveacast's.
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
EXPLORATORY = "exploratory (no verdict pre-registered)"
DESCRIPTIVE = "descriptive only (pre-registered as not powered)"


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


def visitors(events: list[dict], pred: dict, not_before: str | None = None) -> tuple[dict[str, list[dict]], dict]:
    """Included visitors per variant (one record each: the last snapshot of their first
    page view) and the flow of exclusions. Traffic counts only from the later of the
    predictions' own timestamp and ``not_before`` (the public witness of the hash)."""
    build = pred["inputs"]["site_build_id"]
    created = max(pred["created_at"], not_before or "")
    created_epoch = int(datetime.strptime(created, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())
    n_units = len(pred["units"])
    flow = {"event_lines": len(events), "summary_lines": sum(1 for e in events if e.get("kind") is None),
            "wrong_build": 0, "before_prereg": 0, "forced": 0,
            "page_views": 0, "visitors": 0, "sections_not_found": 0}
    last: dict[str, dict] = {}
    for ev in events:
        if ev.get("kind") is not None:  # meta, trace and replay records are joined later by page view
            continue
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
              n_min: int, boot: dict, alpha: float = 0.05, role: str = "verdict") -> dict:
    """Mean per-visitor Spearman rho between predicted and observed section time (or,
    with baseline, the mean per-visitor difference rho_key - rho_baseline). ``alpha``
    sets the CI level; ``role`` is "verdict" or "exploratory" (estimate and CI only)."""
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
    ci = stats.bootstrap_ci(vals, lambda xs: stats.mean(xs), n_boot=boot["n_boot"], alpha=alpha,
                            seed=boot["seed"]) if len(vals) >= 2 else None
    return {"n": len(vals), "undefined_ties": undefined, "estimate": est, "ci": ci, "ci_level": 1 - alpha,
            "verdict": verdict(ci, len(vals), n_min) if role == "verdict" else EXPLORATORY}


# ---------------------------------------------------------------------------
# A vs B proportions
# ---------------------------------------------------------------------------


def prop_test(groups: dict[str, list[dict]], hit, n_min: int, *, alpha: float = 0.05,
              role: str = "verdict") -> dict:
    ka = sum(1 for ev in groups["a"] if hit(ev))
    kb = sum(1 for ev in groups["b"] if hit(ev))
    na, nb = len(groups["a"]), len(groups["b"])
    ci = stats.newcombe_diff_ci(ka, na, kb, nb, alpha) if na and nb else None
    out = {"a": f"{ka}/{na}", "b": f"{kb}/{nb}",
           "rate_a": ka / na if na else None, "rate_b": kb / nb if nb else None,
           "diff_b_minus_a": (kb / nb - ka / na) if na and nb else None, "ci": ci, "ci_level": 1 - alpha,
           "fisher_p": stats.fisher_exact(ka, na - ka, kb, nb - kb) if na and nb else None,
           "min_n_per_arm": n_min}
    out["verdict"] = (verdict(ci, min(na, nb), n_min) if role == "verdict"
                      else DESCRIPTIVE if role == "descriptive" else EXPLORATORY)
    return out


# ---------------------------------------------------------------------------
# Integrity
# ---------------------------------------------------------------------------


def integrity(pred: dict, pred_bytes: bytes, expect: str, site_dir: Path | None) -> dict:
    """Every pre-registered input that is missing or changed is a deviation."""
    got = sha256_bytes(pred_bytes)
    rep = {"predictions_sha256": got, "matches_posted_hash": got == expect.strip().lower(), "deviations": []}
    dev = rep["deviations"]

    def check(label: str, p: Path, h: str) -> None:
        if not p.exists():
            dev.append(f"{label} missing: {p}")
        elif sha256_file(p) != h:
            dev.append(f"{label} changed since pre-registration: {p}")

    inp = pred["inputs"]
    for rel, h in inp["code_sha256"].items():
        check("code", ROOT / rel, h)
    for k in ("scan_a", "scan_b"):
        check(k, Path(inp[k]["path"]), inp[k]["sha256"])
    check("spec", Path(inp["spec_path"]), inp["spec_sha256"])
    check("PREREGISTRATION.md", Path(inp["preregistration_md_path"]), inp["preregistration_md_sha256"])
    sd = (pred.get("study") or {}).get("seeded")
    if sd:  # seeded study: the planted problems (A) and the loop run that produced B
        check("seed spec", Path(sd["seed_spec"]), sd["seed_spec_sha256"])
        for label, k in (("loop trajectory", "loop_trajectory"), ("B design", "b_design"),
                         ("B shopper check", "b_check_result")):
            if sd.get(k):
                check(label, Path(sd[k]), sd[f"{k}_sha256"])
        if not (sd.get("loop_trajectory") or sd.get("b_design")):
            dev.append("seeded study without a recorded source for B")
    if not site_dir or not (site_dir / "manifest.json").exists():
        dev.append(f"site build missing: {site_dir}")
    else:
        m = json.loads((site_dir / "manifest.json").read_text())
        if m.get("build_id") != inp["site_build_id"]:
            dev.append(f"local site build {m.get('build_id')} differs from the pre-registered "
                       f"{inp['site_build_id']} (events are matched on the latter)")
        if sha256_bytes(canonical_json(m.get("files", {}))) != inp["site_manifest_sha256"]:
            dev.append("site manifest differs from the pre-registered one")
        from adtest.site.build import hash_tree

        files, actual = m.get("files", {}), hash_tree(site_dir)
        bad = sorted(k for k in set(actual) | set(files) if actual.get(k) != files.get(k))
        if bad:
            dev.append(f"site files differ from the manifest: {', '.join(bad[:5])}"
                       + (f" and {len(bad) - 5} more" if len(bad) > 5 else ""))
    return rep


def withdrawn_hashes(path: Path | None = None) -> set[str]:
    """sha256s of pre-registrations withdrawn before any traffic (adtest/prereg/withdrawn.json)."""
    p = path or ROOT / "prereg" / "withdrawn.json"
    if not p.exists():
        return set()
    return {w["sha256"].lower() for w in json.loads(p.read_text()).get("withdrawn", [])}


def gh_comments(repo: str, issue: str) -> list[dict]:
    import subprocess

    out = subprocess.run(["gh", "api", f"repos/{repo}/issues/{issue}/comments", "--paginate"],
                         check=True, capture_output=True, text=True).stdout
    # --paginate concatenates JSON arrays: "[...][...]"
    return json.loads("[" + out.strip()[1:-1].replace("][", ",") + "]") if out.strip() else []


def witness(sha: str, comments: list[dict]) -> dict:
    """The earliest comment containing the hash: GitHub sets created_at server-side, so it
    proves the hash existed by then. Later edits are visible as updated_at > created_at."""
    hits = sorted((c for c in comments if sha in (c.get("body") or "")), key=lambda c: c["created_at"])
    if not hits:
        return {"found": False}
    c = hits[0]
    return {"found": True, "created_at": c["created_at"], "url": c.get("html_url"),
            "author": (c.get("user") or {}).get("login"), "edited": c.get("updated_at") != c["created_at"]}


# ---------------------------------------------------------------------------
# Main analysis
# ---------------------------------------------------------------------------


def first_step_kinds(pred: dict) -> list[str]:
    return [f["name"] for f in pred["logger"].get("first_step", [])]


def time_to_first_step(groups: dict[str, list[dict]], alpha: float, boot: dict, n_min: int) -> dict:
    """S1: P(a B visitor's first step comes before an A visitor's), no step = never."""
    inf = float("inf")
    ta = [ev["fs_ms"] if ev.get("fs_ms", -1) >= 0 else inf for ev in groups["a"]]
    tb = [ev["fs_ms"] if ev.get("fs_ms", -1) >= 0 else inf for ev in groups["b"]]
    est = stats.superiority(tb, ta)  # P(T_B < T_A)
    ci = stats.superiority_ci(tb, ta, n_boot=boot["n_boot"], alpha=alpha, seed=boot["seed"])
    shifted = (ci[0] - 0.5, ci[1] - 0.5) if ci else None

    def med(xs):
        f = sorted(x for x in xs if x != inf)
        return stats.quantile(f, 0.5) if f else None

    return {"n_a": len(ta), "n_b": len(tb), "p_b_sooner": est, "ci": ci, "ci_level": 1 - alpha,
            "median_ms_among_steppers": {"a": med(ta), "b": med(tb)},
            "verdict": verdict(shifted, min(len(ta), len(tb)), n_min)}


def _wilson_row(k: int, n: int) -> dict:
    return {"k": k, "n": n, "rate": k / n if n else None, "ci95": stats.wilson_ci(k, n) if n else None}


def funnel(groups: dict[str, list[dict]], pred: dict) -> dict:
    """landed -> packs on screen >= 1 s -> a pack's Color/Quantity/Add to cart -> Add to cart (exploratory)."""
    units = [u["name"] for u in pred["units"]]
    kinds = first_step_kinds(pred)
    pack_bits = sum(1 << i for i, k in enumerate(kinds) if k in ("pack_color", "pack_quantity", "add_to_cart"))
    pi = units.index("packs") if "packs" in units else None
    stages = [
        ("landed", lambda ev: True),
        ("packs_on_screen_1s", lambda ev: pi is not None and ev["band_ms"][pi] >= 1000),
        ("touched_a_pack", lambda ev: bool(ev.get("fs_mask", 0) & pack_bits)),
        ("add_to_cart", lambda ev: sum(ev["cta"]) > 0),
    ]
    out = {"stages": [s for s, _ in stages], "a": [], "b": [], "b_minus_a": []}
    for name, hit in stages:
        k = {v: sum(1 for ev in groups[v] if hit(ev)) for v in ("a", "b")}
        n = {v: len(groups[v]) for v in ("a", "b")}
        for v in ("a", "b"):
            out[v].append({"stage": name, **_wilson_row(k[v], n[v])})
        out["b_minus_a"].append({"stage": name, "ci95": stats.newcombe_diff_ci(k["a"], n["a"], k["b"], n["b"])
                                 if n["a"] and n["b"] else None})
    return out


def session_metrics(traces: list[dict], hover_names: list[str]) -> dict:
    """Per page view, from its trace batches: rage clicks (3+ within 1 s and 30 px), dead clicks
    (on nothing interactive), and hover-before-click hesitation on the logged targets."""
    clicks = sorted((c for t in traces for c in t["c"]), key=lambda c: c[0])
    hovers = [h for t in traces for h in t["h"]]
    rage = 0
    i = 0
    while i < len(clicks):
        j = i
        while (j + 1 < len(clicks) and clicks[j + 1][0] - clicks[i][0] <= 1000
               and abs(clicks[j + 1][1] - clicks[i][1]) <= 30 and abs(clicks[j + 1][2] - clicks[i][2]) <= 30):
            j += 1
        if j - i + 1 >= 3:
            rage += 1
            i = j + 1
        else:
            i += 1
    dead = sum(1 for c in clicks if ":" not in c[6])
    hes = []
    for c in clicks:
        # the most specific logged target the pointer was resting on when it clicked
        cover = [h for h in hovers if h[0] <= c[0] <= h[1] + 50 and not hover_names[h[2]].startswith("pack_")]
        if cover:
            h = max(cover, key=lambda h: h[0])
            hes.append({"target": hover_names[h[2]], "ms": c[0] - h[0]})
    return {"clicks": len(clicks), "rage_clicks": rage, "dead_clicks": dead, "hesitation": hes,
            "pointer_samples": sum(len(t["m"]) // 3 for t in traces)}


def _top(counter: dict, n: int = 6) -> list:
    return sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[:n]


def analytics(groups: dict[str, list[dict]], extra: dict, pred: dict) -> dict:
    """Standard per-variant session analytics (exploratory, no verdicts)."""
    units = [u["name"] for u in pred["units"]]
    kinds = first_step_kinds(pred)
    hover_names = [h["name"] for h in pred["logger"].get("hover", [])]
    out = {}
    for v, evs in groups.items():
        metas = [extra["meta"].get(ev["pv"]) for ev in evs]
        metas = [m for m in metas if m]
        sess = [session_metrics(extra["traces"].get(ev["pv"], []), hover_names) for ev in evs]
        count = lambda key: _top({k: sum(1 for m in metas if (m.get(key) or "(none)") == k)  # noqa: E731
                                  for k in {m.get(key) or "(none)" for m in metas}})
        utm_src = {}
        for m in metas:
            k = m["utm"]["source"] or "(none)"
            utm_src[k] = utm_src.get(k, 0) + 1
        navs = {i: sorted(m["nav"][i] for m in metas if m["nav"][i] >= 0) for i in range(3)}
        dur = sorted(ev["t_ms"] for ev in evs)
        exits = {}
        for ev in evs:
            k = units[ev["exit_band"]] if ev.get("exit_band", -1) >= 0 else "(off the page sections)"
            exits[k] = exits.get(k, 0) + 1
        orders = {}
        for ev in evs:
            k = " > ".join(units[i] for i in ev.get("order", [])[:3]) or "(none)"
            orders[k] = orders.get(k, 0) + 1
        fs_kind = {}
        for ev in evs:
            if ev.get("fs_kind", -1) >= 0:
                k = kinds[ev["fs_kind"]]
                fs_kind[k] = fs_kind.get(k, 0) + 1
        hes = sorted(h["ms"] for s in sess for h in s["hesitation"])
        med = lambda xs: stats.quantile(xs, 0.5) if xs else None  # noqa: E731
        out[v] = {
            "visitors": len(evs), "with_meta": len(metas),
            "device": count("device"), "os": count("os"), "browser": count("browser"),
            "utm_source": _top(utm_src), "referrer_host": count("ref_host"),
            "ad_click_id_present": sum(1 for m in metas if m["click_id"]),
            "automated_user_agent": sum(1 for m in metas if m.get("bot_ua")),
            "returning": sum(1 for m in metas if m.get("returning")),
            "load_ms_median": {"ttfb": med(navs[0]), "dom_ready": med(navs[1]), "load": med(navs[2])},
            "session_ms_median": med(dur),
            "bounced_no_interaction": sum(1 for ev in evs if ev.get("fi_ms", -1) < 0),
            "time_to_first_interaction_ms_median": med(sorted(ev["fi_ms"] for ev in evs if ev.get("fi_ms", -1) >= 0)),
            "median_max_scroll_fraction": med(sorted(min(1.0, ev["max_y"] / ev["doc_h"]) for ev in evs if ev["doc_h"])),
            "first_sections_viewed": _top(orders),
            "exit_section": _top(exits),
            "first_step_kind": _top(fs_kind),
            "visitors_with_rage_clicks": sum(1 for s in sess if s["rage_clicks"]),
            "visitors_with_dead_clicks": sum(1 for s in sess if s["dead_clicks"]),
            "hover_before_click_ms_median": med(hes),
            "visitors_with_pointer_trace": sum(1 for s in sess if s["pointer_samples"]),
            "visitors_with_replay": sum(1 for ev in evs if extra["rr"].get(ev["pv"])),
        }
    return out


def side_records(events: list[dict], pred: dict) -> dict:
    """meta, trace and replay records by page view (same build, not forced)."""
    build = pred["inputs"]["site_build_id"]
    out = {"meta": {}, "traces": {}, "rr": {}}
    for ev in events:
        k = ev.get("kind")
        if k not in ("meta", "trace", "rr") or ev.get("build") != build or ev.get("forced"):
            continue
        if k == "meta":
            out["meta"].setdefault(ev["pv"], ev)
        elif k == "trace":
            out["traces"].setdefault(ev["pv"], []).append(ev)
        else:
            out["rr"].setdefault(ev["pv"], []).append(ev["seq"])
    for v in out["traces"].values():
        v.sort(key=lambda t: t["seq"])
    return out


def analyze(pred: dict, events: list[dict], *, interim: bool = False, not_before: str | None = None,
            deviations: list[str] | None = None) -> dict:
    plan = pred["plan"]
    boot = plan["bootstrap"]
    a1, a2 = plan["alpha"]["primary"], plan["alpha"]["secondary_each"]
    groups, flow = visitors(events, pred, not_before)
    extra = side_records(events, pred)
    dwell = {v: [ev for ev in evs if ev["active_ms"] >= plan["dwell_min_active_ms"]] for v, evs in groups.items()}
    flow["bounced_under_min_active"] = {v: len(groups[v]) - len(dwell[v]) for v in groups}
    desktop = {v: [ev for ev in evs if ev["vw"] >= 1024] for v, evs in dwell.items()}
    busy = plan["busy_ip_loads_10min"]
    # unknown counts (collector restarted) are treated as busy: this analysis keeps only
    # page views known to come from a quiet source
    quiet = {v: [ev for ev in evs if ev.get("ip_loads_10min") is not None and ev["ip_loads_10min"] <= busy]
             for v, evs in dwell.items()}
    flow["busy_ip_page_views"] = {v: sum(1 for ev in dwell[v] if (ev.get("ip_loads_10min") or 0) > busy)
                                  for v in dwell}
    flow["unknown_ip_count_page_views"] = {v: sum(1 for ev in dwell[v] if ev.get("ip_loads_10min") is None)
                                           for v in dwell}
    humans = {v: [ev for ev in evs if not (extra["meta"].get(ev["pv"]) or {}).get("bot_ua")]
              for v, evs in groups.items()}
    pw = pred["predictions"]["primary_window"]
    nmin_pool, nmin_var = plan["min_n"]["pooled_rank"], plan["min_n"]["per_variant_rank"]
    ab = pred["predictions"]["a_vs_b"]
    kinds = first_step_kinds(pred)

    def rt(gr, key, *, role="exploratory", alpha=0.05, n_min=nmin_pool, baseline=None):
        return rank_test(gr, pred, key, baseline=baseline, n_min=n_min, boot=boot, alpha=alpha, role=role)

    stepped = lambda ev: ev.get("fs_ms", -1) >= 0  # noqa: E731
    res: dict = {"interim": interim, "flow": flow, "deviations": list(deviations or []),
                 "design": {"seeded": bool((pred.get("study") or {}).get("seeded"))}}
    # primary
    res["P1_first_step"] = prop_test(groups, stepped, ab["first_step"]["min_n_per_arm"], alpha=a1)
    res["P1_first_step"]["model_backs_direction"] = bool(ab["first_step"].get("model_backs_direction"))
    # secondaries (Bonferroni)
    res["S1_time_to_first_step"] = time_to_first_step(groups, a2, boot, ab["time_to_first_step"]["min_n_per_arm"])
    res["S2_dwell_follows_gaze"] = {"window": pw, **rt(dwell, f"gaze_{pw}", role="verdict", alpha=a2)}
    res["S3_add_to_cart"] = prop_test(groups, lambda ev: sum(ev["cta"]) > 0, ab["add_to_cart"]["min_n_per_arm"],
                                      alpha=a2)
    # exploratory
    res["S2b_gaze_beats_position"] = rt(dwell, f"gaze_{pw}", baseline="position")
    res["position_baseline_alone"] = rt(dwell, "position")
    res["S2c_per_variant"] = {v: rt({v: dwell[v]}, f"gaze_{pw}", n_min=nmin_var) for v in ("a", "b")}
    res["S2d_other_windows"] = {w: rt(dwell, f"gaze_{w}") for w in ("1s", "3s", "7s") if w != pw}
    tribe = {}
    for c in ("attention", "engagement", "reward", "decision"):
        ok = all(isinstance(pred["predictions"]["per_variant"][v]["ranking"].get("tribe"), dict)
                 and isinstance(pred["predictions"]["per_variant"][v]["ranking"]["tribe"].get(c), list)
                 for v in ("a", "b"))
        tribe[c] = rt(dwell, f"tribe_{c}") if ok else "not predicted"
    res["S2e_tribe"] = tribe
    res["sensitivity"] = {
        "P1_without_automated_user_agents": prop_test(humans, stepped, 10**9, role="exploratory"),
        "S2_desktop_only": rt(desktop, f"gaze_{pw}"),
        "S2_without_busy_ips": rt(quiet, f"gaze_{pw}"),
    }
    logger = pred["logger"]
    aux_names = [a["name"] for a in logger.get("aux", [])]
    units = [u["name"] for u in pred["units"]]
    if "hero_shop_kits" in aux_names:
        res["E1_hero_link_clicks"] = prop_test(groups, lambda ev: ev["aux"][aux_names.index("hero_shop_kits")] > 0,
                                               10**9, role="exploratory")
    if "packs" in units:
        res["E2_packs_reached"] = prop_test(groups, lambda ev: ev["band_ms"][units.index("packs")] >= 1000,
                                            10**9, role="exploratory")
    res["first_step_by_kind"] = {k: prop_test(groups, lambda ev, i=i: bool(ev.get("fs_mask", 0) & (1 << i)),
                                              10**9, role="exploratory") for i, k in enumerate(kinds)}
    res["funnel"] = funnel(groups, pred)
    res["analytics"] = analytics(groups, extra, pred)
    res["also"] = {"checkout_page_opened": prop_test(groups, lambda ev: ev["checkout"] > 0, 10**9,
                                                     role="exploratory")}
    res["claims"] = claims(res)
    if res["deviations"]:
        _label_verdicts(res)
    return res


def _label_verdicts(node) -> None:
    """Prefix every verdict in the results, so no table or JSON field quotes one bare."""
    if isinstance(node, dict):
        if isinstance(node.get("verdict"), str):
            node["verdict"] = "NOT AS PRE-REGISTERED: " + node["verdict"]
        for v in node.values():
            _label_verdicts(v)


SEEDED_SCOPE = ("A is a seeded copy of DeskTangle Supply with planted problems (listed in the pre-registration); "
                "B is an agent-designed full fix of A (written by Claude, not the optimisation loop's output). Any "
                "result is about fixing planted problems on a copy of a real store, never about improving the real "
                "store.")


def claims(res: dict) -> list[str]:
    """What we can and can't say, in plain words, from the verdicts alone."""
    out = []
    seeded = bool((res.get("design") or {}).get("seeded"))
    p1 = res["P1_first_step"]
    lvl = lambda r: f"{r['ci_level']:.1%} CI"  # noqa: E731
    if p1["verdict"] == "matched":
        what = ("B is an agent-designed full fix of problems we planted on a copy of the store; this is evidence "
                "that the fix changed what visitors did on this copy, not that the loop or the real store did." if seeded else
                "B is one text-only edit chosen from the gaze findings; this is evidence for that edit on this page.")
        out.append(f"More visitors took a first step toward buying on B than on A: {p1['a']} vs {p1['b']}, "
                   f"difference {lvl(p1)} {_fmt_ci(p1['ci'])}, Fisher p = {p1['fisher_p']:.3f}. {what}")
        if not p1.get("model_backs_direction", True):
            out.append("The gaze model did not predict the direction of B vs A, so this result supports the "
                       "fix, not the gaze model's prediction.")
    elif p1["verdict"] == "contradicted":
        worse = ("the agent-designed fix, which AI shoppers did better on, made things worse for people on this copy."
                 if seeded else "this round of the fix made things worse.")
        out.append(f"Fewer visitors took a first step on B than on A: {p1['a']} vs {p1['b']}, difference "
                   f"{lvl(p1)} {_fmt_ci(p1['ci'])}. Say so: {worse}")
    else:
        out.append(f"No conclusion on whether B gets more first steps than A ({p1['verdict']}; "
                   f"A {p1['a']}, B {p1['b']}). Don't round this up to 'promising'.")
    s1 = res["S1_time_to_first_step"]
    if s1["verdict"] == "matched":
        out.append(f"B visitors took their first step sooner (P(B sooner) = {s1['p_b_sooner']:.2f}, "
                   f"{lvl(s1)} {_fmt_ci(s1['ci'])}; secondary).")
    elif s1["verdict"] == "contradicted":
        out.append(f"A visitors took their first step sooner (P(B sooner) = {s1['p_b_sooner']:.2f}; secondary).")
    else:
        out.append(f"No conclusion on time to first step ({s1['verdict']}).")
    s2 = res["S2_dwell_follows_gaze"]
    if s2["verdict"] == "matched":
        out.append(f"Sections our per-section gaze score ranks higher (Foveacast {s2['window']}: the mean saliency "
                   "of each section's own crop) got more time on screen from real visitors (mean per-visitor "
                   f"rho {s2['estimate']:+.2f}, {lvl(s2)} {_fmt_ci(s2['ci'])}, n={s2['n']}; secondary). Time on "
                   "screen is not gaze, and crop-level scores are not shares of the page.")
    elif s2["verdict"] == "contradicted":
        out.append("Real visitors' time per section ran against our per-section gaze ranking (secondary). "
                   "Say so; don't use that ranking to predict where time goes on this kind of page.")
    else:
        out.append(f"No conclusion on whether time per section follows predicted gaze ({s2['verdict']}).")
    s3 = res["S3_add_to_cart"]
    if s3["verdict"] == "matched":
        out.append(f"B increased Add to cart: {s3['a']} vs {s3['b']} ({lvl(s3)} {_fmt_ci(s3['ci'])}; secondary).")
    elif s3["verdict"] == "contradicted":
        out.append(f"B decreased Add to cart: {s3['a']} vs {s3['b']} ({lvl(s3)} {_fmt_ci(s3['ci'])}; secondary).")
    else:
        out.append(f"No conclusion on Add to cart ({s3['verdict']}; A {s3['a']}, B {s3['b']}).")
    out.append("Everything else (gaze vs position, per variant, other windows, TRIBE, hero link, packs reached, "
               "funnel, session analytics, sensitivity analyses) is exploratory: estimates, not findings.")
    out.append("A matched primary verdict still has about a 5% chance of being noise; the three secondary "
               "tests share a 5% family-wise error rate.")
    out.append("Nobody could buy (orders are unavailable), so none of this measures sales.")
    if seeded:
        out.append(SEEDED_SCOPE)
    out.append("Never: 'mind reading', 'proven to convert', or 'we know what visitors think'.")
    if res.get("deviations"):
        out = ["NOT AS PRE-REGISTERED: " + c for c in out]
        out.insert(0, "NOT AS PRE-REGISTERED (changed: " + "; ".join(res["deviations"]) + ")")
    if res["interim"]:
        out.insert(0, "INTERIM look: not the pre-registered analysis; no verdict stands until the final run.")
    return out


def to_markdown(res: dict, integ: dict) -> str:
    L = ["# Ad test analysis", ""]
    if integ["deviations"]:
        L += ["**Deviations from the pre-registration:**", ""] + [f"- {d}" for d in integ["deviations"]] + [""]
    w = integ.get("witness", {})
    L += [f"predictions sha256 `{integ['predictions_sha256']}`"
          + (f", posted {w['created_at']} ({w.get('url')})" if w.get("found") else ""), "",
          "## What we can claim", ""]
    L += [f"- {c}" for c in res["claims"]] + ["", "## Flow", "", "```", json.dumps(res["flow"], indent=2), "```", ""]

    def prop_row(name, r):
        p = "n/a" if r["fisher_p"] is None else f"{r['fisher_p']:.3f}"
        return f"| {name} | {r['a']} | {r['b']} | {r['ci_level']:.1%} {_fmt_ci(r['ci'])} | {p} | {r['verdict']} |"

    def rank_row(name, r):
        est = "n/a" if r["estimate"] is None else f"{r['estimate']:+.3f}"
        return f"| {name} | {r['n']} | {est} | {r['ci_level']:.1%} {_fmt_ci(r['ci'])} | {r['verdict']} |"

    L += ["## Primary and secondary (A vs B)", "", "| test | A | B | B-A CI | Fisher p | verdict |",
          "|---|---|---|---|---|---|", prop_row("P1 first step (primary)", res["P1_first_step"]),
          prop_row("S3 add to cart (secondary)", res["S3_add_to_cart"])]
    s1 = res["S1_time_to_first_step"]
    est = "n/a" if s1["p_b_sooner"] is None else f"{s1['p_b_sooner']:.3f}"
    L += ["", f"S1 time to first step (secondary): P(B sooner) = {est}, {s1['ci_level']:.1%} CI "
          f"{_fmt_ci(s1['ci'])}, median ms among those who stepped {s1['median_ms_among_steppers']}: "
          f"**{s1['verdict']}**", ""]
    L += ["## Time per section vs predicted gaze (mean per-visitor Spearman rho)", "",
          "| test | n | estimate | CI | verdict |", "|---|---|---|---|---|",
          rank_row(f"S2 gaze {res['S2_dwell_follows_gaze']['window']} (secondary)", res["S2_dwell_follows_gaze"]),
          rank_row("S2b gaze minus position", res["S2b_gaze_beats_position"]),
          rank_row("position only (reference)", res["position_baseline_alone"])]
    for v, r in res["S2c_per_variant"].items():
        L.append(rank_row(f"S2c variant {v}", r))
    for win, r in res["S2d_other_windows"].items():
        L.append(rank_row(f"S2d gaze {win}", r))
    for c, r in res["S2e_tribe"].items():
        L.append(rank_row(f"S2e TRIBE {c}", r) if isinstance(r, dict) else f"| S2e TRIBE {c} | | | | {r} |")
    L.append(rank_row("sensitivity: desktop only", res["sensitivity"]["S2_desktop_only"]))
    L.append(rank_row("sensitivity: without busy IPs", res["sensitivity"]["S2_without_busy_ips"]))
    L += ["", "## Exploratory A vs B", "", "| metric | A | B | B-A CI | Fisher p | note |", "|---|---|---|---|---|---|"]
    for key in ("E1_hero_link_clicks", "E2_packs_reached"):
        if key in res:
            L.append(prop_row(key, res[key]))
    L.append(prop_row("P1 without automated user agents", res["sensitivity"]["P1_without_automated_user_agents"]))
    for k, r in res["first_step_by_kind"].items():
        L.append(prop_row(f"first step: {k}", r))
    L.append(prop_row("opened the checkout page", res["also"]["checkout_page_opened"]))
    f = res["funnel"]
    L += ["", "## Funnel (exploratory)", "", "| stage | A | B | B-A 95% CI |", "|---|---|---|---|"]
    for i, st in enumerate(f["stages"]):
        ra, rb = f["a"][i], f["b"][i]
        fmt = lambda r: f"{r['k']}/{r['n']}" + (f" ({r['rate']:.0%}, {_fmt_ci(r['ci95'])})" if r["n"] else "")  # noqa: E731
        L.append(f"| {st} | {fmt(ra)} | {fmt(rb)} | {_fmt_ci(f['b_minus_a'][i]['ci95'])} |")
    L += ["", "## Session analytics (exploratory)", "", "```", json.dumps(res["analytics"], indent=1), "```", ""]
    return "\n".join(L)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m adtest.analyze", description=__doc__.split("\n\n")[0])
    ap.add_argument("--predictions", default="adtest/prereg/predictions.json")
    ap.add_argument("--events", default="adtest/data/events.jsonl")
    ap.add_argument("--expect-sha256",
                    help="hash to check against; required with --no-witness, where nothing proves it was "
                         "posted (hence a deviation)")
    ap.add_argument("--witness", default="arnavpalawat/eeg-peri#1",
                    help="GitHub issue whose comments must contain the hash (default: %(default)s)")
    ap.add_argument("--no-witness", action="store_true", help="offline: skip the GitHub check (a deviation)")
    ap.add_argument("--allow-deviation", action="store_true",
                    help="run despite changed inputs; every claim is labelled NOT AS PRE-REGISTERED")
    ap.add_argument("--site", default="adtest/site/build")
    ap.add_argument("--interim", action="store_true", help="label the output as an interim look")
    ap.add_argument("--out", default="adtest/data/analysis")
    ap.add_argument("--report", default="adtest/data/report", help="report page directory ('' to skip)")
    a = ap.parse_args(argv)
    pred_bytes = Path(a.predictions).read_bytes()
    pred = json.loads(pred_bytes)
    own = sha256_bytes(pred_bytes)
    if own in withdrawn_hashes():
        print(f"REFUSED: {a.predictions} ({own}) is a WITHDRAWN pre-registration (adtest/prereg/withdrawn.json).",
              file=sys.stderr)
        return 2
    if a.no_witness and not a.expect_sha256:
        print("REFUSED: --no-witness needs --expect-sha256 (the hash that was posted).", file=sys.stderr)
        return 2
    integ = integrity(pred, pred_bytes, a.expect_sha256 or own, Path(a.site))
    if not integ["matches_posted_hash"]:
        print(f"REFUSED: {a.predictions} hashes to {own}, not the posted {a.expect_sha256}. "
              "The predictions changed after they were posted.", file=sys.stderr)
        return 2
    not_before = None
    if a.no_witness:
        integ["deviations"].append("public witness not checked (--no-witness)")
        integ["witness"] = {"checked": False}
    else:
        repo, _, issue = a.witness.partition("#")
        w = witness(own, gh_comments(repo, issue))
        integ["witness"] = {"checked": True, "where": a.witness, **w}
        if not w["found"]:
            print(f"REFUSED: the hash {own} of {a.predictions} was never posted on {a.witness}, so "
                  "nothing shows these predictions existed before the traffic.", file=sys.stderr)
            return 2
        not_before = w["created_at"]
        if w["edited"]:
            integ["deviations"].append(f"the witness comment was edited after posting ({w['url']})")
    if integ["deviations"] and not a.allow_deviation:
        print("REFUSED: inputs differ from the pre-registration:\n  - " + "\n  - ".join(integ["deviations"])
              + "\nRe-run with --allow-deviation to analyse anyway; every claim is then labelled "
              "NOT AS PRE-REGISTERED.", file=sys.stderr)
        return 3
    events, bad = load_events(Path(a.events))
    res = analyze(pred, events, interim=a.interim, not_before=not_before, deviations=integ["deviations"])
    res["flow"]["unparseable_lines"] = bad
    res["integrity"] = integ
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_suffix(".json").write_text(json.dumps(res, indent=2, default=list) + "\n")
    md = to_markdown(res, integ)
    out.with_suffix(".md").write_text(md + "\n")
    print(md)
    if a.report:
        from adtest import report

        groups, _ = visitors(events, pred, not_before)
        page = report.build(pred, events, groups, res, rr_dir=Path(a.events).parent / "rr",
                            site_dir=Path(a.site), out=Path(a.report))
        print(f"\nreport: {page}  (serve it: .venv/bin/python -m http.server -d {a.report} 8000)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
