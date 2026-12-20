"""Tests for the CLI: flag parsing and the outcome to exit-code mapping."""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from hem.cli import main
from hem.errors import InputError
from hem.run import RunOutcome, RunSettings, RunStatus, StopReason


def outcome_of(status: RunStatus, exit_code: int = 0) -> RunOutcome:
    return RunOutcome(
        status=status,
        output_dir=Path("out"),
        exit_code=exit_code,
        revisions_used=1,
        stop_reason=StopReason.PASSED,
    )


class FakeRun:
    """Stands in for the run entry point and records how it was called."""

    def __init__(
        self, outcome: RunOutcome | None = None, error: Exception | None = None
    ):
        self.outcome = outcome or outcome_of(RunStatus.PASSED)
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
    outcome = outcome_of(RunStatus.GROUNDED_NOT_PASSED, exit_code=1)

    assert main(["tailor", "posting text"], run=FakeRun(outcome=outcome)) == 1


def test_no_grounded_draft_is_named_in_the_summary(capsys):
    outcome = outcome_of(RunStatus.NO_GROUNDED_DRAFT, exit_code=1)

    exit_code = main(["tailor", "posting text"], run=FakeRun(outcome=outcome))

    assert exit_code == 1
    assert "Verdict: No grounded draft" in capsys.readouterr().out


def test_revisions_flag_sets_the_further_revisions_allowed():
    run = FakeRun()

    main(["tailor", "posting text", "--workspace", "/ws", "--revisions", "5"], run=run)

    assert run.calls == [("posting text", Path("/ws"), RunSettings(revisions=5))]


def test_revisions_default_to_three():
    run = FakeRun()

    main(["tailor", "posting text", "--workspace", "/ws"], run=run)

    assert run.calls[0][2].revisions == 3


@pytest.mark.parametrize("value", ["-1", "two"])
def test_revisions_must_be_a_whole_number_of_zero_or_more(value: str):
    with pytest.raises(SystemExit) as exited:
        main(["tailor", "posting text", "--revisions", value], run=FakeRun())
    assert exited.value.code == 2


def test_summary_states_the_verdict_revisions_used_stop_reason_and_folder(capsys):
    main(["tailor", "posting text"], run=FakeRun())

    out = capsys.readouterr().out
    assert "Verdict: Passed" in out
    assert "Revisions used: 1 of 3 further Revisions" in out
    assert "Stop reason: passed" in out
    assert "Output folder: out" in out


def test_input_error_exits_with_its_own_code_and_says_why(capsys):
    run = FakeRun(error=InputError("No Portfolio found"))

    exit_code = main(["tailor", "posting text"], run=run)

    assert exit_code == 2
    assert "No Portfolio found" in capsys.readouterr().err


def test_the_old_resume_flag_is_gone():
    with pytest.raises(SystemExit) as exited:
        main(["tailor", "posting text", "--resume", "base.md"], run=FakeRun())
    assert exited.value.code == 2


def test_poor_fit_threshold_flag_sets_the_poor_fit_threshold():
    run = FakeRun()

    main(
        ["tailor", "posting text", "--workspace", "/ws", "--poor-fit-threshold", "0.7"],
        run=run,
    )

    assert run.calls == [
        ("posting text", Path("/ws"), RunSettings(poor_fit_threshold=0.7))
    ]


def test_poor_fit_threshold_defaults_to_one_half():
    run = FakeRun()

    main(["tailor", "posting text"], run=run)

    assert run.calls[0][2].poor_fit_threshold == 0.5


@pytest.mark.parametrize("value", ["-0.1", "1.5", "half"])
def test_poor_fit_threshold_must_be_a_share_from_zero_to_one(value: str):
    with pytest.raises(SystemExit) as exited:
        main(["tailor", "posting text", "--poor-fit-threshold", value], run=FakeRun())
    assert exited.value.code == 2


@pytest.mark.parametrize(
    ("poor_fit", "line"), [(True, "Poor fit"), (False, "Good fit")]
)
def test_summary_states_whether_the_job_posting_is_a_poor_fit(
    capsys, poor_fit: bool, line: str
):
    outcome = replace(outcome_of(RunStatus.PASSED), poor_fit=poor_fit)

    main(["tailor", "posting text"], run=FakeRun(outcome=outcome))

    assert f"Fit: {line}" in capsys.readouterr().out
