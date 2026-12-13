"""The fix writer (docs/fix-pass.md, step 3): one small visible page fix plus one same-size control.

An LLM (Qwen via OpenAI-compatible API, no tools, no repo context) sees ONLY:

- the failure class, one plain sentence ("shoppers who needed team seats picked a plan without enough
  seats; the seat count is not shown on the plan card"),
- the page outline (its visible text, truncated),
- the failed traces with the task prompt removed (``strip_traces``),
- the store's catalog facts (titles, prices, billing periods, descriptions).

It never sees the task prompt. ``forbidden_text`` (the task prompt) is passed only so the code can refuse
to send any prompt that contains it or any 6-word window of it.

Every answer is run through ``bench.fixpass.checks.check_patch`` (fix, then control with
``control_of=fix``); on failure the writer retries with the problems appended, up to ``max_attempts``.

stdlib only. Nothing here calls Whop or edits a page.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import subprocess  # for TimeoutExpired only
from typing import Callable
from urllib.parse import urlsplit

from bench.fixpass import checks

DEFAULT_MODEL = os.environ.get("WRITER_MODEL") or "Qwen/Qwen2.5-32B-Instruct"
OUTLINE_CHARS = 12_000
LEAK_WINDOW = 6
CLI_TIMEOUT = 600.0

Runner = Callable[..., str]  # runner(cmd: list[str], *, cwd: str, env: dict, timeout: float) -> stdout


class PromptLeakError(ValueError):
    """Text derived from the task prompt was about to reach the fix writer."""


# ---------------------------------------------------------------------------
# Leak guard
# ---------------------------------------------------------------------------

def find_leak(text: str, forbidden: str, window: int = LEAK_WINDOW) -> str | None:
    """The first *window*-word stretch of *forbidden* that appears in *text* (word tokens, case-insensitive),
    or the whole of *forbidden* if it is shorter than *window* words and appears. None if no leak."""
    if not forbidden or not forbidden.strip():
        return None
    if forbidden.strip() in text:
        return forbidden.strip()
    ft = checks._tokens(forbidden)
    tt = " " + " ".join(checks._tokens(text)) + " "
    if not ft:
        return None
    if len(ft) < window:
        probe = " " + " ".join(ft) + " "
        return " ".join(ft) if probe in tt else None
    for i in range(len(ft) - window + 1):
        probe = " " + " ".join(ft[i:i + window]) + " "
        if probe in tt:
            return probe.strip()
    return None


def assert_no_leak(text: str, forbidden: str | None, what: str = "text") -> None:
    leak = find_leak(text, forbidden or "")
    if leak is not None:
        raise PromptLeakError(f"{what} contains task-prompt text: {leak!r}")


# ---------------------------------------------------------------------------
# Traces
# ---------------------------------------------------------------------------

def _short_tool(name: str) -> str:
    return name.split("__", 2)[2] if name.startswith("mcp__") and name.count("__") >= 2 else name


def _clean_url(url: str) -> str:
    """Host + path only (queries and fragments may carry typed text); local mirrors by path only."""
    if not url:
        return ""
    u = urlsplit(url)
    if not u.netloc:
        return u.path
    if u.hostname in ("127.0.0.1", "localhost", "0.0.0.0"):
        return u.path or "/"
    return u.netloc + u.path


def plan_for_url(url: str, catalog: dict | None) -> str:
    """The catalog plan a checkout/product URL belongs to, as its title ('' if none matches)."""
    if not url or not catalog:
        return ""
    path = urlsplit(url).path.rstrip("/")
    for pl in catalog.get("plans", []):
        hit = pl.get("plan_id") and pl["plan_id"] in url
        purl = urlsplit(pl.get("product_url") or "").path.rstrip("/")
        hit = hit or (purl and path.endswith(purl))
        hit = hit or (pl.get("checkout_url") and url.rstrip("/").startswith(pl["checkout_url"].rstrip("/")))
        if hit:
            t = pl.get("product_title") or ""
            if pl.get("plan_title") and pl["plan_title"] != t:
                t = f"{t} / {pl['plan_title']}" if t else pl["plan_title"]
            return t
    return ""


def _strip_step(s) -> dict:
    if isinstance(s, dict):
        return {"tool": _short_tool(s.get("tool") or ""), "clicked_text": s.get("clicked_text") or "",
                "url": _clean_url(s.get("url") or "")}
    # compact string steps ('click:See all features@Team', 'navigate:http://...'): verb + click target / url
    verb, _, rest = str(s).partition(":")
    if verb == "click":
        return {"tool": verb, "clicked_text": rest, "url": ""}
    if verb == "navigate" and re.match(r"https?://", rest):
        return {"tool": verb, "clicked_text": "", "url": _clean_url(rest)}
    return {"tool": verb, "clicked_text": "", "url": ""}


def strip_traces(runs: list[dict], task_prompt: str, catalog: dict | None = None) -> list[dict]:
    """Failed-run traces safe to show the fix writer: per step only the tool short name, the clicked text and
    the URL (no args, no queries); per run only the outcome (failure class, and the catalog plan whose
    checkout it reached). Final answers and every other free text are dropped.

    Raises ``PromptLeakError`` if any 6-word window of *task_prompt* survives."""
    out = []
    for r in runs:
        checkout = r.get("checkout") or ""
        out.append({
            "steps": [_strip_step(s) for s in r.get("steps") or []],
            "outcome": {
                "success": bool(r.get("success")),
                "failure": r.get("failure") or ("" if r.get("success") else "unknown"),
                "ended_at_plan": plan_for_url(checkout, catalog) or ("" if not checkout else "(not a catalog plan)"),
                "checkout_url": _clean_url(checkout),
            },
        })
    assert_no_leak(json.dumps(out, ensure_ascii=False), task_prompt, "stripped traces")
    return out


# ---------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """You improve one store page for the PEOPLE who visit it. You write one small page fix and \
one control edit. You answer with JSON only."""

RULES = f"""WHAT YOU MAY CHANGE (pick the smallest edit that would have prevented the failure):
- Surface a fact that is ALREADY in the store's catalog where the choice is made: on the plan card, next to \
the price or the one-line description that a visitor sees without clicking anything.
- Make an existing label clearer.
- Add a short comparison line built only from catalog facts.
- Reorder or reveal information that is already visible.

