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
from hem.run import RunOutcome, RunSettings, RunStatus, StopReason, run_tailor
from hem.types import JobDetails, TailorOutput

EXAMPLE_WORKSPACE = Path(__file__).parent.parent / "examples" / "workspace"
SAMPLE_FOLDER = Path("resumes") / "lumen-freight" / "staff-platform-engineer"
JOB_POSTING = (EXAMPLE_WORKSPACE / SAMPLE_FOLDER / "job-posting.md").read_text(
    encoding="utf-8"
)
PASSING_DRAFT = (EXAMPLE_WORKSPACE / SAMPLE_FOLDER / "resume.md").read_text(
    encoding="utf-8"
)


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


def fake_models(*drafts: str, **job: str) -> dict[Role, ScriptedChatModel]:
    """Script one Job Details reply and one tailor reply per Revision."""
    return {
        "extract": scripted(job_details_reply(**job)),
        "tailor": scripted(
            *(
                structured_reply(TailorOutput, thinking="plan", resume=draft)
                for draft in drafts or (PASSING_DRAFT,)
            )
        ),
    }


def draft_with(old: str, new: str) -> str:
    """Return the passing draft with one edit, asserting `old` is in it."""
    assert old in PASSING_DRAFT
    return PASSING_DRAFT.replace(old, new, 1)


REWORDED_DRAFT = draft_with("Platform and backend", "Backend and platform")


def read(folder: Path, filename: str) -> str:
    return (folder / filename).read_text(encoding="utf-8")


async def test_a_draft_that_passes_review_on_revision_1_is_written_as_is(
    workspace: Path,
):
    # The example resume writes "~3M", "~50K", "MTTR" and "Mon YYYY" dates where
    # the Portfolio says "3 million", "50,000", "mean time to recovery" and
    # YYYY-MM, so this also proves the Fixed Facts check normalises them.
    outcome = await run_tailor(
        JOB_POSTING, workspace, RunSettings(), models=fake_models()
    )

    folder = workspace / SAMPLE_FOLDER
    assert outcome == RunOutcome(
        status=RunStatus.PASSED,
        output_dir=folder,
        exit_code=0,
        revisions_used=0,
        stop_reason=StopReason.PASSED,
    )
    assert read(folder, "resume.md") == PASSING_DRAFT


async def test_run_copies_the_job_posting_and_writes_a_review_report(
    workspace: Path,
):
    await run_tailor(JOB_POSTING, workspace, RunSettings(), models=fake_models())

    folder = workspace / SAMPLE_FOLDER
    assert read(folder, "job-posting.md") == JOB_POSTING
    assert read(folder, "review.md") == (
        "# Review: Staff Platform Engineer, Lumen Freight\n"
        "\n"
        "| | |\n"
        "|---|---|\n"
        "| **Verdict** | Passed |\n"
        "| **Revisions used** | 0 of 3 further Revisions (stopped: passed) |\n"
        "| **Key themes** | internal developer platform, event-driven systems |\n"
        "\n"
        "## Remaining Critique\n"
        "\n"
        "None.\n"
    )


async def test_rerun_replaces_the_whole_job_folder(workspace: Path):
    folder = workspace / SAMPLE_FOLDER
    await run_tailor(
        JOB_POSTING, workspace, RunSettings(), models=fake_models(REWORDED_DRAFT)
    )
    (folder / "notes.md").write_text("stale", encoding="utf-8")

    await run_tailor(JOB_POSTING, workspace, RunSettings(), models=fake_models())

    assert sorted(p.name for p in folder.iterdir()) == [
        "job-posting.md",
        "resume.md",
        "review.md",
    ]
    assert read(folder, "resume.md") == PASSING_DRAFT


async def test_name_suffix_keeps_two_runs_for_the_same_job_apart(workspace: Path):
    await run_tailor(JOB_POSTING, workspace, RunSettings(), models=fake_models())

    outcome = await run_tailor(
        JOB_POSTING,
        workspace,
        RunSettings(name="Chicago Office"),
        models=fake_models(REWORDED_DRAFT),
    )

    named = (
        workspace
        / "resumes"
        / "lumen-freight"
        / "staff-platform-engineer-chicago-office"
    )
    assert outcome.output_dir == named
    assert read(named, "resume.md") == REWORDED_DRAFT
    assert read(workspace / SAMPLE_FOLDER, "resume.md") == PASSING_DRAFT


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
        "✓ review_resume (Revision 1: passed)",
        "✓ write_out",
    ]


