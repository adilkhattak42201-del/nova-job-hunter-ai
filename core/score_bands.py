"""Score-band rules shared by auto-apply, the approval inbox and the UI.

The whole product follows one simple contract:

* **80 % or more** (or the configured threshold) -> *auto* band: the job is
  applied to automatically through Gmail when a verified recipient exists.
* **70 - 79 %** -> *review* band: the job waits for the user's
  **Confirm & Apply** / **Cancel** decision.
* **below 70 %** -> *ignore* band: the job is never auto-applied and never
  appears in the pending-approval inbox.

Keeping the rule in one pure module means the engine, the repositories and
every dashboard page agree on the same numbers.
"""

from __future__ import annotations

#: Lowest score that is shown to the user for a decision.
REVIEW_MIN_SCORE = 70.0

#: Default score at or above which a job is applied to automatically.
AUTO_APPLY_MIN_SCORE = 80.0

BAND_AUTO = "auto"
BAND_REVIEW = "review"
BAND_IGNORE = "ignore"

#: Reasons that may legitimately keep an 80%+ job in the Ready for Approval inbox.
READY_REASONS = frozenset({"ready_80_email", "ready_80_manual", "auto_disabled", "send_failed"})
# Backward compat
_AUTO_BAND_REVIEW_REASONS = READY_REASONS


def _coerce(score) -> float | None:
    """Return ``score`` as a float, or ``None`` when it is not numeric."""
    if score is None:
        return None
    try:
        return float(score)
    except (TypeError, ValueError):
        return None


def score_band(score, threshold: float = AUTO_APPLY_MIN_SCORE) -> str:
    """Return ``"auto"``, ``"review"`` or ``"ignore"`` for ``score``."""
    value = _coerce(score)
    if value is None:
        return BAND_IGNORE
    auto_min = _coerce(threshold) or AUTO_APPLY_MIN_SCORE
    if value >= auto_min:
        return BAND_AUTO
    if value >= REVIEW_MIN_SCORE:
        return BAND_REVIEW
    return BAND_IGNORE


def is_auto_score(score, threshold: float = AUTO_APPLY_MIN_SCORE) -> bool:
    """Return ``True`` when ``score`` belongs to the auto-apply band."""
    return score_band(score, threshold) == BAND_AUTO


def is_review_score(score, threshold: float = AUTO_APPLY_MIN_SCORE) -> bool:
    """Return ``True`` when ``score`` belongs to the 70-79 review band."""
    return score_band(score, threshold) == BAND_REVIEW


def is_ignored_score(score, threshold: float = AUTO_APPLY_MIN_SCORE) -> bool:
    """Return ``True`` when ``score`` is below 70 and must be hidden."""
    return score_band(score, threshold) == BAND_IGNORE


def is_review_candidate(
    score,
    reason: str | None = None,
    threshold: float = AUTO_APPLY_MIN_SCORE,
) -> bool:
    """Whether a pending approval belongs in the 70-79% review inbox."""
    band = score_band(score, threshold)
    if band == BAND_REVIEW:
        # 80%+ no-email/manual ready items are not review-band.
        return True
    return False


def is_ready_candidate(
    score,
    reason: str | None = None,
    threshold: float = AUTO_APPLY_MIN_SCORE,
) -> bool:
    """Whether a pending approval belongs in Ready for Approval (80-100%)."""
    band = score_band(score, threshold)
    if band != BAND_AUTO:
        return False
    r = reason or ""
    # ready_80_* are explicit ready items; auto_disabled/send_failed are also approval-gated.
    return r in READY_REASONS or r == ""


def band_label(score, threshold: float = AUTO_APPLY_MIN_SCORE) -> str:
    """Return a short human label for the band (used by the UI)."""
    return {
        BAND_AUTO: "Auto-apply",
        BAND_REVIEW: "Review 70-79%",
        BAND_IGNORE: "Ignored (<70%)",
    }[score_band(score, threshold)]
