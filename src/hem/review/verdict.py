"""Merge Critique items into a Verdict, and decide when Revisions stop."""

from collections.abc import Iterable
from enum import StrEnum

from hem.state import AgentState
from hem.types import CritiqueItem, Verdict

DEFAULT_REVISIONS = 3
"""Further Revisions allowed after Revision 1, when the run doesn't set it."""


class StopReason(StrEnum):
    """Why the tailor ⇄ review loop stopped."""

    PASSED = "passed"
    CAP = "cap"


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


def stop_reason(state: AgentState) -> StopReason | None:
    """Return why Revisions stop after the latest Review, or None to revise again.

    Revision 1 is followed by at most `revisions` further Revisions.
    """
    verdict = state.get("verdict")
    if verdict is None:
        return None
    if verdict.passed:
        return StopReason.PASSED
    if verdict.revision - 1 >= state.get("revisions", DEFAULT_REVISIONS):
        return StopReason.CAP
    return None