async def remaining_critique(workspace: Path, draft: str) -> list[str]:
    """Review one draft with no further Revisions and return its Critique lines."""
    outcome = await run_tailor(
        JOB_POSTING,
        workspace,
        RunSettings(revisions=0),
        models=fake_models(draft),
    )
    review = read(outcome.output_dir, "review.md")
    return [line for line in review.splitlines() if line.startswith("- **C")]


def assert_one_blocking_item(critique: list[str], *mentions: str) -> None:
    [item] = critique
    assert "blocking" in item
    for mention in mentions:
        assert mention in item


@pytest.mark.parametrize(
    ("draft", "mentions"),
    [
        pytest.param(
            PASSING_DRAFT[: PASSING_DRAFT.index("## Education")],
            ["education"],
            id="missing-section",
        ),
        pytest.param(
            draft_with("## Summary", "## Profile"),
            ["summary"],
            id="renamed-section",
        ),
        pytest.param(
            PASSING_DRAFT[: PASSING_DRAFT.index("## Skills")]
            + PASSING_DRAFT[PASSING_DRAFT.index("## Education") :]
            + "\n"
            + PASSING_DRAFT[
                PASSING_DRAFT.index("## Skills") : PASSING_DRAFT.index("## Education")
            ],
            ["order"],
            id="out-of-order",
        ),
    ],
)
async def test_missing_or_out_of_order_sections_are_a_blocking_critique_item(
    workspace: Path, draft: str, mentions: list[str]
):
    critique = await remaining_critique(workspace, draft)

    assert_one_blocking_item(critique, "Structure", *mentions)


MENTORING = "- Mentored two engineers through their first on-call rotations\n"


@pytest.mark.parametrize(
    ("draft", "mentions"),
    [
        pytest.param(
            draft_with(MENTORING, MENTORING * 26),
            ["lines", "54", "50"],
            id="over-the-line-budget",
        ),
        pytest.param(
            draft_with(
                "45 to 8 minutes.\n",
                "45 to 8 minutes."
                + " Shipped platform tooling for every team." * 70
                + "\n",
            ),
            ["words", "650"],
            id="over-the-word-budget",
        ),
    ],
)
async def test_a_draft_over_the_page_budget_is_a_blocking_critique_item(
    workspace: Path, draft: str, mentions: list[str]
):
    critique = await remaining_critique(workspace, draft)

    assert_one_blocking_item(critique, "Page budget", *mentions)


@pytest.mark.parametrize(
    ("old", "new", "mentions"),
    [
        pytest.param("# Priya Raman", "# Priya Ramen", ["Priya Ramen"], id="name"),
        pytest.param(
            "priya.raman@example.com", "priya@example.com", ["priya@"], id="email"
        ),
        pytest.param("+1 555 0142", "+1 555 0199", ["0199"], id="phone"),
        pytest.param(
            "### Brightleaf Health | Remote",
            "### Brightleaf Medical | Remote",
            ["Brightleaf Medical"],
            id="employer",
        ),
        pytest.param(
            "### Brightleaf Health | Remote",
            "### Brightleaf Health | Boston, MA",
            ["Boston, MA"],
            id="employer-location",
        ),
        pytest.param(
            "**Software Engineer** | *Jan 2017",
            "**Senior Software Engineer** | *Jan 2017",
            ["Senior Software Engineer"],
            id="role-title",
        ),
        pytest.param(
            "*Jun 2019 – Mar 2022*",
            "*Jun 2018 – Mar 2022*",
            ["Jun 2018"],
            id="role-start-date",
        ),
        pytest.param(
            "*Mar 2022 – Present*", "*Mar 2022 – Dec 2024*", ["Dec 2024"], id="role-end"
        ),
        pytest.param(
            "B.S. Computer Science", "M.S. Computer Science", ["M.S."], id="degree"
        ),
        pytest.param("*Dec 2016*", "*May 2016*", ["May 2016"], id="education-date"),
        pytest.param(
            "8 years of experience",
            "9 years of experience",
            ["9 years"],
            id="years-of-experience",
        ),
        pytest.param("~3M events/day", "~5M events/day", ["5M"], id="number"),
        pytest.param(
            "Kafka, gRPC", "Kafka, Airflow, gRPC", ["Airflow"], id="unknown-technology"
        ),
        pytest.param(
            "Python reminder worker",
            "Python reminder worker on AWS Lambda",
            ["Lambda"],
            id="unknown-technology-mid-sentence",
        ),
    ],
)
async def test_a_fixed_fact_mismatch_is_a_blocking_critique_item(
    workspace: Path, old: str, new: str, mentions: list[str]
):
    critique = await remaining_critique(workspace, draft_with(old, new))

    assert_one_blocking_item(critique, "Fixed Facts", *mentions)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        pytest.param("~3M events/day", "3 million events a day", id="spelt-number"),
        pytest.param("~50K quotes/day", "50,000 quotes a day", id="comma-number"),
        pytest.param(
            "Mentored two engineers", "Mentored 2 engineers", id="number-word"
        ),
        pytest.param(
            "*Mar 2022 – Present*", "*March 2022 – Present*", id="full-month-name"
        ),
    ],
)
async def test_numbers_and_dates_written_another_way_still_match_the_portfolio(
    workspace: Path, old: str, new: str
):
    outcome = await run_tailor(
        JOB_POSTING,
        workspace,
        RunSettings(revisions=0),
        models=fake_models(draft_with(old, new)),
    )

    assert outcome.status == RunStatus.PASSED


