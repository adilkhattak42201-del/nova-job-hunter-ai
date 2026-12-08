"""Small retry helper for transient network / Gmail API failures.

Only *temporary* errors are retried: HTTP 429/5xx responses from the Gmail API
and common socket-level network errors. Permanent errors (bad request,
authentication failure, ...) are re-raised immediately so we never hammer the
API with pointless retries.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from typing import TypeVar

try:  # googleapiclient is optional at import time (keeps unit tests fast).
    from googleapiclient.errors import HttpError
except Exception:  # pragma: no cover - only hit if the dependency is absent
    HttpError = None  # type: ignore[assignment]

T = TypeVar("T")

# HTTP statuses worth retrying (rate limiting + transient server errors).
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})

_NETWORK_ERRORS: tuple[type[BaseException], ...] = (
    ConnectionError,
    TimeoutError,
    OSError,
)


def _http_status(exc: BaseException) -> int | None:
    """Best-effort extraction of an HTTP status code from an exception."""
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        return status
    resp = getattr(exc, "resp", None)
    if resp is not None:
        code = getattr(resp, "status", None)
        if isinstance(code, int):
            return code
    return None


def is_retryable(exc: BaseException) -> bool:
    """Return ``True`` when ``exc`` represents a transient, retryable error."""
    if HttpError is not None and isinstance(exc, HttpError):
        status = _http_status(exc)
        return status in RETRYABLE_STATUS_CODES
    return isinstance(exc, _NETWORK_ERRORS)


def retry_call(
    func: Callable[[], T],
    *,
    retries: int = 3,
    backoff: float = 1.0,
    sleeper: Callable[[float], None] = time.sleep,
    retryable: Callable[[BaseException], bool] = is_retryable,
    on_retry: Callable[[int, BaseException], None] | None = None,
    retryable_exceptions: Iterable[type[BaseException]] | None = None,
) -> T:
    """Call ``func`` with exponential backoff on transient failures.

    Parameters
    ----------
    retries:
        Maximum number of *attempts* (>= 1). ``retries=3`` means up to 3 tries.
    backoff:
        Base delay in seconds; the delay before attempt *n* is
        ``backoff * 2 ** (n - 2)`` (i.e. 1x, 2x, 4x ...).
    sleeper:
        Injectable sleep function - tests pass a no-op to avoid real delays.
    retryable:
        Predicate deciding whether a caught exception should be retried.
    on_retry:
        Optional callback ``(attempt, exc)`` invoked before each retry.
    """
    attempts = max(1, retries)
    last_error: BaseException | None = None

    for attempt in range(1, attempts + 1):
        try:
            return func()
        except BaseException as exc:  # noqa: BLE001 - re-raised below if not retryable
            last_error = exc
            should_retry = retryable(exc)
            if retryable_exceptions is not None and isinstance(exc, tuple(retryable_exceptions)):
                should_retry = True
            if attempt >= attempts or not should_retry:
                raise
            if on_retry is not None:
                on_retry(attempt, exc)
            sleeper(backoff * (2 ** (attempt - 1)))

    # Unreachable: the loop either returns or raises.
    assert last_error is not None
    raise last_error
