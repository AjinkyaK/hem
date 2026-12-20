"""Run entry point: the one function between the CLI and the graph."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import RunnableConfig

from hem.errors import InputError
from hem.graph import build_graph
from hem.models import Role
from hem.review.fit import DEFAULT_POOR_FIT_THRESHOLD, is_poor_fit
from hem.review.grounding import is_grounded
from hem.review.verdict import DEFAULT_REVISIONS, StopReason, best_draft, stop_reason
from hem.state import AgentState, RunInput
from hem.types import Verdict
from hem.workspace import load_workspace

INPUT_ERROR_EXIT_CODE = 2


class RunStatus(StrEnum):
    """How far a run's Resume Draft can be trusted."""

    PASSED = "passed"
    GROUNDED_NOT_PASSED = "grounded_not_passed"
    NO_GROUNDED_DRAFT = "no_grounded_draft"


EXIT_CODES: dict[RunStatus, int] = {
    RunStatus.PASSED: 0,
    RunStatus.GROUNDED_NOT_PASSED: 0,
    RunStatus.NO_GROUNDED_DRAFT: 1,
}
"""The CLI exit code for each run status."""


@dataclass(frozen=True)
class RunSettings:
    """Settings for one run, taken from the CLI flags."""

    name: str | None = None
    revisions: int = DEFAULT_REVISIONS
    poor_fit_threshold: float = DEFAULT_POOR_FIT_THRESHOLD


@dataclass(frozen=True)
class RunOutcome:
    """What a run produced and the exit code the CLI should return."""

    status: RunStatus
    output_dir: Path
    exit_code: int
    revisions_used: int
    stop_reason: StopReason
    poor_fit: bool = False


def read_job_input(job: str) -> str:
    """Return the file's text when `job` names a file, else `job` itself.

    Raises:
        InputError: The Job Posting, pasted or read from the file, is blank.
    """
    path = Path(job)
    try:
        is_file = path.is_file()
    except (OSError, ValueError):
        # Pasted posting text can be too long or hold characters a path can't.
        is_file = False
    text = path.read_text(encoding="utf-8") if is_file else job
    if not text.strip():
        source = f"the file {path}" if is_file else "the pasted text"
        raise InputError(f"No Job Posting: {source} is blank.")
    return text


def recursion_limit(revisions: int) -> int:
    """Return LangGraph's step limit for a run: a backstop, never the real cap.

    The round counter in state ends the loop. A run takes the fixed steps
    before and after the loop plus one tailor and one review step per Revision.
    """
    return 2 * (revisions + 1) + 10


def progress_line(node: str, update: AgentState | None) -> str:
    """Describe one finished node, naming the Revision for each loop round."""
    if not update:
        return f"✓ {node}"
    verdict = update.get("verdict")
    if verdict is not None:
        blocking = sum(item.severity == "blocking" for item in verdict.critique)
        result = "passed" if verdict.passed else f"Critique, {blocking} blocking"
        return f"✓ {node} (Revision {verdict.revision}: {result})"
    revision = update.get("revision")
    if revision is not None:
        return f"✓ {node} (Revision {revision})"
    return f"✓ {node}"


def run_status(verdict: Verdict, grounded: bool) -> RunStatus:
    """Return how far the best Resume Draft can be trusted."""
    if not grounded:
        return RunStatus.NO_GROUNDED_DRAFT
    return RunStatus.PASSED if verdict.passed else RunStatus.GROUNDED_NOT_PASSED


def run_outcome(state: AgentState) -> RunOutcome:
    """Read the run outcome from the graph's final state."""
    verdict = state.get("verdict")
    reviewed = state.get("reviewed_drafts", [])
    reason = stop_reason(state)
    if verdict is None or not reviewed or reason is None:
        raise ValueError("run ended before its Resume Draft got a Verdict")
    best = best_draft(reviewed)
    status = run_status(best.verdict, is_grounded(best.claims))
    return RunOutcome(
        status=status,
        output_dir=Path(state.get("output_dir", "")),
        exit_code=EXIT_CODES[status],
        revisions_used=verdict.revision - 1,
        stop_reason=reason,
        poor_fit=is_poor_fit(
            best.verdict,
            state.get("poor_fit_threshold", DEFAULT_POOR_FIT_THRESHOLD),
        ),
    )


async def run_tailor(
    job: str,
    workspace: Path,
    settings: RunSettings,
    *,
    models: Mapping[Role, BaseChatModel] | None = None,
    on_progress: Callable[[str], None] | None = None,
) -> RunOutcome:
    """Tailor a Resume Draft for a Job Posting and write it into the Workspace.

    Args:
        job: A Job Posting URL, a path to a text file, or the pasted posting.
        workspace: The Applicant's Workspace directory.
        settings: The run settings.
        models: Chat models by role; a role left out gets its default model.
        on_progress: Called with one line per finished node.

    Returns:
        The run outcome.

    Raises:
        InputError: An input problem found before any model call.
    """
    loaded = load_workspace(workspace)
    initial_state: RunInput = {
        "job_posting": read_job_input(job),
        "workspace": str(workspace),
        "portfolio": loaded.portfolio,
        "portfolio_facts": loaded.portfolio_facts,
        "brief": loaded.brief,
        "brief_settings": loaded.brief_settings,
        "run_name": settings.name,
        "revisions": settings.revisions,
        "poor_fit_threshold": settings.poor_fit_threshold,
    }
    config: RunnableConfig = {"recursion_limit": recursion_limit(settings.revisions)}

    # With no checkpointer, the final state is rebuilt from each node's update.
    # None of the keys the outcome reads has a reducer, so a plain merge is exact.
    final_state: AgentState = {**initial_state}
    async for chunk in build_graph(models).astream(
        initial_state, config, stream_mode="updates"
    ):
        for node, update in chunk.items():
            if update:
                final_state.update(update)
            if on_progress is not None:
                on_progress(progress_line(node, update))

    return run_outcome(final_state)
