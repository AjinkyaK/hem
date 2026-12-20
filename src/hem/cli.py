"""Command line interface: a thin wrapper around the run entry point."""

import argparse
import asyncio
import sys
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Protocol

from hem.errors import InputError
from hem.review.verdict import DEFAULT_REVISIONS
from hem.run import (
    INPUT_ERROR_EXIT_CODE,
    RunOutcome,
    RunSettings,
    RunStatus,
    run_tailor,
)

VERDICTS: dict[RunStatus, str] = {
    RunStatus.PASSED: "Passed",
    RunStatus.GROUNDED_NOT_PASSED: "Not passed",
    RunStatus.NO_GROUNDED_DRAFT: "No grounded draft",
}
"""How the summary states each run status."""


class RunTailor(Protocol):
    """The run entry point's shape, as the CLI calls it."""

    def __call__(
        self,
        job: str,
        workspace: Path,
        settings: RunSettings,
        *,
        on_progress: Callable[[str], None] | None = None,
    ) -> Awaitable[RunOutcome]:
        """Run Hem once and return the outcome."""
        ...


def revision_count(text: str) -> int:
    """Parse `--revisions`: a whole number of zero or more."""
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a whole number: {text!r}") from None
    if value < 0:
        raise argparse.ArgumentTypeError(f"must be zero or more, got {value}")
    return value


def build_parser() -> argparse.ArgumentParser:
    """Build the `hem` argument parser."""
    parser = argparse.ArgumentParser(
        prog="hem", description="Tailor a Resume Draft to a Job Posting."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    tailor = commands.add_parser(
        "tailor", help="Tailor a Resume Draft from your Portfolio to a Job Posting."
    )
    tailor.add_argument(
        "job", help="Job Posting URL, path to a text file, or the pasted posting"
    )
    tailor.add_argument(
        "--workspace",
        type=Path,
        default=None,
        help="Workspace directory holding portfolio.md and brief.md (default: current directory)",
    )
    tailor.add_argument(
        "--revisions",
        type=revision_count,
        default=DEFAULT_REVISIONS,
        help=(
            "Further Revisions allowed after Revision 1 when the Reviewer "
            f"gives a Critique (default: {DEFAULT_REVISIONS})"
        ),
    )
    tailor.add_argument(
        "--name", default=None, help="Suffix for the output folder name"
    )
    return parser


def main(argv: Sequence[str] | None = None, run: RunTailor | None = None) -> int:
    """Run `hem` and return its exit code.

    Args:
        argv: Command line arguments; defaults to `sys.argv[1:]`.
        run: The run entry point; defaults to `run_tailor`.

    Returns:
        The process exit code.
    """
    args = build_parser().parse_args(argv)
    run_fn: RunTailor = run if run is not None else run_tailor
    workspace = args.workspace if args.workspace is not None else Path.cwd()

    settings = RunSettings(name=args.name, revisions=args.revisions)

    try:
        outcome = asyncio.run(run_fn(args.job, workspace, settings, on_progress=print))
    except InputError as error:
        print(f"Error: {error}", file=sys.stderr)
        return INPUT_ERROR_EXIT_CODE

    print(summary(outcome, settings))
    return outcome.exit_code


def summary(outcome: RunOutcome, settings: RunSettings) -> str:
    """Describe how a run ended, for the last lines of the CLI output."""
    return (
        f"\nVerdict: {VERDICTS[outcome.status]}\n"
        f"Revisions used: {outcome.revisions_used} of {settings.revisions} "
        "further Revisions\n"
        f"Stop reason: {outcome.stop_reason}\n"
        f"Output folder: {outcome.output_dir}"
    )


if __name__ == "__main__":
    sys.exit(main())
