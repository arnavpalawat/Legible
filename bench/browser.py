"""WhopBench browser channel: Claude shops a store in a real browser.

The shopper is Claude driving headless Chromium through the Playwright MCP
server (``@playwright/mcp``), launched through the same ``claude -p`` harness
as the MCP channel (``bench.harness.run_agent``) so turns and tokens are
comparable. The browser runs on Modal (CPU container, ``bench.browser_modal``)
and the local harness reaches it over HTTP through a Modal tunnel; nothing
heavy runs on the Mac. Playbook: docs/workflows/swarm-orchestration.md §3
(DOM browser channel, agent lifecycle). Uses String stealth browser when
STRING_API_KEY is set, otherwise local Chromium on Modal.

Safety (CLAUDE.md hard rules, playbook §9.3): agents never pay. The shopper
gets only the read/click subset of the Playwright tools. Typing, form fill,
key presses, file upload, drag/drop and page scripting are not allowed, so it
cannot enter payment details or submit a payment form even if it tried. The
system prompt also tells it to stop at the checkout page.

Bench -> brain link: after the run, every step where the shopper chose what
to click (click, select, or a navigate to a URL it read off the page) gets a
brain ``Snapshot`` of the page it was looking at, captured by URL with
``brain.snapshot.capture_snapshot`` (Chromium in the Modal container, copied
back into the run dir). The path goes into
``Step.snapshot``. Per-step details that the shared ``Step`` has no field for
(the aria ref clicked, its card context, whether the page had client-side
state the URL cannot reproduce) go to ``browser_steps.json`` beside
``run.json``; ``bench.to_brain`` reads both.

CLI::

    python -m bench.browser --stores glowup-fitness,codementor-elite \
        --model claude-sonnet-5-5 --repeats 1 --out test_output/bench
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urldefrag, urljoin, urlsplit

from bench.harness import SHOPPER_RULES, mcp_server_config
from bench.schema import RunResult, Step, Task

logger = logging.getLogger(__name__)

SERVER = "playwright"
PREFIX = f"mcp__{SERVER}__"
MAX_TURNS = 30  # playbook §3.3 MAX_STEPS
RUN_TIMEOUT = 600.0  # seconds; a browser run is slower than an MCP run

# Read and click only. No browser_type / fill_form / press_key / file_upload /
# evaluate / run_code_unsafe / drag / drop: the shopper cannot fill a form.
BROWSER_TOOLS = (
    "browser_navigate",
    "browser_navigate_back",
    "browser_snapshot",
    "browser_click",
    "browser_hover",
    "browser_select_option",
    "browser_find",
    "browser_wait_for",
    "browser_tabs",
    "browser_close",
)
ALLOWED_TOOLS = [PREFIX + t for t in BROWSER_TOOLS]

# Steps where the shopper chose something on the page. A browser_navigate is
# one too when its URL is a link on the page it was on (``build_steps``): the
# shopper read the href off a snapshot or find result and opened it directly.
CHOICE_TOOLS = {"browser_click", "browser_select_option"}
NAVIGATE = "browser_navigate"

# The shared shopper rules (same words as the MCP channel) + the browser part.
SYSTEM_PROMPT = SHOPPER_RULES + """

