"""Tests for the run entry point: what a run writes and what it returns."""

import shutil
from pathlib import Path

import pytest
from fakes import ScriptedChatModel, scripted, structured_reply

from hem.models import Role
from hem.run import InputError, RunOutcome, RunSettings, RunStatus, run_tailor
from hem.types import JobDetails, TailorOutput

EXAMPLE_WORKSPACE = Path(__file__).parent.parent / "examples" / "workspace"
SAMPLE_FOLDER = Path("resumes") / "lumen-freight" / "staff-platform-engineer"
JOB_POSTING = (EXAMPLE_WORKSPACE / SAMPLE_FOLDER / "job-posting.md").read_text(
    encoding="utf-8"
)
DRAFT = "# Priya Raman\n\n## Summary\nPlatform engineer.\n"


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """Copy the example Workspace into a temporary directory."""
    target = tmp_path / "workspace"
    shutil.copytree(EXAMPLE_WORKSPACE, target)
    return target


def job_details_reply(
    title: str = "Staff Platform Engineer", company: str = "Lumen Freight"
):
    return structured_reply(
        JobDetails,
        title=title,
        company=company,
        requiredSkills=["Kubernetes", "Terraform"],
        preferredSkills=["Go"],
        responsibilities=["Build the internal developer platform"],
        experienceLevel="staff",
        keyThemes=["internal developer platform", "event-driven systems"],
        locationRemotePolicy="Chicago, IL (hybrid)",
        industryDomain="Logistics",
        softSkills=["leadership"],
        educationCertifications=[],
        companyValuesCulture=[],
        highPriorityKeywords=["Kubernetes"],
        atsKeywords=["Kubernetes", "Terraform", "Kafka"],
    )


def fake_models(draft: str = DRAFT, **job: str) -> dict[Role, ScriptedChatModel]:
    return {
        "extract": scripted(job_details_reply(**job)),
        "tailor": scripted(
            structured_reply(TailorOutput, thinking="plan", resume=draft)
        ),
    }


async def test_run_writes_the_resume_draft_into_the_job_folder(workspace: Path):
    outcome = await run_tailor(
        JOB_POSTING, workspace, RunSettings(), models=fake_models()
    )

    folder = workspace / SAMPLE_FOLDER
    assert outcome == RunOutcome(
        status=RunStatus.UNREVIEWED, output_dir=folder, exit_code=0
    )
    assert (folder / "resume.md").read_text(encoding="utf-8").endswith(DRAFT)


async def test_run_copies_the_job_posting_and_writes_a_review_report(
    workspace: Path,
):
    await run_tailor(JOB_POSTING, workspace, RunSettings(), models=fake_models())

    folder = workspace / SAMPLE_FOLDER
    assert (folder / "job-posting.md").read_text(encoding="utf-8") == JOB_POSTING
    assert (folder / "review.md").read_text(encoding="utf-8") == (
        "# Review: Staff Platform Engineer, Lumen Freight\n"
        "\n"
        "| | |\n"
        "|---|---|\n"
        "| **Verdict** | Not reviewed |\n"
        "| **Key themes** | internal developer platform, event-driven systems |\n"
    )


async def test_unreviewed_resume_draft_opens_with_a_banner(workspace: Path):
    await run_tailor(JOB_POSTING, workspace, RunSettings(), models=fake_models())

    resume = (workspace / SAMPLE_FOLDER / "resume.md").read_text(encoding="utf-8")
    assert resume.splitlines()[0].startswith("> **Not reviewed.**")


async def test_rerun_replaces_the_whole_job_folder(workspace: Path):
    folder = workspace / SAMPLE_FOLDER
    await run_tailor(
        JOB_POSTING, workspace, RunSettings(), models=fake_models(draft="# First\n")
    )
    (folder / "notes.md").write_text("stale", encoding="utf-8")

    await run_tailor(
        JOB_POSTING, workspace, RunSettings(), models=fake_models(draft="# Second\n")
    )

    assert sorted(p.name for p in folder.iterdir()) == [
        "job-posting.md",
        "resume.md",
        "review.md",
    ]
    assert (folder / "resume.md").read_text(encoding="utf-8").endswith("# Second\n")


async def test_name_suffix_keeps_two_runs_for_the_same_job_apart(workspace: Path):
    await run_tailor(
        JOB_POSTING, workspace, RunSettings(), models=fake_models(draft="# Plain\n")
    )

    outcome = await run_tailor(
        JOB_POSTING,
        workspace,
        RunSettings(name="Chicago Office"),
        models=fake_models(draft="# Named\n"),
    )

    named = (
        workspace
        / "resumes"
        / "lumen-freight"
        / "staff-platform-engineer-chicago-office"
    )
    assert outcome.output_dir == named
    assert (named / "resume.md").read_text(encoding="utf-8").endswith("# Named\n")
    assert (
        (workspace / SAMPLE_FOLDER / "resume.md")
        .read_text(encoding="utf-8")
        .endswith("# Plain\n")
    )


async def test_folder_names_are_lowercase_hyphenated_slugs(workspace: Path):
    outcome = await run_tailor(
        JOB_POSTING,
        workspace,
        RunSettings(),
        models=fake_models(title="C# / .NET Developer", company="Stripe, Inc."),
    )

    assert (
        outcome.output_dir == workspace / "resumes" / "stripe-inc" / "c-net-developer"
    )


async def test_missing_portfolio_is_an_input_error_before_any_model_call(
    workspace: Path,
):
    (workspace / "portfolio.md").unlink()
    models = fake_models()

    with pytest.raises(InputError, match=r"portfolio\.md"):
        await run_tailor(JOB_POSTING, workspace, RunSettings(), models=models)
    assert [len(model.received) for model in models.values()] == [0, 0]


async def test_job_posting_can_be_read_from_a_file(workspace: Path, tmp_path: Path):
    posting_file = tmp_path / "posting.txt"
    posting_file.write_text(JOB_POSTING, encoding="utf-8")

    await run_tailor(str(posting_file), workspace, RunSettings(), models=fake_models())

    copied = (workspace / SAMPLE_FOLDER / "job-posting.md").read_text(encoding="utf-8")
    assert copied == JOB_POSTING


async def test_tailoring_draws_on_the_portfolio(workspace: Path):
    models = fake_models()

    await run_tailor(JOB_POSTING, workspace, RunSettings(), models=models)

    portfolio = (workspace / "portfolio.md").read_text(encoding="utf-8")
    [tailor_call] = models["tailor"].received
    assert any(portfolio in str(message.content) for message in tailor_call)


async def test_run_reports_one_progress_line_per_finished_node(workspace: Path):
    lines: list[str] = []

    await run_tailor(
        JOB_POSTING,
        workspace,
        RunSettings(),
        models=fake_models(),
        on_progress=lines.append,
    )

    assert lines == [
        "✓ parse_job_posting",
        "✓ extract_job_details",
        "✓ tailor_resume (Revision 1)",
        "✓ write_out",
    ]
