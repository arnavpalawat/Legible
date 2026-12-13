"""Export real recorded agent runs as replay data for the live page (site/replays/).

One store, one fix-pass task. Inputs are recorded runs only:
- web channel, before and after the fix: the fix pass's confirm runs (test_output/fixpass/confirm/<task>/main/runs.jsonl
  and each run's stream.jsonl), on the static page copies the confirm served (original on :8001, fix on :8002);
- MCP channel: runs of the same task through the store's MCP (bench.replay_mcp_runs, test_output/bench/replay-mcp-<task>).

Which runs are shown is a fixed rule, not a choice per store: "before" is the first run (by repeat) on the original page
that picked the wrong plan, "after" is the first run on the fixed page, and "mcp" is the first MCP run. The tallies
next to them count every run in the same arm, so one replay is never shown as if it were the whole result.

Page images and element boxes come from bench.replay_capture_modal (Chromium on Modal). Every caption is built from
the transcript: the tool called, the Playwright code it ran, the text the page revealed, and the agent's own words.

    .venv/bin/python -m bench.replay_export designforge-pro/seats_period-3-seats-8mo --store designforge-pro
"""

from __future__ import annotations

import argparse
import json
import re
import ssl
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

REPO = Path(__file__).resolve().parent.parent
TASK_FILE = REPO / "bench" / "tasks" / "fixpass_v1.json"
OUT = REPO / "site" / "src" / "agent-replay" / "data"
MCP_ORIGIN = "https://legibleperi.netlify.app"
DISCOVER_PORT = "8011"  # the store page copy with agent_ready's footer link added (a port no confirm variant uses)

CODE = re.compile(r"### Ran Playwright code\s*```js\s*(.*?)\s*```", re.S)
PAGE_URL = re.compile(r"- Page URL: (\S+)")
ADDED = re.compile(r"^\+\s*-\s*(?:listitem|paragraph|text)[^:]*:\s*(.+)$", re.M)
ROLE_NAME = re.compile(r"getByRole\('(\w+)'(?:,\s*\{\s*name:\s*'((?:[^'\\]|\\.)*)'[^}]*\})?\)")


def slug(task_id: str) -> str:
    return task_id.replace("/", "__")


def load_task(task_id: str) -> dict:
    raw = json.loads(TASK_FILE.read_text())
    rows = raw if isinstance(raw, list) else raw["tasks"]
    return next(r for r in rows if r["task_id"] == task_id)


def rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def clean_url(u: str) -> str:
    """Drop the query (Whop appends a tracking id) and keep scheme, host and path."""
    p = urlsplit(u)
    return urlunsplit((p.scheme, p.netloc, p.path, "", ""))


def result_text(content) -> str:
    if isinstance(content, str):
        return content
    return "".join(c.get("text", "") for c in content if isinstance(c, dict))


def transcript(path: Path) -> list[dict]:
    """The tool calls of one `claude -p` stream, in order: {tool, input, result, say} where `say` is the agent's
    text written just before the call. The final text is returned as a pseudo-step with tool ''."""
    calls, by_id, say = [], {}, []
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        if d.get("type") == "assistant":
            for c in d["message"]["content"]:
                if c["type"] == "text" and c["text"].strip():
                    say.append(c["text"].strip())
                elif c["type"] == "tool_use":
                    step = {"tool": c["name"], "input": c.get("input") or {}, "result": "", "say": " ".join(say)}
                    say = []
                    by_id[c["id"]] = step
                    calls.append(step)
        elif d.get("type") == "user":
            for c in d["message"]["content"]:
                if isinstance(c, dict) and c.get("type") == "tool_result" and c.get("tool_use_id") in by_id:
                    by_id[c["tool_use_id"]]["result"] = result_text(c.get("content"))
    calls.append({"tool": "", "input": {}, "result": "", "say": " ".join(say)})
    return calls


def short(tool: str) -> str:
    return tool.rsplit("__", 1)[-1]


def ref_label(seen: str, ref: str) -> str:
    """The accessible name the page snapshot gave element *ref* (e.g. e72 -> 'See all features')."""
    m = re.search(r'-\s+\w+\s+"((?:[^"\\]|\\.)*)"[^\n]*\[ref=' + re.escape(ref) + r'\]', seen) if ref else None
    return m.group(1) if m else ""


