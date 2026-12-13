"""Turn a loop OUT dir into a replay the website plays: web/public/data/loop/<name>.json (+ index.json).

    python -m loop --url https://demo-studio.whop.site/ --dry-run --ship --out /tmp/loop-dry
    python web/build_loop.py /tmp/loop-dry --name dry-run-demo-studio
    python web/build_loop.py loop_out/df --name designforge-round1 --title "DesignForge, first loop run"

Reads OUT/events.jsonl (the latest run in it: from the last fresh loop.start) written by loop/events.py. The replay
is the event list itself, so the page shows exactly what the loop logged, in the loop's order:

- a dry run (loop.start.payload.dry_run) is labelled "Dry run with simulated data" and marked simulated;
- local paths are reduced to file names, and any "prompt" field is dropped (task prompts never reach the site);
- a fix's page screenshot (fix.proposed.payload.where.screenshot), when the fix pass gives one, is copied next to
  the replay so the page can draw the fix's box on it.

index.json lists every replay, newest first. Nothing here computes a result: the counts, p-values and decisions
are the loop's own.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from loop import events as EV  # noqa: E402

OUT = Path(__file__).resolve().parent / "public" / "data" / "loop"
SCHEMA = "loop_replay/1.0"
PATH_KEYS = {"path", "file", "evidence_dir", "results_file", "runs_path", "report", "screenshot"}
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


def _basename(v):
    return Path(v).name if isinstance(v, str) and ("/" in v or "\\" in v) else v


# A whole string that is an absolute path: POSIX (/a/b), Windows drive (C:\\a) or UNC (\\\\host\\share).
# Page text like "/ month Join Team" has no second path segment of path characters, so it is left alone.
_ABS_PATH = re.compile(r"^(?:/[\w.~@+\- ]+(?:/[\w.~@+\- ]*)+|[A-Za-z]:[\\/].*|\\\\[^\\]+\\.*)$")
# Home and temp directories embedded in longer text, e.g. an error message.
_EMBEDDED = re.compile(r"(?:/(?:Users|home|private|tmp|var|Volumes|root)/|[A-Za-z]:\\Users\\)[^\s'\"),;]*")
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
IMAGE_MAGIC = (b"\x89PNG", b"\xff\xd8\xff", b"RIFF")


def _strip_path(s: str) -> str:
    if "\n" not in s and _ABS_PATH.match(s):
        return re.split(r"[\\/]", s.rstrip("/\\"))[-1]
    return _EMBEDDED.sub(lambda m: re.split(r"[\\/]", m.group(0).rstrip("/\\"))[-1], s)


def sanitize(obj):
    """Drop prompts; reduce local paths to file names."""
    if isinstance(obj, dict):
        return {k: (_basename(v) if k in PATH_KEYS else sanitize(v)) for k, v in obj.items() if k != "prompt"}
    if isinstance(obj, list):
        return [sanitize(v) for v in obj]
    if isinstance(obj, str):
        return _strip_path(obj)
    return obj


def _screenshot(out_dir: Path, value: str) -> Path | None:
    """Only an image file inside the loop's own out dir may be copied into the public replay."""
    root = Path(out_dir).resolve()
    src = Path(value)
    src = (src if src.is_absolute() else root / src).resolve()
    if not src.is_relative_to(root) or not src.is_file() or src.suffix.lower() not in IMAGE_SUFFIXES:
        return None
    with src.open("rb") as f:
        head = f.read(8)
    return src if head.startswith(IMAGE_MAGIC) else None