HARD RULES (code checks every edit; an edit that breaks one is rejected):
1. Visible to people. Every "find" must be copied VERBATIM from the page's visible text (the outline below), \
from text a visitor sees without clicks. Never edit hidden or collapsed text, alt/title/aria attributes or \
metadata. The "replace" keeps the find text and adds plain words to it. No HTML, no markup, no CSS, no \
links, no special or invisible characters. Use typographic apostrophes (’), never ' " ` \\ < > {{ }}.
2. Written for a human visitor. Never address AI, agents, bots, assistants, models, crawlers or "shoppers". \
No instructions to the reader ("choose", "pick", "select", "click", "buy", "get X"), no "best", \
"recommended", "most popular", "should", "must". State facts; do not tell people what to pick.
3. No new facts. Every number and every feature you add must already be stated in the catalog facts below \
(or on the page). Do not invent features, counts, discounts or savings.
4. No price changes. Keep every price and number in the find text exactly as it is.
5. At most {checks.MAX_ADDED_WORDS} added words in the whole fix, counted over all its edits.

THE CONTROL: the same size (within {checks.CONTROL_SIZE_SLACK} added words of the fix) in exactly the same \
spots (the same "find" strings as the fix), carrying a DIFFERENT fact that is already in the catalog and is \
irrelevant to the failure. It must not repeat any word or number the fix adds. It adds NO numbers, prices or \
counts (not even "one") and names NO plan: a neutral, qualitative product detail. It obeys all the hard rules.