Browser:
- You shop on the store's website in a web browser. Read the page with browser_snapshot; click links and buttons.
- Stop as soon as you reach the checkout page for the plan that fits the request. Do not go past it: never fill in or submit a payment or checkout form.
- End your answer with these two lines:
CHECKOUT: <the full URL of the checkout page you reached, or "none">
PLAN: <the plan name and price you chose>"""


def user_prompt(task: Task) -> str:
    return f"{task.prompt}\n\nThe store's website: {task.url}"


def mcp_config(mcp_url: str) -> dict:
    """claude -p MCP config for the Playwright MCP server at *mcp_url*
    (streamable HTTP, served from Modal by ``bench.browser_modal``)."""
    return mcp_server_config(SERVER, mcp_url, "http")


def short_tool(name: str) -> str:
    return name[len(PREFIX):] if name.startswith(PREFIX) else name


# ---------------------------------------------------------------------------
# Stream-json -> tool calls
# ---------------------------------------------------------------------------


@dataclass
class Call:
    id: str
    name: str
    input: dict
    result: str = ""
    is_error: bool = False


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        out = []
        for c in content:
            if isinstance(c, dict) and c.get("type") == "text":
                out.append(c.get("text", ""))
            elif isinstance(c, str):
                out.append(c)
        return "\n".join(out)
    return ""


def extract_calls(events: Iterable[dict]) -> list[Call]:
    """Tool calls with their result text, in order, from ``claude -p
    --output-format stream-json`` events."""
    calls: list[Call] = []
    by_id: dict[str, Call] = {}
    for ev in events:
        msg = ev.get("message")
        if not isinstance(msg, dict):  # e.g. a permission-denial system event carries a str
            continue
        content = msg.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            if ev.get("type") == "assistant" and block.get("type") == "tool_use":
                c = Call(id=block.get("id", ""), name=block.get("name", ""), input=block.get("input") or {})
                calls.append(c)
                by_id[c.id] = c
            elif ev.get("type") == "user" and block.get("type") == "tool_result":
                c = by_id.get(block.get("tool_use_id", ""))
                if c is not None:
                    c.result = _content_text(block.get("content"))
                    c.is_error = bool(block.get("is_error"))
    return calls


# ---------------------------------------------------------------------------
# Aria snapshots (Playwright MCP YAML): ref -> node
# ---------------------------------------------------------------------------

_LINE_RE = re.compile(r'^(?P<indent>\s*)- (?P<role>[\w-]+)(?: "(?P<name>(?:[^"\\]|\\.)*)")?(?P<rest>.*)$')
_REF_RE = re.compile(r"\[ref=([^\]]+)\]")
_URL_LINE_RE = re.compile(r'^\s*- /url: "?(?P<url>[^"]*)"?\s*$')
_PAGE_URL_RE = re.compile(r"^- Page URL: (\S+)", re.M)
_SNAPSHOT_FILE_RE = re.compile(r"\[Snapshot\]\(([^)]+\.ya?ml)\)")
# YAML single-quotes a line whose text has a colon: - 'link "Next: Plans" [ref=e1780]':
_QUOTED_LINE_RE = re.compile(r"^(?P<head>\s*- )'(?P<body>.*)'(?P<colon>:?)\s*$")
_FIND_SPLIT_RE = re.compile(r"^-{4,}\s*$", re.M)
HEADING_ROLES = {"heading"}
CARD_ROLES = {"article"}  # a card even when its heading was not in view (a find match elides it)


@dataclass
class AriaNode:
    ref: str
    role: str
    name: str
    text: str  # inline text after the colon (e.g. 'generic [ref=e30]: $19')
    parent: str | None
    depth: int
    order: int
    url: str = ""  # link target (- /url: ...)
    children: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return self.name or self.text


class AriaIndex:
    """Refs seen so far in the page snapshots the agent got, newest wins."""

    def __init__(self) -> None:
        self.nodes: dict[str, AriaNode] = {}

    def update(self, yaml_text: str, merge: bool = False) -> int:
        """Index the refs in one aria tree. ``merge``: the tree is a partial
        view (a browser_find match), so a ref seen before keeps its known
        children and URL and gains the new ones, instead of being replaced."""
        stack: list[AriaNode] = []
        added = 0
        order = len(self.nodes)
        last: AriaNode | None = None
        fresh: dict[str, AriaNode] = {}
        for line in yaml_text.splitlines():
            q = _QUOTED_LINE_RE.match(line)
            if q:
                line = q.group("head") + q.group("body").replace("''", "'") + q.group("colon")
            m_url = _URL_LINE_RE.match(line)
            if m_url and last is not None:
                last.url = m_url.group("url")
                continue
            m = _LINE_RE.match(line)
            if not m:
                continue
            ref_m = _REF_RE.search(m.group("rest"))
            depth = len(m.group("indent"))
            while stack and stack[-1].depth >= depth:
                stack.pop()
            if not ref_m:
                last = None
                continue
            rest = m.group("rest")
            text = ""
            if ":" in rest:
                tail = rest.rsplit("]", 1)[-1]
                if tail.startswith(":"):
                    text = tail[1:].strip().strip('"')
            node = AriaNode(
                ref=ref_m.group(1),
                role=m.group("role"),
                name=(m.group("name") or "").replace('\\"', '"'),
                text=text,
                parent=stack[-1].ref if stack else None,
                depth=depth,
                order=order,
            )
            order += 1
            if stack:
                stack[-1].children.append(node.ref)
            stack.append(node)
            fresh[node.ref] = node
            last = node
            added += 1
        if merge:
            for ref, node in fresh.items():
                old = self.nodes.get(ref)
                if old is None:
                    continue
                node.children = old.children + [c for c in node.children if c not in old.children]
                node.url = node.url or old.url
                node.parent = node.parent or old.parent
                node.order = old.order
        self.nodes.update(fresh)
        return added

    def update_find(self, result: str) -> int:
        """Index a browser_find result: match subtrees separated by ``----``
        lines, each rooted at the page root, with elided siblings (``...``)."""
        return sum(self.update(block, merge=True) for block in _FIND_SPLIT_RE.split(result))

    def descendants(self, ref: str) -> list[AriaNode]:
        out: list[AriaNode] = []
        todo = list(self.nodes[ref].children) if ref in self.nodes else []
        while todo:
            r = todo.pop(0)
            n = self.nodes.get(r)
            if n is None:
                continue
            out.append(n)
            todo[0:0] = n.children
        return out

    def context(self, ref: str, max_items: int = 20) -> list[str]:
        """Texts of the nearest enclosing block that has a heading or is an
        article (a plan card), excluding the node itself. Used to tell
        identical buttons apart."""
        node = self.nodes.get(ref)
        while node is not None and node.parent is not None:
            parent = self.nodes.get(node.parent)
            if parent is None:
                break
            desc = self.descendants(parent.ref)
            if parent.role in CARD_ROLES or any(d.role in HEADING_ROLES for d in desc):
                texts = [d.label for d in desc if d.ref != ref and d.label]
                return texts[:max_items]
            node = parent
        return []

    def find_link(self, url: str, base: str) -> AriaNode | None:
        """The link whose href is *url* (relative hrefs resolved against
        *base*; fragment and trailing slash ignored). An exact match wins;
        else one that differs only in the query string (Whop adds tracking
        params such as ?_swuid=...). Newest wins among equals."""
        def absu(u: str) -> str:
            return urljoin(base, u) if base else u

        want = absu(url)
        for norm in (_norm_url, _norm_url_noquery):
            best = None
            for n in self.nodes.values():
                if n.url and norm(absu(n.url)) == norm(want):
                    if best is None or n.order > best.order:
                        best = n
            if best is not None:
                return best
        return None


def _norm_url(u: str) -> str:
    u = urldefrag(u.strip())[0]
    return u.rstrip("/").lower()


def _norm_url_noquery(u: str) -> str:
    p = urlsplit(u.strip())
    return (p.scheme + "://" + p.netloc + p.path).rstrip("/").lower()


def _page_key(u: str) -> str:
    """One aria index per page: refs belong to the page they were read on."""
    return _norm_url_noquery(u) if u else ""


def _same_page(a: str, b: str) -> bool:
    return bool(a) and bool(b) and _norm_url(a) == _norm_url(b)


# ---------------------------------------------------------------------------
# Calls -> Steps
# ---------------------------------------------------------------------------


@dataclass
class StepMeta:
    """What a shared Step has no field for; written to browser_steps.json."""

    n: int
    tool: str
    decision: bool = False  # the shopper chose what to click/open on page_url
    page_url: str = ""  # page the shopper was looking at when it acted
    aria_ref: str = ""  # Playwright ref it clicked (e.g. "e33")
    element: str = ""  # the shopper's own description of the target
    href: str = ""  # link target of what it clicked
    context: list[str] = field(default_factory=list)  # card texts around the target
    reproducible: bool = True  # page_url alone reproduces the page it saw
    state_note: str = ""
    capture_error: str = ""


def build_steps(calls: list[Call], snapshot_dir: str | Path | None = None) -> tuple[list[Step], list[StepMeta]]:
    """Turn tool calls into Steps (+ metas), tracking the page URL and the
    refs the agent could see. ``snapshot_dir`` is the Playwright MCP
    ``--output-dir``, used to read snapshot files a result links to."""
    pages: dict[str, AriaIndex] = {}  # page key -> refs the agent read on that page

    def aria_for(page: str) -> AriaIndex:
        return pages.setdefault(_page_key(page), AriaIndex())

    steps: list[Step] = []
    metas: list[StepMeta] = []
    url = ""
    state_steps: list[int] = []  # same-URL clicks that may have changed client state
    for n, c in enumerate(calls, start=1):  # Step.n is 1-based
        tool = short_tool(c.name)
        before = url
        meta = StepMeta(n=n, tool=tool, page_url=before)
        clicked = ""
        aria = aria_for(before)

        if tool in CHOICE_TOOLS:
            ref = str(c.input.get("target") or c.input.get("ref") or "")
            node = aria.nodes.get(ref)
            meta.aria_ref = ref
            meta.element = str(c.input.get("element", ""))
            if node is not None:
                clicked = node.label
                meta.href = node.url
                meta.context = aria.context(ref)
            else:
                clicked = meta.element
            if tool == "browser_select_option":
                vals = c.input.get("values") or []
                clicked = f"{clicked} = {', '.join(map(str, vals))}".strip()
            meta.decision = bool(before)
        elif tool == NAVIGATE:
            target = str(c.input.get("url", ""))
            meta.href = target
            if before and not _same_page(before, target):
                node = aria.find_link(target, before)
                if node is not None:  # it opened a URL it read off this page
                    clicked = node.label
                    meta.aria_ref = node.ref
                    meta.context = aria.context(node.ref)
                    meta.decision = True

        # results: new page URL and any aria snapshot (inline, or a linked file)
        m = _PAGE_URL_RE.search(c.result)
        if m:
            url = m.group(1)
        aria = aria_for(url)
        blocks = re.findall(r"```yaml\n(.*?)```", c.result, re.S)
        for block in blocks:
            aria.update(block)
        if tool == "browser_find" and not c.is_error:
            aria.update_find(c.result)
        elif not blocks and "[ref=" in c.result and not c.is_error:
            # some long results also come without a ```yaml fence; links read there still count
            aria.update(c.result)
        if snapshot_dir is not None:
            for rel in _SNAPSHOT_FILE_RE.findall(c.result):
                p = Path(snapshot_dir) / Path(rel).name
                if p.is_file():
                    try:
                        aria.update(p.read_text())
                    except OSError:
                        pass

        if meta.decision:
            if state_steps:
                meta.reproducible = False
                meta.state_note = (
                    f"page had client-side state from step(s) {state_steps} (same-URL clicks); "
                    f"captured {before} as loaded, the closest URL"
                )
        # a click that left the URL unchanged (and was not an in-page anchor) may change client state
        if tool in CHOICE_TOOLS and not c.is_error and _same_page(before, url) and not meta.href.startswith("#"):
            state_steps.append(n)
        if not _same_page(before, url):
            state_steps = []

        steps.append(
            Step(
                n=n,
                tool=c.name,
                args=dict(c.input),
                result_chars=len(c.result),
                url=url,
                clicked_text=clicked,
            )
        )
        metas.append(meta)
    return steps, metas


# ---------------------------------------------------------------------------
# Checkout detection
# ---------------------------------------------------------------------------

_CHECKOUT_LINE_RE = re.compile(r"CHECKOUT:\s*(\S+)", re.I)
_CHECKOUT_URL_RE = re.compile(r"(/checkout\b|[?&](plan|planId)=|plan_[A-Za-z0-9]+)", re.I)


def looks_like_checkout(url: str) -> bool:
    if not url:
        return False
    if _CHECKOUT_URL_RE.search(url):
        return True
    # whop.com/<company>/<product-or-plan> pages are Whop's checkout pages
    m = re.match(r"https?://(www\.)?whop\.com/([^/?#]+)/([^/?#]+)", url)
    return bool(m) and m.group(2) not in {"discover", "login", "signup", "hub", "apps"}


def find_checkout(final_answer: str, steps: list[Step]) -> str:
    """The checkout URL the shopper reported, else the last checkout-looking
    page it reached."""
    m = _CHECKOUT_LINE_RE.search(final_answer or "")
    if m and m.group(1).lower().strip("<>.") not in {"none", "n/a"}:
        return m.group(1).strip("<>.,)")
    for s in reversed(steps):
        if looks_like_checkout(s.url):
            return s.url
    return ""


def reached_urls(steps: list[Step]) -> list[str]:
    return [s.url for s in steps if s.url]


# ---------------------------------------------------------------------------
# Brain snapshots of decision pages
# ---------------------------------------------------------------------------

# (jobs [(url, snapshot_id)], out_dir) -> {snapshot_id: JSON path or the error}
CaptureFn = Callable[[list[tuple[str, str]], Path], dict[str, "str | Exception"]]


def capture_decisions(steps: list[Step], metas: list[StepMeta], out_dir: Path, capture: CaptureFn) -> int:
    """Capture one brain Snapshot per distinct decision page (one batch);
    fill Step.snapshot. Returns the number of snapshots written."""
    snap_dir = out_dir / "snapshots"
    jobs: dict[str, tuple[str, str]] = {}  # normalized page URL -> (url, sid)
    for step, meta in zip(steps, metas):
        if meta.decision and meta.page_url:
            jobs.setdefault(_norm_url(meta.page_url), (meta.page_url, f"step{step.n:02d}"))
    if not jobs:
        return 0
    try:
        got = capture(list(jobs.values()), snap_dir)
    except Exception as e:  # noqa: BLE001 - captures must not sink the run
        logger.warning("snapshot capture failed: %s", e)
        got = {sid: e for _, sid in jobs.values()}
    for step, meta in zip(steps, metas):
        if not (meta.decision and meta.page_url):
            continue
        _, sid = jobs[_norm_url(meta.page_url)]
        res = got.get(sid, RuntimeError("no snapshot returned"))
        if isinstance(res, Exception):
            meta.capture_error = f"{type(res).__name__}: {res}"
        else:
            step.snapshot = str(res)
    made = sum(1 for v in got.values() if not isinstance(v, Exception))
    return made


# ---------------------------------------------------------------------------
# One run
# ---------------------------------------------------------------------------


def calls_from_run(run: Any) -> list[Call]:
    """Tool calls with result text from a ``bench.harness.AgentRun``."""
    results = list(getattr(run, "results", []) or [])
    errors = list(getattr(run, "result_errors", []) or [])
    calls = []
    for i, st in enumerate(run.steps):
        calls.append(Call(
            id=str(i),
            name=st.tool,
            input=dict(st.args or {}),
            result=results[i] if i < len(results) else "",
            is_error=errors[i] if i < len(errors) else False,
        ))
    return calls


Runner = Callable[..., Any]  # bench.harness.run_agent's signature


def default_runner(**kw: Any) -> Any:
    """The shopper's `claude -p`: in a Modal container (bench.modal_shopper) by default; on THIS machine only with
    SHOPPER_BACKEND=local set explicitly."""
    from bench import modal_shopper
    from bench.harness import run_agent

    if modal_shopper.backend() == "local":
        return run_agent(**kw)
    return modal_shopper.shared_runner()(**kw)


def grade(task: Task, result: RunResult) -> RunResult:
    """bench.grader.grade when present; else a plain accept-string check."""
    try:
        from bench import grader  # type: ignore
    except ImportError:
        grader = None
    fn = getattr(grader, "grade", None) if grader else None
    if fn is not None:
        got = fn(task, result)
        return got if isinstance(got, RunResult) else result
    hay = " ".join([result.checkout, result.final_answer]).lower()
    result.success = bool(result.checkout) and any(a.lower() in hay for a in task.accept if a)
    if not result.success and not result.failure:
        result.failure = "gave_up" if not result.checkout else "wrong_plan"
    return result


def run_dir(out_root: str | Path, task: Task, model: str, repeat: int) -> Path:
    slug = task.task_id.replace("/", "__")
    return Path(out_root) / slug / "browser" / model / f"r{repeat}"


def run_browser_task(
    task: Task,
    model: str,
    repeat: int,
    out_root: str | Path,
    mcp_url: str,
    capture: CaptureFn,
    runner: Runner | None = None,
    max_turns: int = MAX_TURNS,
    timeout: float = RUN_TIMEOUT,
) -> RunResult:
    """Run one browser-channel shopper on *task* against the Playwright MCP
    server at *mcp_url*; capture decision pages with *capture*; write
    run.json and browser_steps.json under the run dir; return the RunResult."""
    out = run_dir(out_root, task, model, repeat).resolve()
    out.mkdir(parents=True, exist_ok=True)
    cfg = mcp_config(mcp_url)

    run = (runner or default_runner)(
        system_prompt=SYSTEM_PROMPT,
        task_prompt=user_prompt(task),
        mcp_config=cfg,
        allowed_tools=ALLOWED_TOOLS,
        model=model,
        max_turns=max_turns,
        timeout=timeout,
        transcript_path=out / "stream.jsonl",
    )  # AuthError propagates: every later run would fail the same way

    steps, metas = build_steps(calls_from_run(run))
    usage = run.usage or {}
    result = RunResult(
        task_id=task.task_id,
        channel="browser",
        model=model,
        repeat=repeat,
        success=False,
        final_answer=run.final_text,
        checkout=find_checkout(run.final_text, steps),
        turns=len(steps),
        steps=steps,
        input_tokens=int(usage.get("input_tokens", 0)),
        output_tokens=int(usage.get("output_tokens", 0)),
        cost_usd=float(usage.get("cost_usd", 0.0)),
        seconds=round(float(run.seconds), 2),
        error=run.error,
        shortest_turns=int(task.shortest_turns.get("browser", 0) or 0),
    )
    result = grade(task, result)
    capture_decisions(steps, metas, out, capture)
    save_run(result, task, metas, out)
    return result


def save_run(result: RunResult, task: Task, metas: list[StepMeta], out: Path) -> Path:
    data = result.to_dict()
    data["task"] = asdict(task)  # so bench.to_brain needs only run.json
    data["browser_steps"] = "browser_steps.json"
    (out / "browser_steps.json").write_text(json.dumps([asdict(m) for m in metas], indent=2) + "\n")
    path = out / "run.json"
    path.write_text(json.dumps(data, indent=2) + "\n")
    return path


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def load_tasks(path: str | None, stores: list[str] | None, task_ids: list[str] | None) -> list[Task]:
    from bench import tasks as tasks_mod

    kw = {"stores": stores or None, "task_ids": task_ids or None}
    return tasks_mod.load_tasks(Path(path), **kw) if path else tasks_mod.load_tasks(**kw)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="WhopBench browser channel (Playwright MCP, local Chromium).")
    ap.add_argument("--tasks", help="registered task file (default: bench/tasks/whop_checkout.json)")
    ap.add_argument("--stores", default="", help="comma-separated store slugs to keep")
    ap.add_argument("--task-ids", default="", help="comma-separated task ids to keep")
    ap.add_argument("--model", default="claude-sonnet-5-5")
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--max-turns", type=int, default=MAX_TURNS)
    ap.add_argument("--out", default="test_output/bench")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    split = lambda v: [x.strip() for x in v.split(",") if x.strip()]  # noqa: E731
    tasks = load_tasks(args.tasks, split(args.stores), split(args.task_ids))
    if not tasks:
        raise SystemExit("no tasks selected")

    from bench.browser_modal import remote_browser  # needs modal; tests never import it

    with remote_browser() as (mcp_url, capture):
        for task in tasks:
            for r in range(args.repeats):
                res = run_browser_task(task, args.model, r, args.out, mcp_url, capture,
                                       max_turns=args.max_turns)
                print(
                    f"{task.task_id} r{r}: success={res.success} turns={res.turns} "
                    f"checkout={res.checkout or '-'} tokens={res.input_tokens}/{res.output_tokens} "
                    f"${res.cost_usd:.3f} {res.seconds:.0f}s {res.failure or ''} {res.error or ''}".rstrip(),
                    flush=True,
                )
                print(f"    -> {run_dir(args.out, task, args.model, r)}/run.json", flush=True)


if __name__ == "__main__":
    main()
