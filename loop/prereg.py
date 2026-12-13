"""The loop's own structured pre-registration, written and hashed BEFORE any confirm run.

The fix pass writes a human-readable markdown pre-registration. The loop does not trust it as evidence: before
calling ``confirm`` it writes ``OUT/prereg/<task>.json`` (canonical JSON) with the exact plan, records the file's
sha256 in trajectory.json, and checkpoints. ``accept.evaluate`` later re-reads the file, checks the hash, and
computes every count itself from the fix pass's raw run rows, checked against this plan:

- task_id, store_url, created_at (UTC);
- patch_sha256 / control_sha256: hashes of the exact fix and control (canonical JSON of the edit lists);
- n_per_arm (45, or 100 under a 20% baseline), n_regression_per_arm (10) and the other task ids,
  n_model2_per_arm (30);
- live: the task's live screen counts [failures, runs] (for the parity test);
- alphas;
- evidence_dir and evidence_dir_absent: the fix pass's run directory for this task did not exist when the plan
  was written, so every row read from it afterwards was produced after the pre-registration.
"""

from __future__ import annotations

from bench.fixpass import nrule

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "loop_prereg/1.0"


def canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def edits_sha256(edits: list[dict]) -> str:
    """Hash of an edit list on find/replace only (the fix pass adds a 'count' field after writing)."""
    return hashlib.sha256(canonical([{"find": e.get("find"), "replace": e.get("replace")} for e in edits or []])
                          ).hexdigest()


def write(out_dir: Path, *, task_id: str, store_url: str, patch: list[dict], control: list[dict], n_per_arm: int,
          n_regression_per_arm: int, n_model2_per_arm: int, other_task_ids: list[str], live: list[int],
          alphas: dict, evidence_dir: str | None, evidence_dir_absent: bool) -> dict:
    """Write the plan; return {"path", "sha256", "plan"}."""
    plan = {"schema": SCHEMA, "task_id": task_id, "store_url": store_url,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "patch_sha256": edits_sha256(patch), "control_sha256": edits_sha256(control),
            "n_per_arm": n_per_arm, "n_regression_per_arm": n_regression_per_arm,
            "n_model2_per_arm": n_model2_per_arm, "other_task_ids": sorted(other_task_ids),
            **({"n_rule": nrule.name(), "n_rule_label": nrule.LABEL[nrule.name()]}
               if nrule.name() != "standard" else {}),
            "live": list(live), "alphas": alphas, "evidence_dir": evidence_dir,
            "evidence_dir_absent": evidence_dir_absent}
    data = canonical(plan)
    path = Path(out_dir) / "prereg" / f"{task_id.replace('/', '__')}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {"path": str(path), "sha256": hashlib.sha256(data).hexdigest(), "plan": plan}


def load_verified(record: dict | None) -> dict | None:
    """The plan if the file still hashes to the recorded sha256, else None."""
    if not record or not record.get("path") or not record.get("sha256"):
        return None
    try:
        data = Path(record["path"]).read_bytes()
    except OSError:
        return None
    if hashlib.sha256(data).hexdigest() != record["sha256"]:
        return None
    try:
        plan = json.loads(data)
    except ValueError:
        return None
    return plan if isinstance(plan, dict) and plan.get("schema") == SCHEMA else None