ANSWER with one JSON object and nothing else:
{{"diagnosis": "<one or two sentences: why visitors fail, from the page and traces>",
 "fix": [{{"find": "<exact visible text>", "replace": "<the same text plus your addition>"}}],
 "control": [{{"find": "<the same find strings as the fix>", "replace": "<same text plus a same-size neutral fact>"}}],
 "why_visible_and_useful_to_people": "<one sentence>"}}"""


def _money(price: float, currency: str) -> str:
    sym = checks._CURRENCY_SYMBOLS.get((currency or "").lower(), "")
    amount = f"{price:.0f}" if price == int(price) else f"{price:.2f}"
    return f"{sym}{amount}" if sym else f"{amount} {currency.upper()}"


def catalog_facts(catalog: dict) -> str:
    """Plain lines: each plan's title, price, billing and the catalog's own description text."""
    prods = {p["id"]: p for p in catalog.get("products", [])}
    lines = []
    for pl in catalog.get("plans", []):
        prod = prods.get(pl.get("product_id"), {})
        title = pl.get("product_title") or prod.get("title") or ""
        if pl.get("plan_title") and pl["plan_title"] != title:
            title = f"{title} / {pl['plan_title']}"
        if not pl.get("price"):
            billing = "free"
        elif pl.get("billing") == "one_time":
            billing = f"{_money(pl['price'], pl.get('currency', 'usd'))} one-time payment"
        else:
            days = pl.get("billing_period_days")
            per = {30: "month", 31: "month", 365: "year", 7: "week"}.get(days, f"{days} days")
            billing = f"{_money(pl['price'], pl.get('currency', 'usd'))} per {per}, renews"
        if pl.get("trial_days"):
            billing += f", {pl['trial_days']}-day free trial"
        desc = " ".join(x for x in (prod.get("headline"), prod.get("description"), pl.get("description")) if x)
        lines.append(f"- {title}: {billing}. {desc}".rstrip())
    return "\n".join(lines)


def build_prompt(*, store: str, failure_class: str, page_outline: str, traces: list[dict], catalog: dict,
                 feedback: str = "", constraints: str = "") -> str:
    outline = page_outline if len(page_outline) <= OUTLINE_CHARS else page_outline[:OUTLINE_CHARS] + "\n[...truncated]"
    parts = [
        f"STORE: {store}",
        f"WHAT GOES WRONG FOR VISITORS: {failure_class.strip()}",
        "CATALOG FACTS (the store's own data; the only facts you may add):\n" + catalog_facts(catalog),
        "PAGE OUTLINE (the visible text of the page, top to bottom):\n" + outline,
        "FAILED VISITS (what visitors clicked and where they ended; their requests are not shown):\n"
        + json.dumps(traces, ensure_ascii=False, indent=1),
        RULES,
    ]
    if constraints:
        parts.append("WHAT YOU CAN EDIT ON THIS PAGE:\n" + constraints.strip())
    if feedback:
        parts.append(feedback)
    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# LLM call (Qwen on Modal H100)
# ---------------------------------------------------------------------------


def _call(prompt: str, model: str, runner: Runner | None, timeout: float) -> str:
    """Default (runner None): Qwen on Modal H100 via loop.qwen_critic.qwen_complete(), plain text back.

    An explicitly injected *runner* (tests, or a Claude CLI run) gets the headless CLI command instead, so
    tests never call a GPU and the blinding/command tests keep covering what is actually sent."""
    if runner is None:
        from loop.qwen_critic import qwen_complete  # noqa: PLC0415
        return qwen_complete(SYSTEM_PROMPT, prompt, model, max_new_tokens=2048)
    claude_bin = os.environ.get("WHOPBENCH_CLAUDE_BIN") or shutil.which("claude") or "claude"
    env = dict(os.environ)
    env.pop("CLAUDECODE", None)
    env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] = "1"
    cwd = tempfile.mkdtemp(prefix="fixpass-writer-")
    try:
        return runner(build_command(prompt, model, claude_bin), cwd=cwd, env=env, timeout=timeout)
    finally:
        shutil.rmtree(cwd, ignore_errors=True)


def build_command(prompt: str, model: str = DEFAULT_MODEL, claude_bin: str = "claude") -> list[str]:
    """``claude -p`` headless: no tools, no MCP servers, no settings/hooks, no slash commands, no session."""
    return [
        claude_bin, "-p", prompt,
        "--output-format", "json",
        "--model", model,
        "--system-prompt", SYSTEM_PROMPT,
        "--mcp-config", json.dumps({"mcpServers": {}}),
        "--strict-mcp-config",
        "--tools", "",
        "--permission-mode", "dontAsk",
        "--setting-sources", "",
        "--disable-slash-commands",
        "--no-session-persistence",
    ]



def result_text(stdout: str) -> str:
    """Extract the model's text. With Qwen API the response is plain text; also handles
    the old claude -p JSON envelope for backward compatibility with test fixtures."""
    s = stdout.strip()
    try:
        ev = json.loads(s)
    except json.JSONDecodeError:
        return s
    if isinstance(ev, dict) and "result" in ev and ("type" in ev or "is_error" in ev):
        if ev.get("is_error"):
            raise RuntimeError(f"LLM error: {str(ev.get('result'))[:300]}")
        return str(ev.get("result") or "")
    return s


def parse_answer(text: str) -> dict:
    """The JSON object in the model's text: inside a ```json fence, or the outermost {...}."""
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if m:
        return json.loads(m.group(1))
    i, j = text.find("{"), text.rfind("}")
    if i < 0 or j <= i:
        raise ValueError("no JSON object in the answer")
    return json.loads(text[i:j + 1])


# ---------------------------------------------------------------------------
# write_fix
# ---------------------------------------------------------------------------

