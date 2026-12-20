"""How a run ended: its status, stop reason, best Resume Draft and fit."""

from dataclasses import dataclass
from enum import StrEnum

from hem.review.fit_judge import DEFAULT_POOR_FIT_THRESHOLD, is_poor_fit
from hem.review.grounding_judge import is_grounded
from hem.review.verdict import StopReason, best_draft, stop_reason
from hem.state import AgentState
from hem.types import ReviewedDraft


class RunStatus(StrEnum):
    """How far a run's Resume Draft can be trusted."""

    PASSED = "passed"
    GROUNDED_NOT_PASSED = "grounded_not_passed"
    NO_GROUNDED_DRAFT = "no_grounded_draft"


STATUS_LABELS: dict[RunStatus, str] = {
    RunStatus.PASSED: "Passed",
    RunStatus.GROUNDED_NOT_PASSED: "Not passed",
    RunStatus.NO_GROUNDED_DRAFT: "No grounded draft",
}
"""How the CLI summary and review.md state each run status."""


@dataclass(frozen=True)
class RunSummary:
    """How a run's Revisions ended, read from its final state."""

    status: RunStatus
    stop_reason: StopReason
    best: ReviewedDraft
    revisions_used: int
    poor_fit: bool


def summarise_run(state: AgentState) -> RunSummary:
    """Summarise a run whose Revisions have stopped.

    The status and poor fit describe the best Resume Draft, not the last.

    Raises:
        ValueError: The Revisions have not stopped yet.
    """
    verdict = state.get("verdict")
    reviewed = state.get("reviewed_drafts", [])
    reason = stop_reason(state)
    if verdict is None or not reviewed or reason is None:
        raise ValueError("the run's Revisions have not stopped")
    best = best_draft(reviewed)
    if not is_grounded(best.claims):
        status = RunStatus.NO_GROUNDED_DRAFT
    elif best.verdict.passed:
        status = RunStatus.PASSED
    else:
        status = RunStatus.GROUNDED_NOT_PASSED
    return RunSummary(
        status=status,
        stop_reason=reason,
        best=best,
        revisions_used=verdict.revision - 1,
        poor_fit=is_poor_fit(
            best.verdict,
            state.get("poor_fit_threshold", DEFAULT_POOR_FIT_THRESHOLD),
        ),
    )
