"""Tests for the CLI: flag parsing and the outcome to exit-code mapping."""

from collections.abc import Callable
from pathlib import Path

import pytest

from hem.cli import main
from hem.errors import InputError
from hem.run import RunOutcome, RunSettings, RunStatus


class FakeRun:
    """Stands in for the run entry point and records how it was called."""

    def __init__(
        self, outcome: RunOutcome | None = None, error: Exception | None = None
    ):
        self.outcome = outcome or RunOutcome(
            status=RunStatus.UNREVIEWED, output_dir=Path("out"), exit_code=0
        )
        self.error = error
        self.calls: list[tuple[str, Path, RunSettings]] = []

    async def __call__(
        self,
        job: str,
        workspace: Path,
        settings: RunSettings,
        *,
        on_progress: Callable[[str], None] | None = None,
    ) -> RunOutcome:
        self.calls.append((job, workspace, settings))
        if self.error is not None:
            raise self.error
        return self.outcome


def test_tailor_passes_the_job_workspace_and_name_to_the_run():
    run = FakeRun()

    main(["tailor", "posting text", "--workspace", "/ws", "--name", "v2"], run=run)

    assert run.calls == [("posting text", Path("/ws"), RunSettings(name="v2"))]


def test_workspace_defaults_to_the_current_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    run = FakeRun()

    main(["tailor", "posting text"], run=run)

    assert run.calls == [("posting text", tmp_path, RunSettings())]


def test_exit_code_comes_from_the_run_outcome():
    outcome = RunOutcome(
        status=RunStatus.UNREVIEWED, output_dir=Path("out"), exit_code=1
    )

    assert main(["tailor", "posting text"], run=FakeRun(outcome=outcome)) == 1


def test_input_error_exits_with_its_own_code_and_says_why(capsys):
    run = FakeRun(error=InputError("No Portfolio found"))

    exit_code = main(["tailor", "posting text"], run=run)

    assert exit_code == 2
    assert "No Portfolio found" in capsys.readouterr().err


def test_the_old_resume_flag_is_gone():
    with pytest.raises(SystemExit) as exited:
        main(["tailor", "posting text", "--resume", "base.md"], run=FakeRun())
    assert exited.value.code == 2
