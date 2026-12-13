"""Usage and time tracking for the loop.

Two different currencies, kept apart:
- Agent runs, the fix writer and the critic run through ``claude -p`` on Krish's Claude Code login (shopper runs
  inside Modal containers, bench/modal_shopper.py). That is
  usage (counted in runs and calls), not dollars. ``--max-agent-runs`` caps it.
- Modal is dollars: each shopper run holds a browser container (bench/browser_modal.py: 2 vCPU, 4 GiB) and a
  claude -p container (bench/modal_shopper.py: 1 vCPU, 2 GiB), and
  each human scan holds an H100 (human/modal_scan.py). ``--budget-usd`` caps the Modal estimate.

Rates are estimates from Modal's list prices; they are written into trajectory.json so a reader can redo the
arithmetic. Every expensive step asks ``can_afford`` first, then ``charge``s what actually ran.
"""

from __future__ import annotations

import time

MODAL_BROWSER_USD_PER_MIN = 0.0021   # 2 vCPU + 4 GiB CPU container (estimate)
MODAL_SHOPPER_USD_PER_MIN = 0.0011   # 1 vCPU + 2 GiB container running claude -p (bench/modal_shopper.py; estimate)
BROWSER_MIN_PER_RUN = 2.0            # wall minutes one shopper run holds a container (estimate)
H100_USD_PER_MIN = 0.066             # about $3.95 / hour (estimate)
SCAN_GPU_MIN = 12.0                  # one human scan with real TRIBE (estimate)

REGRESSION_RUNS = 10                 # per arm per other task (bench/fixpass/confirm.py)
MODEL2_RUNS = 30                     # per arm, second shopper model


def confirm_runs(n_per_arm: int, n_other_tasks: int) -> int:
    """Shopper runs one pre-registered confirm costs: 3 arms, regression on 2 arms, second model on 2 arms."""
    return 3 * n_per_arm + 2 * REGRESSION_RUNS * n_other_tasks + 2 * MODEL2_RUNS


class Budget:
    def __init__(self, usd_limit: float, sec_limit: float | None = None, agent_run_limit: int | None = None,
                 clock=time.monotonic):
        self.usd_limit, self.sec_limit, self.agent_run_limit = usd_limit, sec_limit, agent_run_limit
        self.clock = clock
        self.started = clock()
        self.prior_sec = 0.0
        self.used = {"agent_runs": 0, "writer_calls": 0, "critic_calls": 0, "scans": 0,
                     "modal_browser_min": 0.0, "modal_gpu_min": 0.0}

    # --- spend -----------------------------------------------------------------------------------------
    @staticmethod
    def usd_for(agent_runs: int = 0, scans: int = 0) -> float:
        return (agent_runs * BROWSER_MIN_PER_RUN * (MODAL_BROWSER_USD_PER_MIN + MODAL_SHOPPER_USD_PER_MIN)
                + scans * SCAN_GPU_MIN * H100_USD_PER_MIN)

    @property
    def usd(self) -> float:
        return (self.used["modal_browser_min"] * (MODAL_BROWSER_USD_PER_MIN + MODAL_SHOPPER_USD_PER_MIN)
                + self.used["modal_gpu_min"] * H100_USD_PER_MIN)

    @property
    def elapsed_sec(self) -> float:
        return self.prior_sec + (self.clock() - self.started)

    def can_afford(self, agent_runs: int = 0, scans: int = 0) -> tuple[bool, str]:
        """Whether a step of this size fits every limit; the reason names the limit it would break."""
        if self.usd + self.usd_for(agent_runs, scans) > self.usd_limit:
            return False, (f"Modal budget: ${self.usd:.2f} spent + ${self.usd_for(agent_runs, scans):.2f} "
                           f"estimated > ${self.usd_limit:.2f}")
        if self.agent_run_limit is not None and self.used["agent_runs"] + agent_runs > self.agent_run_limit:
            return False, (f"agent-run cap: {self.used['agent_runs']} used + {agent_runs} needed "
                           f"> {self.agent_run_limit}")
        if self.sec_limit is not None and self.elapsed_sec >= self.sec_limit:
            return False, f"time budget: {self.elapsed_sec:.0f}s >= {self.sec_limit:.0f}s"
        return True, ""

    def charge(self, agent_runs: int = 0, scans: int = 0, writer_calls: int = 0, critic_calls: int = 0) -> None:
        self.used["agent_runs"] += agent_runs
        self.used["modal_browser_min"] += agent_runs * BROWSER_MIN_PER_RUN
        self.used["scans"] += scans
        self.used["modal_gpu_min"] += scans * SCAN_GPU_MIN
        self.used["writer_calls"] += writer_calls
        self.used["critic_calls"] += critic_calls

    # --- checkpoint ------------------------------------------------------------------------------------
    def to_dict(self) -> dict:
        return {"limits": {"usd": self.usd_limit, "sec": self.sec_limit, "agent_runs": self.agent_run_limit},
                "used": dict(self.used), "modal_usd_estimate": round(self.usd, 4),
                "elapsed_sec": round(self.elapsed_sec, 1),
                "rates": {"modal_browser_usd_per_min": MODAL_BROWSER_USD_PER_MIN,
                          "modal_shopper_usd_per_min": MODAL_SHOPPER_USD_PER_MIN,
                          "browser_min_per_run": BROWSER_MIN_PER_RUN, "h100_usd_per_min": H100_USD_PER_MIN,
                          "scan_gpu_min": SCAN_GPU_MIN},
                "note": "agent runs, writer and critic calls are claude -p usage (not dollars); "
                        "dollars are the Modal estimate"}

    def restore(self, d: dict) -> None:
        """Carry usage over from a checkpoint (resume)."""
        for k, v in (d.get("used") or {}).items():
            if k in self.used:
                self.used[k] = v
        self.prior_sec = float(d.get("elapsed_sec") or 0.0)
