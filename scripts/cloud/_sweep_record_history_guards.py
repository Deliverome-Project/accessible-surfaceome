"""Failure guards, server-error back-off, and hash helpers for ``sweep_record_history.py``."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

import httpx

from accessible_surfaceome.cloud.d1_client import D1Error
from accessible_surfaceome.cloud.record_history.archive import Served
from accessible_surfaceome.cloud.record_history.hashing import (
    content_hash_evidence,
    content_hash_md,
    content_hash_record,
)

logger = logging.getLogger(__name__)

# Server-error back-off: on a 5xx from the Worker or a (retries-exhausted)
# D1Error, every worker pauses before starting its NEXT gene, for a growing
# interval that resets to zero after any success. This is deliberately a
# second, independent guardrail alongside RateLimiter pacing (which paces
# steady-state traffic) and ABORT_AFTER_N_CONSECUTIVE_FAILURES (which stops
# the sweep entirely) — a handful of 5xxs under load should make the sweep
# back off and give the overloaded service room to recover, not just plow
# through at the same steady pace until the abort guard trips.
_BACKOFF_BASE_S = 5.0
_BACKOFF_CAP_S = 60.0


class _ConsecutiveFailureGuard:
    """Trips once, after ``threshold`` consecutive failures of ANY kind.

    Deliberately not scoped to ``ArchiveError`` — a down public D1
    (``D1Error``) or an unreachable/5xx-ing Worker (``httpx.HTTPError``) is
    exactly the kind of systemic failure this guard exists to catch, same
    as a bad ``ARCHIVE_BYPASS_TOKEN``. Checked at the top of every submitted
    task rather than only observed after the fact from the orchestrating
    thread — so once it trips, every task still queued behind it skips its
    HTTP call deterministically, even with a single worker, instead of
    racing the main thread's bookkeeping loop to decide who gets there
    first.
    """

    def __init__(self, threshold: int) -> None:
        self._threshold = threshold
        self._streak = 0
        self._lock = threading.Lock()
        self._tripped = False
        self._trip_message: str | None = None

    @property
    def tripped(self) -> bool:
        with self._lock:
            return self._tripped

    def record_failure(self, exc: Exception) -> None:
        with self._lock:
            self._streak += 1
            if self._streak >= self._threshold and not self._tripped:
                self._tripped = True
                self._trip_message = (
                    f"{self._threshold} genes in a row failed — aborting the rest "
                    f"of the sweep instead of repeating the same failure across "
                    f"the cohort. Last error ({type(exc).__name__}): {exc}"
                )

    def record_success(self) -> None:
        with self._lock:
            self._streak = 0

    def pop_trip_message(self) -> str | None:
        with self._lock:
            msg, self._trip_message = self._trip_message, None
            return msg


def _is_server_error(exc: Exception) -> bool:
    """True for an httpx 5xx or a D1Error — the two "the service is
    struggling" signals worth backing off for, as opposed to a request-level
    failure (bad token, 4xx, malformed body) that retrying slower won't fix.

    ``D1Error`` already means public D1's own bounded retry budget (see
    ``d1_client.py``) was exhausted, so seeing one here means D1 was
    unhealthy for multiple consecutive attempts already — exactly the signal
    this back-off exists to react to.
    """
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code >= 500
    return isinstance(exc, D1Error)


class _ServerErrorBackoff:
    """Shared, growing pause after a 5xx / D1-transient failure.

    ``before_gene()`` is called by every worker right before it starts
    fetching its next gene; it blocks until any currently pending pause has
    elapsed, so a burst of server errors stalls the WHOLE pool rather than
    one worker backing off while the others keep hammering an overloaded
    Worker/D1. The pause interval grows 5s -> 10s -> 20s -> ... capped at
    60s on each consecutive ``record_server_error()`` call, and resets to
    zero on the next ``record_success()``.

    ``clock``/``sleep`` are injectable (same contract as
    ``rate_limit.RateLimiter``) so tests can drive this without a real
    wall-clock wait.
    """

    def __init__(
        self,
        *,
        base_s: float = _BACKOFF_BASE_S,
        cap_s: float = _BACKOFF_CAP_S,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._base_s = base_s
        self._cap_s = cap_s
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._streak = 0
        self._resume_at = clock()

    def before_gene(self) -> None:
        with self._lock:
            resume_at = self._resume_at
        wait = resume_at - self._clock()
        if wait > 0:
            self._sleep(wait)

    def record_server_error(self) -> None:
        with self._lock:
            self._streak += 1
            interval = min(self._base_s * (2 ** (self._streak - 1)), self._cap_s)
            self._resume_at = self._clock() + interval
        logger.warning(
            "server error — pausing the sweep for %.0fs before the next gene "
            "(consecutive server-error streak: %d)",
            interval,
            self._streak,
        )
        print(f"server error — pausing {interval:.0f}s before the next gene")

    def record_success(self) -> None:
        with self._lock:
            self._streak = 0


def _served_hashes(served: Served) -> tuple[str, str | None, str | None]:
    """The three content hashes ``archive_gene`` would compute for ``served``."""
    json_hash = content_hash_record(served.record)
    evidence_hash = (
        content_hash_evidence(served.evidence) if served.evidence is not None else None
    )
    md_hash = (
        content_hash_md(served.md_bytes.decode("utf-8"))
        if served.md_bytes is not None
        else None
    )
    return json_hash, evidence_hash, md_hash