AIRFLOW_DRAFT = draft_with("Kafka, gRPC", "Kafka, Airflow, gRPC")


async def test_a_critique_is_revised_until_the_draft_passes(workspace: Path):
    models = fake_models(AIRFLOW_DRAFT, PASSING_DRAFT)

    outcome = await run_tailor(JOB_POSTING, workspace, RunSettings(), models=models)

    assert outcome == RunOutcome(
        status=RunStatus.PASSED,
        output_dir=workspace / SAMPLE_FOLDER,
        exit_code=0,
        revisions_used=1,
        stop_reason=StopReason.PASSED,
    )
    assert read(outcome.output_dir, "resume.md") == PASSING_DRAFT


async def test_the_tailor_revises_with_the_previous_draft_and_its_critique(
    workspace: Path,
):
    models = fake_models(AIRFLOW_DRAFT, PASSING_DRAFT)

    await run_tailor(JOB_POSTING, workspace, RunSettings(), models=models)

    [first_call, second_call] = models["tailor"].received
    first_user, second_user = first_call[-1], second_call[-1]
    assert isinstance(second_user, HumanMessage)
    assert isinstance(second_user.content, str)
    assert "Airflow" not in str(first_user.content)
    assert AIRFLOW_DRAFT in second_user.content
    assert "Airflow appears nowhere in the Portfolio" in second_user.content
    assert second_call[0] == first_call[0]


async def test_reaching_the_revision_cap_writes_the_draft_with_a_not_passed_banner(
    workspace: Path,
):
    outcome = await run_tailor(
        JOB_POSTING,
        workspace,
        RunSettings(),
        models=fake_models(*[AIRFLOW_DRAFT] * 4),
    )

    assert outcome == RunOutcome(
        status=RunStatus.GROUNDED_NOT_PASSED,
        output_dir=workspace / SAMPLE_FOLDER,
        exit_code=0,
        revisions_used=3,
        stop_reason=StopReason.CAP,
    )
    resume = read(outcome.output_dir, "resume.md")
    assert resume.splitlines()[0].startswith("> **Not passed.**")
    assert resume.endswith(AIRFLOW_DRAFT)
    review = read(outcome.output_dir, "review.md")
    assert "| **Verdict** | Not passed |" in review
    assert "| **Revisions used** | 3 of 3 further Revisions (stopped: cap) |" in review
    assert (
        '- **C1 (blocking, Skills \N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK} "'
        in review
    )
    assert "Fix: Remove Airflow" in review


async def test_revisions_setting_caps_the_further_revisions(workspace: Path):
    lines: list[str] = []

    outcome = await run_tailor(
        JOB_POSTING,
        workspace,
        RunSettings(revisions=1),
        models=fake_models(AIRFLOW_DRAFT, AIRFLOW_DRAFT),
        on_progress=lines.append,
    )

    assert (outcome.revisions_used, outcome.stop_reason) == (1, StopReason.CAP)
    assert lines == [
        "✓ parse_job_posting",
        "✓ extract_job_details",
        "✓ tailor_resume (Revision 1)",
        "✓ review_resume (Revision 1: Critique, 1 blocking)",
        "✓ tailor_resume (Revision 2)",
        "✓ review_resume (Revision 2: Critique, 1 blocking)",
        "✓ write_out",
    ]


async def test_a_large_revision_cap_is_not_cut_short_by_the_step_limit(
    workspace: Path,
):
    outcome = await run_tailor(
        JOB_POSTING,
        workspace,
        RunSettings(revisions=12),
        models=fake_models(*[AIRFLOW_DRAFT] * 13),
    )

    assert (outcome.revisions_used, outcome.stop_reason) == (12, StopReason.CAP)