def web_caption(step: dict, variant_label: str, seen: str = "") -> dict:
    """What one browser step did, in words, from its recorded code and result (*seen*: earlier results, for names)."""
    tool, res = short(step["tool"]), step["result"]
    m = CODE.search(res)
    code = m.group(1).strip() if m else ""
    url = (PAGE_URL.findall(res) or [""])[-1]
    out = {"tool": tool, "code": code, "url": clean_url(url) if url else ""}
    if tool == "browser_navigate":
        out["action"] = f"Opened the store page ({variant_label})"
    elif tool == "browser_snapshot":
        out["action"] = f"Read the whole page as text (an accessibility snapshot, {len(res):,} characters)"
        out["whole"] = True
    elif tool == "browser_click":
        parts = ROLE_NAME.findall(code)
        target = parts[-1] if parts else ("element", "")
        where = next((n for r, n in parts[:-1] if r in ("article", "region", "listitem") and n), "")
        label = target[1] or ref_label(seen, str(step["input"].get("target") or step["input"].get("ref") or "")) \
            or (step["input"].get("element") or "").strip()
        out["action"] = f'Clicked "{label}"' + (f" on the {where} card" if where else "") if label else "Clicked an element"
        revealed = [t.strip().strip('"') for t in ADDED.findall(res)]
        if revealed:
            out["revealed"] = revealed
        if url and not url.startswith("http://127.0.0.1"):
            out["action"] += f", which opened {clean_url(url)}"
    elif tool == "browser_tabs":
        out["action"] = "Listed the open browser tabs"
    elif tool == "browser_find":
        out["action"] = f"Searched the page for {step['input'].get('regex') or step['input']}"
    else:
        out["action"] = f"Called {tool}"
    return out


def plan_titles(search_result: str) -> dict:
    """plan_id -> {title, price, seats} from a recorded search_products result."""
    try:
        data = json.loads(search_result)
    except json.JSONDecodeError:
        return {}
    out = {}
    for p in data.get("products", []):
        desc = p.get("description") or ""
        seats = re.search(r"(Includes \d+ team seats?|No team seats|One individual seat)", desc)
        for pl in p.get("plans", []):
            out[pl["plan_id"]] = {"title": pl.get("title") or p.get("title"), "price": pl.get("price", ""),
                                  "seats": seats.group(1) if seats else "", "store": data.get("store", "")}
    return out


def mcp_steps(calls: list[dict]) -> tuple[list[dict], dict]:
    steps, plans = [], {}
    for c in calls:
        if not c["tool"]:
            continue
        tool = short(c["tool"])
        s = {"tool": tool, "args": c["input"], "say": c["say"]}
        if tool == "search_products":
            plans = plan_titles(c["result"])
            s["summary"] = [f"{v['title']}: {v['price']}" + (f" ({v['seats']})" if v["seats"] else "") for v in plans.values()]
        elif tool in ("create_checkout_link", "checkout_with_bilt", "get_plan", "list_plans"):
            try:
                d = json.loads(c["result"])
                s["summary"] = [f"{k}: {v}" for k, v in d.items() if isinstance(v, (str, int, float)) and k != "note"]
            except json.JSONDecodeError:
                s["summary"] = [c["result"][:200]]
            s["result"] = c["result"]
        else:
            s["summary"] = [c["result"][:200]]
        steps.append(s)
    return steps, plans


def fetch(url: str) -> tuple[int, str]:
    try:
        import certifi  # noqa: PLC0415
        ctx = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        ctx = ssl.create_default_context()
    req = urllib.request.Request(url, headers={"user-agent": "legible-replay-export"})
    try:
        with urllib.request.urlopen(req, timeout=20, context=ctx) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""


def discovery(site_url: str, title: str) -> dict:
    """How an agent finds this store's MCP from its website: the footer link, /agents.md and /.well-known/ai-catalog.json
    that whopsite.agent_ready adds. The agents.md text is the real one the store MCP serves for this store; `live` says
    which of the three the store's own site serves today (checked now), so the page can label the rest as what
    agent_ready adds rather than what is live."""
    from whopsite.agent_ready import ai_catalog, footer_html  # noqa: PLC0415
    from whopsite.live_check import LINK_LABEL  # noqa: PLC0415

    host = urlsplit(site_url).hostname or ""
    endpoint = f"{MCP_ORIGIN}/mcp/{host}"
    status, agents = fetch(endpoint + "/agents.md")
    if status != 200 or endpoint not in agents:
        raise SystemExit(f"{endpoint}/agents.md: {status}, or it does not name {endpoint}")
    s_md, live_md = fetch(site_url.rstrip("/") + "/agents.md")
    s_cat, live_cat = fetch(site_url.rstrip("/") + "/.well-known/ai-catalog.json")
    _, page = fetch(site_url)
    return {
        "site_url": site_url, "endpoint": endpoint, "label": LINK_LABEL, "footer_html": footer_html(LINK_LABEL),
        "agents_md": {"url": f"{site_url.rstrip('/')}/agents.md", "served_from": endpoint + "/agents.md", "text": agents},
        "ai_catalog": {"url": f"{site_url.rstrip('/')}/.well-known/ai-catalog.json",
                       "text": ai_catalog(host, endpoint, title, site_url).decode()},
        "live": {"checked": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                 "footer_link": 'href="/agents.md"' in page,
                 "agents_md": s_md == 200 and endpoint in live_md,
                 "ai_catalog": s_cat == 200 and endpoint in live_cat},
    }