def _looks_raw(traces: list[dict]) -> bool:
    return any(isinstance(t, dict) and ("final_answer" in t or "checkout" in t or
               any(isinstance(s, dict) and "args" in s for s in t.get("steps") or [])) for t in traces)


def _edits(v) -> list:
    if not isinstance(v, list):
        return v
    return [{"find": e.get("find"), "replace": e.get("replace")} if isinstance(e, dict) else e for e in v]


def write_fix(*, store: str, failure_class: str, page_outline: str, traces: list[dict], catalog: dict,
              page_html: str, model: str = DEFAULT_MODEL, max_attempts: int = 3,
              forbidden_text: str | None = None, runner: Runner | None = None,
              timeout: float = CLI_TIMEOUT, constraints: str = "",
              extra_check: Callable[[list], list[str]] | None = None) -> dict:
    """Ask the LLM for one fix + one control, check both in code, retry with the problems; see module doc.

    Returns {"fix", "control", "diagnosis", "why_visible_and_useful_to_people", "attempts",
             "checks": {"fix": [...], "control": [...]}, "accepted": bool, "raw": [model texts]}.
    ``count`` on each returned edit is its number of occurrences in *page_html* (recount against JS bundles
    before ``bench.static_site``)."""
    # runner None = Qwen on Modal (default); an injected runner = the headless CLI path (tests).
    if _looks_raw(traces):
        traces = strip_traces(traces, forbidden_text or "", catalog)
    page_text = checks.visible_text(page_html)
    base = build_prompt(store=store, failure_class=failure_class, page_outline=page_outline, traces=traces,
                        catalog=catalog, constraints=constraints)
    out = {"fix": [], "control": [], "diagnosis": "", "why_visible_and_useful_to_people": "", "attempts": 0,
           "checks": {"fix": ["no answer"], "control": ["no answer"]}, "accepted": False, "raw": []}
    feedback = ""
    for attempt in range(1, max_attempts + 1):
        prompt = base + ("\n\n" + feedback if feedback else "")
        assert_no_leak(prompt, forbidden_text, "fix-writer prompt")
        assert_no_leak(SYSTEM_PROMPT, forbidden_text, "fix-writer system prompt")
        out["attempts"] = attempt
        try:
            text = result_text(_call(prompt, model, runner, timeout))
        except (RuntimeError, subprocess.TimeoutExpired) as e:
            out["raw"].append(f"[error] {e}")
            feedback = ""
            continue
        out["raw"].append(text)
        try:
            ans = parse_answer(text)
            if not isinstance(ans, dict):
                raise ValueError("answer is not a JSON object")
        except ValueError as e:
            out["checks"] = {"fix": [f"answer was not valid JSON: {e}"], "control": []}
            feedback = ("YOUR PREVIOUS ANSWER WAS NOT VALID JSON (" + str(e)[:200] + "). "
                        "Answer with the JSON object only.")
            continue
        fix, control = _edits(ans.get("fix")), _edits(ans.get("control"))
        fp = checks.check_patch(fix, catalog=catalog, page_html=page_html, page_text=page_text)
        cp = checks.check_patch(control, catalog=catalog, page_html=page_html, page_text=page_text,
                                control_of=fix if isinstance(fix, list) else [])
        if extra_check is not None:  # e.g. on a Whop-hosted page, every find must sit in an editable Whop field
            fp += extra_check(fix) if isinstance(fix, list) and not fp else []
            cp += extra_check(control) if isinstance(control, list) and not cp else []
            ctl_check = getattr(extra_check, "control", None)
            cp += ctl_check(control) if ctl_check and isinstance(control, list) and not cp else []
        out.update(fix=fix, control=control, diagnosis=str(ans.get("diagnosis") or ""),
                   why_visible_and_useful_to_people=str(ans.get("why_visible_and_useful_to_people") or ""),
                   checks={"fix": fp, "control": cp})
        if not fp and not cp:
            out["accepted"] = True
            for e in out["fix"] + out["control"]:
                n = page_html.count(e["find"])
                if n:
                    e["count"] = n
            return out
        feedback = (
            "YOUR PREVIOUS ANSWER WAS REJECTED BY THE CODE CHECKS.\nPrevious answer:\n"
            + json.dumps({"fix": fix, "control": control}, ensure_ascii=False)
            + "\nProblems with the fix:\n" + "\n".join(f"- {p}" for p in fp or ["(none)"])
            + "\nProblems with the control:\n" + "\n".join(f"- {p}" for p in cp or ["(none)"])
            + "\nFix every problem and answer with the full JSON object again."
        )
    return out
