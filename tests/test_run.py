"""Tests for the run entry point: what a run writes and what it returns."""

import shutil
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fakes import ScriptedChatModel, scripted, structured_reply
from langchain_core.messages import HumanMessage, SystemMessage

from hem.errors import InputError
from hem.models import Role
from hem.run import RunOutcome, RunSettings, RunStatus, run_tailor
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


def assert_no_model_calls(models: dict[Role, ScriptedChatModel]) -> None:
    assert {
        role: len(model.received) for role, model in models.items()
    } == dict.fromkeys(models, 0)


async def test_missing_brief_is_an_input_error_pointing_at_the_example_brief(
    workspace: Path,
):
    (workspace / "brief.md").unlink()
    models = fake_models()

    with pytest.raises(InputError, match=r"examples/workspace/brief\.md"):
        await run_tailor(JOB_POSTING, workspace, RunSettings(), models=models)
    assert_no_model_calls(models)


def edit(workspace: Path, filename: str, old: str, new: str) -> None:
    path = workspace / filename
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


async def test_malformed_portfolio_date_is_an_input_error_naming_key_and_date(
    workspace: Path,
):
    edit(workspace, "portfolio.md", "start: 2019-06", "start: June 2019")
    models = fake_models()

    with pytest.raises(InputError) as raised:
        await run_tailor(JOB_POSTING, workspace, RunSettings(), models=models)
    message = str(raised.value)
    assert "portfolio.md" in message
    assert "employers.0.roles.1.start" in message
    assert "June 2019" in message
    assert_no_model_calls(models)


async def test_project_heading_naming_an_unknown_role_is_an_input_error(
    workspace: Path,
):
    edit(
        workspace,
        "portfolio.md",
        "### Rate quote API (Software Engineer)",
        "### Rate quote API (Staff Engineer)",
    )
    models = fake_models()

    with pytest.raises(InputError) as raised:
        await run_tailor(JOB_POSTING, workspace, RunSettings(), models=models)
    message = str(raised.value)
    assert "portfolio.md" in message
    assert "### Rate quote API (Staff Engineer)" in message
    assert_no_model_calls(models)


@pytest.mark.parametrize(
    ("filename", "old", "new", "named"),
    [
        pytest.param(
            "portfolio.md",
            "---\n# Example",
            "# Example",
            "front matter",
            id="no-front-matter",
        ),
        pytest.param(
            "portfolio.md",
            "years_experience: 8",
            "years_experience: [8",
            "YAML",
            id="invalid-yaml",
        ),
        pytest.param(
            "portfolio.md",
            "years_experience: 8",
            "years_of_experience: 8",
            "years_of_experience",
            id="misspelt-key",
        ),
        pytest.param(
            "portfolio.md",
            "        end: 2019-05",
            "        end: someday",
            "employers.1.roles.0.end",
            id="bad-end-date",
        ),
        pytest.param(
            "portfolio.md",
            "        start: 2019-06",
            "        start: 2022-06",
            "2022-06",
            id="role-starts-after-it-ends",
        ),
        pytest.param(
            "portfolio.md",
            "        start: 2022-03\n        end: present",
            "        start: 2018-03\n        end: 2018-09",
            "newest first",
            id="roles-out-of-order",
        ),
        pytest.param(
            "portfolio.md",
            "## Brightleaf Health",
            "## Brightleaf Clinics",
            "## Brightleaf Clinics",
            id="unknown-employer-heading",
        ),
        pytest.param(
            "portfolio.md",
            "### Patient intake form (Software Engineer)",
            "### Patient intake form",
            "### Patient intake form",
            id="project-heading-without-role",
        ),
        pytest.param(
            "brief.md",
            "page_budget:",
            "budget:",
            "page_budget",
            id="brief-missing-page-budget",
        ),
        pytest.param(
            "brief.md",
            "  words: 650",
            "  words: lots",
            "page_budget.words",
            id="brief-bad-word-budget",
        ),
    ],
)
async def test_invalid_workspace_file_is_an_input_error_naming_the_problem(
    workspace: Path, filename: str, old: str, new: str, named: str
):
    edit(workspace, filename, old, new)
    models = fake_models()

    with pytest.raises(InputError) as raised:
        await run_tailor(JOB_POSTING, workspace, RunSettings(), models=models)
    assert filename in str(raised.value)
    assert named in str(raised.value)
    assert_no_model_calls(models)


@pytest.mark.parametrize(
    "reply",
    [
        pytest.param(AsyncMock(return_value=httpx.Response(404)), id="http-404"),
        pytest.param(
            AsyncMock(side_effect=httpx.ConnectError("no route to host")),
            id="connection-failed",
        ),
    ],
)
async def test_unreachable_job_posting_url_is_an_input_error_before_any_model_call(
    workspace: Path, reply: AsyncMock
):
    models = fake_models()

    with (
        patch("httpx.AsyncClient.get", reply),
        pytest.raises(InputError, match=r"https://jobs\.example\.com/1"),
    ):
        await run_tailor(
            "https://jobs.example.com/1", workspace, RunSettings(), models=models
        )
    assert_no_model_calls(models)


async def test_job_posting_can_be_read_from_a_file(workspace: Path, tmp_path: Path):
    posting_file = tmp_path / "posting.txt"
    posting_file.write_text(JOB_POSTING, encoding="utf-8")

    await run_tailor(str(posting_file), workspace, RunSettings(), models=fake_models())

    copied = (workspace / SAMPLE_FOLDER / "job-posting.md").read_text(encoding="utf-8")
    assert copied == JOB_POSTING


async def test_tailor_system_prompt_holds_the_portfolio_and_brief_verbatim(
    workspace: Path,
):
    models = fake_models()

    await run_tailor(JOB_POSTING, workspace, RunSettings(), models=models)

    portfolio = (workspace / "portfolio.md").read_text(encoding="utf-8")
    brief = (workspace / "brief.md").read_text(encoding="utf-8")
    [[system, user]] = models["tailor"].received
    assert isinstance(system, SystemMessage)
    assert f"<portfolio>\n{portfolio}</portfolio>" in system.content
    assert f"<brief>\n{brief}</brief>" in system.content
    assert isinstance(user, HumanMessage)
    assert "Lumen Freight" in user.content
    assert portfolio not in user.content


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
