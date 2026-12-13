"""One long-lived run per Modal App in this process, safe to call from many threads.

A Modal App can only be running once at a time, so ``with app.run():`` per call fails as soon as two threads
call at once ("App is already running"). ``ensure_running(app)`` starts the app's run the first time and keeps
it open until the process exits; every later ``.remote()`` call reuses it. Idle containers still scale down
by their own ``scaledown_window``, so an open run costs nothing while nothing calls it.

Starting a run creates an ephemeral app, which Modal rate-limits per workspace ("App create rate limit
exceeded"); that one error is retried with backoff. A failed start is not remembered, so the next call retries.

Same pattern as ``bench.browser_modal._ensure_app_running``.
"""

from __future__ import annotations

import atexit
import threading
import time
from contextlib import ExitStack

_lock = threading.Lock()
_runs: dict[int, ExitStack] = {}
RETRY_WAITS = (10, 20, 40)  # seconds between attempts after a rate-limited app create


def _rate_limited(e: Exception) -> bool:
    return type(e).__name__ == "ResourceExhaustedError" or "rate limit" in str(e).lower()


def ensure_running(app) -> None:
    with _lock:  # held while starting, so concurrent callers wait for the one start instead of racing it
        if id(app) in _runs:
            return
        for wait in (*RETRY_WAITS, None):
            stack = ExitStack()
            try:
                stack.enter_context(app.run())
            except Exception as e:
                stack.close()
                if wait is None or not _rate_limited(e):
                    raise
                time.sleep(wait)
                continue
            atexit.register(stack.close)
            _runs[id(app)] = stack
            return