def _notes(out_dir: Path) -> list[str]:
    """Plain-language notes on how the run was set up (n rule, scope), from its trajectory.json config."""
    try:
        cfg = json.loads((out_dir / "trajectory.json").read_text()).get("config") or {}
    except (OSError, ValueError):
        return []
    notes = []
    if cfg.get("n_rule") == "small-n":
        from bench.fixpass import nrule  # noqa: PLC0415

        r = nrule.RULES["small-n"]
        notes.append(f"Small-n check, chosen for large planted effects and pre-registered before any confirm run: "
                     f"{r['main']} runs per arm, {r['regression']} per other task per arm for regression, "
                     f"{r['model2']} per arm for the second model. Accept bar unchanged (Fisher p < 0.01).")
    if cfg.get("only_tasks"):
        notes.append("Fixed only the pre-registered tasks: " + ", ".join(cfg["only_tasks"]) + ".")
    if cfg.get("allow_unchecked_human"):
        notes.append("HUMAN CHECK WAIVED (decided before any run: the human scans drift past the guard's tolerance).")
    return notes


def build(out_dir: Path, name: str, title: str | None = None, dest: Path = OUT, label: str | None = None) -> Path:
    if not NAME_RE.match(name):
        raise ValueError(f"--name must be lowercase letters, digits and dashes: {name!r}")
    events = EV.last_session(EV.read(Path(out_dir) / EV.FILENAME))
    if not events or events[0].get("type") != "loop.start":
        raise ValueError(f"no loop run in {Path(out_dir) / EV.FILENAME}")
    start = events[0]["payload"]
    simulated = bool(start.get("dry_run") or start.get("simulated"))
    dest.mkdir(parents=True, exist_ok=True)

    assets = dest / name
    for ev in events:
        where = (ev.get("payload") or {}).get("where")
        if ev["type"] == "fix.proposed" and isinstance(where, dict) and isinstance(where.get("screenshot"), str):
            src = _screenshot(out_dir, where["screenshot"])
            if src:
                assets.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, assets / src.name)
                where["asset"] = f"{name}/{src.name}"

    stop = next((e for e in reversed(events) if e["type"] == "loop.stop"), None)
    seeded = start.get("seeded") if isinstance(start.get("seeded"), dict) else None
    label = ("Dry run with simulated data" if simulated else
             label or (seeded or {}).get("label") or "AI-shopper benchmark runs")
    replay = {
        "schema": SCHEMA, "name": name,
        "title": title or (f"Dry run: {start.get('url')}" if simulated else f"Loop run: {start.get('url')}"),
        "label": label, "seeded": seeded, "notes": _notes(Path(out_dir)),
        "simulated": simulated, "url": start.get("url"), "started": events[0].get("ts"),
        "finished": stop.get("ts") if stop else None, "complete": stop is not None,
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "events": sanitize(events),
    }
    path = dest / f"{name}.json"
    path.write_text(json.dumps(replay, ensure_ascii=False, separators=(",", ":")) + "\n")
    write_index(dest)
    return path


def write_index(dest: Path = OUT) -> Path:
    items = []
    for p in sorted(dest.glob("*.json")):
        if p.name == "index.json":
            continue
        try:
            r = json.loads(p.read_text())
        except ValueError:
            continue
        if r.get("schema") != SCHEMA:
            continue
        items.append({k: r.get(k) for k in ("name", "title", "label", "simulated", "url", "started", "complete")}
                     | {"events": len(r.get("events") or [])})
    items.sort(key=lambda r: (r["simulated"], -(datetime.fromisoformat(r["started"]).timestamp()
                                                 if r.get("started") else 0)))
    path = dest / "index.json"
    path.write_text(json.dumps({"replays": items}, indent=1) + "\n")
    return path


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("out", type=Path, help="the loop's --out dir (holds events.jsonl)")
    p.add_argument("--name", required=True, help="replay name: lowercase letters, digits, dashes")
    p.add_argument("--title", help="title shown on the page")
    p.add_argument("--dest", type=Path, default=OUT)
    p.add_argument("--label", help="label chip (default: the seeded copy's label, else 'AI-shopper benchmark runs')")
    a = p.parse_args(argv)
    try:
        path = build(a.out, a.name, a.title, a.dest, a.label)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(f"wrote {path} (open #/loop/{a.name})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
