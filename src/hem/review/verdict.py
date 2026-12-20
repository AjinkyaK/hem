"""Merge Critique items into a Verdict, and decide when Revisions stop."""

from collections.abc import Iterable, Sequence
from enum import StrEnum

from hem.review.grounding_judge import is_grounded
from hem.state import AgentState
from hem.types import CritiqueItem, ReviewedDraft, Verdict

DEFAULT_REVISIONS = 3
"""Further Revisions allowed after Revision 1, when the run doesn't set it."""


class StopReason(StrEnum):
    """Why the tailor ⇄ review loop stopped."""

    PASSED = "passed"
    CAP = "cap"
    STALL = "stall"


def merge_verdict(revision: int, critique: Iterable[CritiqueItem]) -> Verdict:
    """Merge every stage's Critique items into one Verdict, numbered C1, C2, ...

    Args:
        revision: The Revision of the Resume Draft under Review.
        critique: Critique items from every Review stage, in stage order.

    Returns:
        The Verdict for that Revision.
    """
    return Verdict(
        revision=revision,
        critique=[
            item.model_copy(update={"id": f"C{number}"})
            for number, item in enumerate(critique, start=1)
        ],
    )


def blocking_items(verdict: Verdict) -> frozenset[tuple[str, str]]:
    """Return the Verdict's blocking items as (check, location) pairs.

    The free-text evidence and fix are left out: the judges word them afresh
    every Review, so only the check and location show the same fault again.
    """
    return frozenset(
        (item.check, item.location)
        for item in verdict.critique
        if item.severity == "blocking"
    )


def stop_reason(state: AgentState) -> StopReason | None:
    """Return why Revisions stop after the latest Review, or None to revise again.

    Revision 1 is followed by at most `revisions` further Revisions. Two Reviews
    in a row with the same blocking items stall the loop before the cap.
    """
    verdict = state.get("verdict")
    if verdict is None:
        return None
    if verdict.passed:
        return StopReason.PASSED
    if verdict.revision - 1 >= state.get("revisions", DEFAULT_REVISIONS):
        return StopReason.CAP
    reviewed = state.get("reviewed_drafts", [])
    if len(reviewed) >= 2 and blocking_items(reviewed[-2].verdict) == blocking_items(
        verdict
    ):
        return StopReason.STALL
    return None


def best_draft(reviewed: Sequence[ReviewedDraft]) -> ReviewedDraft:
    """Return the best Revision's Resume Draft and Review.

    Grounded beats not grounded, then more "must" items met, then more "should"
    items met, then the later Revision.

    Raises:
        ValueError: No Resume Draft has been reviewed.
    """
    if not reviewed:
        raise ValueError("no Resume Draft has been reviewed")
    return max(
        reviewed,
        key=lambda draft: (
            is_grounded(draft.claims),
            draft.verdict.met_count("must"),
            draft.verdict.met_count("should"),
            draft.verdict.revision,
        ),
    )
