"""Run entry point: the one function between the CLI and the graph."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import RunnableConfig

from hem.graph import build_graph
from hem.models import Role
from hem.state import AgentState, RunInput

INPUT_ERROR_EXIT_CODE = 2
# A backstop only: the graph has no loop yet, so it ends well inside this.
_RECURSION_LIMIT = 10


class InputError(Exception):
    """A problem with the run's inputs, found before any model call."""


class RunStatus(StrEnum):
    """How far a run's Resume Draft can be trusted."""

    UNREVIEWED = "unreviewed"


@dataclass(frozen=True)
class RunSettings:
    """Settings for one run, taken from the CLI flags."""

    name: str | None = None


@dataclass(frozen=True)
class RunOutcome:
    """What a run produced and the exit code the CLI should return."""

    status: RunStatus
    output_dir: Path
    exit_code: int


def read_job_input(job: str) -> str:
    """Return the file's text when `job` names a file, else `job` itself."""
    path = Path(job)
    try:
        is_file = path.is_file()
    except (OSError, ValueError):
        # Pasted posting text can be too long or hold characters a path can't.
        is_file = False
    return path.read_text(encoding="utf-8") if is_file else job


def read_portfolio(workspace: Path) -> str:
    """Read the Portfolio from the Workspace, failing before any model call."""
    portfolio_path = workspace / "portfolio.md"
    if not portfolio_path.is_file():
        raise InputError(f"No Portfolio found: {portfolio_path} does not exist.")
    return portfolio_path.read_text(encoding="utf-8")


def progress_line(node: str, update: AgentState | None) -> str:
    """Describe one finished node, naming the Revision for a tailoring round."""
    revision = update.get("revision") if update else None
    if revision is not None:
        return f"✓ {node} (Revision {revision})"
    return f"✓ {node}"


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
    initial_state: RunInput = {
        "job_posting": read_job_input(job),
        "workspace": str(workspace),
        "portfolio": read_portfolio(workspace),
        "run_name": settings.name,
    }
    config: RunnableConfig = {"recursion_limit": _RECURSION_LIMIT}

    output_dir = ""
    async for chunk in build_graph(models).astream(
        initial_state, config, stream_mode="updates"
    ):
        for node, update in chunk.items():
            if update:
                output_dir = update.get("output_dir", output_dir)
            if on_progress is not None:
                on_progress(progress_line(node, update))

    return RunOutcome(
        status=RunStatus.UNREVIEWED, output_dir=Path(output_dir), exit_code=0
    )