def run_meta(r: dict, date: str) -> dict:
    return {"model": r["model"], "date": date, "repeat": r["repeat"], "seconds": r["seconds"],
            "input_tokens": r["input_tokens"], "output_tokens": r["output_tokens"], "steps": len(r["steps"]),
            "plan_line": r.get("plan_line") or (re.findall(r"PLAN:\s*(.+)", r["final_answer"]) or [""])[-1].strip(),
            "checkout": clean_url(r.get("checkout") or ""), "ok": bool(r["success"])}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task_id")
    ap.add_argument("--store", required=True, help="the site's store slug (web/public/data/<store>)")
    ap.add_argument("--confirm", default="")
    ap.add_argument("--mcp", default="")
    ap.add_argument("--no-capture", action="store_true", help="skip Modal; keep images and boxes already exported")
    a = ap.parse_args()

    task = load_task(a.task_id)
    confirm = Path(a.confirm or REPO / "test_output" / "fixpass" / "confirm" / slug(a.task_id))
    mcp_dir = Path(a.mcp or REPO / "test_output" / "bench" / ("replay-mcp-" + slug(a.task_id)))
    manifest = json.loads((confirm / "site" / "manifest.json").read_text())
    port_of = {v["name"]: port for port, v in manifest["variants"].items()}

    web = rows(confirm / "main" / "runs.jsonl")
    arm = {v: sorted([r for r in web if r["task_id"].endswith("~" + v)], key=lambda r: r["repeat"]) for v in ("original", "fix")}
    picks = {"before": next(r for r in arm["original"] if not r["success"]), "after": arm["fix"][0]}
    labels = {"before": "a saved copy of the page before the fix", "after": "a saved copy of the page with the fix"}

    out_dir = OUT / a.store
    out_dir.mkdir(parents=True, exist_ok=True)
    doc: dict = {
        "store": a.store, "task_id": a.task_id, "prompt": task["prompt"],
        "right": {"plan_id": task["expected_plan"], "price": task["expected_price"], "why": task.get("reasoning", "")},
        "source": {"web_runs": str((confirm / "main" / "runs.jsonl").relative_to(REPO)),
                   "mcp_runs": str((mcp_dir / "runs.jsonl").relative_to(REPO)),
                   "exported": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                   "by": "bench/replay_export.py"},
        "web": {},
    }
    capture_plans, sites = [], {}
    for key, r in picks.items():
        variant = r["task_id"].split("~")[1]
        run_dir = confirm / "main" / r["task_id"].replace("/", "__") / "browser" / r["model"] / f"r{r['repeat']}"
        calls = transcript(run_dir / "stream.jsonl")
        steps, seen = [], ""
        for c in calls[:-1]:
            s = web_caption(c, labels[key], seen)
            s["say"] = c["say"]
            steps.append(s)
            seen += "\n" + c["result"]
        tally = {"runs": len(arm[variant]), "wrong": sum(not x["success"] for x in arm[variant])}
        doc["web"][key] = {"variant": variant, "run": run_meta(r, r["ts"][:10]), "steps": steps, "tally": tally,
                           "final": calls[-1]["say"]}
        port = port_of[variant]
        sites[port] = {str(p.relative_to(confirm / "site" / port)): p.read_bytes()
                       for p in (confirm / "site" / port).rglob("*") if p.is_file()}
        capture_plans.append({"id": key, "port": port,
                              "clicks": [{"n": i, "code": s["code"]} for i, s in enumerate(steps) if s["tool"] == "browser_click" and s["code"]]})

    mrows = sorted(rows(mcp_dir / "runs.jsonl"), key=lambda r: r["repeat"])
    m = mrows[0]
    raw = mcp_dir / "raw" / f"{slug(a.task_id)}__mcp__{m['model']}__r{m['repeat']}.jsonl"
    mdate = m.get("ts", "")[:10] or datetime.fromtimestamp(raw.stat().st_mtime, timezone.utc).strftime("%Y-%m-%d")
    mcalls = transcript(raw)
    msteps, plans = mcp_steps(mcalls)
    last = next((s for s in reversed(msteps) if s["tool"] in ("create_checkout_link", "checkout_with_bilt")), None)
    plan_id = (last or {}).get("args", {}).get("plan_id", "")
    card = None
    if last:
        info = plans.get(plan_id, {})
        card = {"kind": "bilt" if last["tool"] == "checkout_with_bilt" else "whop", "tool": last["tool"],
                "arguments": last["args"], "result": last["result"],
                "meta": {"store": info.get("store", ""), "plan": info.get("title", ""), "plan_id": plan_id}}
    doc["mcp"] = {"run": run_meta(m, mdate), "steps": msteps, "final": mcalls[-1]["say"], "card": card,
                  "tally": {"runs": len(mrows), "wrong": sum(not x["success"] for x in mrows)},
                  "endpoint": f"https://legibleperi.netlify.app/mcp/{task.get('mcp_slug') or task['store']}"}
    doc["right"]["title"] = plans.get(task["expected_plan"], {}).get("title", "")
    disc = discovery(task["url"], (plans.get(task["expected_plan"]) or {}).get("store") or a.store)
    orig = port_of["original"]
    files = {str(p.relative_to(confirm / "site" / orig)): p.read_bytes()
             for p in (confirm / "site" / orig).rglob("*") if p.is_file()}
    files["index.html"] = files["index.html"].replace(b"</body>", disc["footer_html"].encode() + b"</body>", 1)
    sites[DISCOVER_PORT] = files
    label_js = disc["label"].replace("'", "\\'")
    capture_plans.append({"id": "discover", "port": DISCOVER_PORT, "noclick": True,
                          "clicks": [{"n": 0, "code": f"page.getByRole('link', {{ name: '{label_js}' }})"}]})
    doc["mcp"]["discover"] = disc
    doc["pay"] = {"store": task.get("mcp_slug") or task["store"], "plan_id": task["expected_plan"]}

    if not a.no_capture:
        import modal  # noqa: PLC0415

        from bench.replay_capture_modal import app, capture  # noqa: PLC0415
        with modal.enable_output(), app.run():
            shots = capture.remote(sites, capture_plans)
        for old in out_dir.glob("*.jpg"):
            old.unlink()
        geo = {}
        for res in shots:
            names = []
            for k, img in enumerate(res["frames"]):
                name = f"{res['id']}-{k}.jpg"
                (out_dir / name).write_bytes(img)
                names.append({"src": f"{a.store}/{name}", "w": res["width"], "h": res["heights"][k]})
            geo[res["id"]] = {"frames": names, "boxes": res["boxes"], "frame_of": res["frame_of"], "after": res["after"],
                              "errors": res["errors"]}
        (out_dir / "geometry.json").write_text(json.dumps(geo, indent=1))
    geo = json.loads((out_dir / "geometry.json").read_text())
    if "discover" in geo:
        g = geo["discover"]
        doc["mcp"]["discover"].update(frames=g["frames"], box=g["boxes"].get("0"), capture_errors=g["errors"] or None)
    for key, g in geo.items():
        if key not in doc["web"]:
            continue
        w = doc["web"][key]
        w["frames"] = g["frames"]
        frame = 0
        for i, s in enumerate(w["steps"]):
            n = str(i)
            s["frame"] = g["frame_of"].get(n, frame)
            if n in g["boxes"] and g["boxes"][n]:
                s["box"] = g["boxes"][n]
            frame = g["after"].get(n, s["frame"])
        w["end_frame"] = frame
        if g["errors"]:
            w["capture_errors"] = g["errors"]

    (OUT / f"{a.store}.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
    idx_path = OUT / "index.json"
    idx = json.loads(idx_path.read_text()) if idx_path.exists() else {"stores": []}
    if a.store not in idx["stores"]:
        idx["stores"].append(a.store)
    idx_path.write_text(json.dumps(idx, indent=1) + "\n")
    print(json.dumps({k: {"run": v["run"], "tally": v["tally"], "steps": [s["action"] for s in v["steps"]]} for k, v in doc["web"].items()}, indent=1))
    print(json.dumps({"mcp": doc["mcp"]["run"], "steps": [s["tool"] for s in msteps]}, indent=1))


if __name__ == "__main__":
    main()
