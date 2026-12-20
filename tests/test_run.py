"""Tests for the run entry point: what a run writes and what it returns."""

import shutil
from collections.abc import Sequence
from itertools import repeat
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fakes import ScriptedChatModel, scripted, structured_reply
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from hem.errors import InputError
from hem.models import Role
from hem.run import RunOutcome, RunSettings, RunStatus, StopReason, run_tailor
from hem.types import (
    Checklist,
    FitJudgment,
    GroundingOutput,
    JobDetails,
    TailorOutput,
)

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


def claim(
    text: str,
    anchor: str,
    label: str = "direct",
    reason: str = "",
    rating: str | None = None,
) -> dict[str, str | None]:
    """Script one Claim as the grounding judge labels it."""
    return {
        "section": "Experience",
        "text": text,
        "label": label,
        "anchor": anchor,
        "reason": reason,
        "rating": rating,
    }


def grounding_reply(*claims: dict[str, str | None]) -> AIMessage:
    """Script one grounding judge reply with the given Claims."""
    return structured_reply(GroundingOutput, claims=list(claims))


GROUNDED = grounding_reply(
    claim(
        "Mentored two engineers through their first on-call rotations",
        "Mentored two engineers through their first on-call rotations.",
    )
)


CHECKLIST = [
    {"requirement": "8+ years of experience", "priority": "must", "kind": "fixed_fact"},
    {"requirement": "Kubernetes", "priority": "must", "kind": "fixed_fact"},
    {
        "requirement": "Infrastructure as code (Terraform or similar)",
        "priority": "must",
        "kind": "capability",
    },
    {
        "requirement": "Service mesh (Istio or Linkerd)",
        "priority": "must",
        "kind": "fixed_fact",
    },
    {
        "requirement": "Mentoring and technical direction",
        "priority": "should",
        "kind": "capability",
    },
    {"requirement": "Go", "priority": "should", "kind": "fixed_fact"},
]
"""The example posting's checklist: items R1 to R6, with R4 a Gap."""

FIT = {"R4": "not_met"}
"""The fit judge's default: every item met directly but the service mesh Gap."""


def fit_reply(checklist: list[dict[str, str]], fit: dict[str, str]):
    return structured_reply(
        FitJudgment,
        results=[
            {
                "id": f"R{number}",
                "result": fit.get(f"R{number}", "met_directly"),
                "reason": "judged",
            }
            for number in range(1, len(checklist) + 1)
        ],
    )


def fake_models(
    *drafts: str,
    grounding: Sequence[AIMessage] = (),
    checklist: list[dict[str, str]] | None = None,
    fit: dict[str, str] | Sequence[dict[str, str]] | None = None,
    **job: str,
) -> dict[Role, ScriptedChatModel]:
    """Script one Job Details reply, and one tailor and judge reply per Revision.

    The grounding judge finds every draft grounded unless `grounding` says
    otherwise. The checklist model replies once with `checklist`. The fit judge
    gives the same `fit` results (item id to result) at every Review, or, when
    `fit` is a sequence, the next results in it at each Review.
    """
    drafts = drafts or (PASSING_DRAFT,)
    items = checklist if checklist is not None else CHECKLIST
    fit_judge = (
        scripted(*(fit_reply(items, results) for results in fit))
        if isinstance(fit, Sequence)
        else ScriptedChatModel(
            messages=repeat(fit_reply(items, fit if fit is not None else FIT))
        )
    )
    return {
        "extract": scripted(job_details_reply(**job)),
        "checklist": scripted(structured_reply(Checklist, items=items)),
        "tailor": scripted(
            *(
                structured_reply(TailorOutput, thinking="plan", resume=draft)
                for draft in drafts
            )
        ),
        "grounding_judge": scripted(*(grounding or [GROUNDED] * len(drafts))),
        "fit_judge": fit_judge,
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
        "| **Best draft** | Revision 1 |\n"
        '| **Fit** | Good fit (Gaps: 1 of 4 "must" items) |\n'
        "| **Key themes** | internal developer platform, event-driven systems |\n"
        "\n"
        "## Gaps\n"
        "\n"
        "- **must: Service mesh (Istio or Linkerd).** No Anchor in the Portfolio.\n"
        "\n"
        "## Checklist\n"
        "\n"
        "| Item | Priority | Result |\n"
        "|---|---|---|\n"
        "| 8+ years of experience | must (Fixed Fact) | Met |\n"
        "| Kubernetes | must (Fixed Fact) | Met |\n"
        "| Infrastructure as code (Terraform or similar) | must | Met directly |\n"
        "| Service mesh (Istio or Linkerd) | must (Fixed Fact) | Gap |\n"
        "| Mentoring and technical direction | should | Met directly |\n"
        "| Go | should (Fixed Fact) | Met |\n"
        "\n"
        "## Reworded Claims\n"
        "\n"
        "None.\n"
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


async def test_a_company_or_title_with_no_letters_gets_a_fallback_folder_name(
    workspace: Path,
):
    outcome = await run_tailor(
        JOB_POSTING,
        workspace,
        RunSettings(),
        models=fake_models(title="???", company="---"),
    )

    folder = workspace / "resumes" / "unknown-company" / "unknown-title"
    assert outcome.output_dir == folder
    assert (folder / "resume.md").is_file()
    assert (workspace / "portfolio.md").is_file()


async def test_missing_portfolio_is_an_input_error_before_any_model_call(
    workspace: Path,
):
    (workspace / "portfolio.md").unlink()
    models = fake_models()

    with pytest.raises(InputError, match=r"portfolio\.md"):
        await run_tailor(JOB_POSTING, workspace, RunSettings(), models=models)
    assert_no_model_calls(models)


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


@pytest.mark.parametrize("job", ["   ", "empty-file"])
async def test_a_blank_job_posting_is_an_input_error_before_any_model_call(
    workspace: Path, tmp_path: Path, job: str
):
    if job == "empty-file":
        empty = tmp_path / "posting.txt"
        empty.write_text("", encoding="utf-8")
        job = str(empty)
    models = fake_models()

    with pytest.raises(InputError, match="Job Posting"):
        await run_tailor(job, workspace, RunSettings(), models=models)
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
        "✓ build_checklist",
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


def unknown_technology_draft(technology: str) -> str:
    """Return the passing draft with one technology the Portfolio never names."""
    return draft_with("Kafka, gRPC", f"Kafka, {technology}, gRPC")


SPARK_DRAFT = unknown_technology_draft("Spark")
FLINK_DRAFT = unknown_technology_draft("Flink")
DRUID_DRAFT = unknown_technology_draft("Druid")
UNMET_TERRAFORM = {"R3": "not_met", "R4": "not_met"}
"""Fit results where the draft misses the infrastructure-as-code "must" item too."""


async def test_reaching_the_revision_cap_writes_the_best_draft_not_the_last(
    workspace: Path,
):
    outcome = await run_tailor(
        JOB_POSTING,
        workspace,
        RunSettings(),
        models=fake_models(
            AIRFLOW_DRAFT,
            SPARK_DRAFT,
            FLINK_DRAFT,
            DRUID_DRAFT,
            fit=[UNMET_TERRAFORM, FIT, UNMET_TERRAFORM, UNMET_TERRAFORM],
        ),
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
    assert resume.endswith(SPARK_DRAFT)
    review = read(outcome.output_dir, "review.md")
    assert "| **Verdict** | Not passed |" in review
    assert "| **Revisions used** | 3 of 3 further Revisions (stopped: cap) |" in review
    assert "| **Best draft** | Revision 2 |" in review
    assert critique_lines(review) == [
        '- **C1 (blocking, Skills \N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK} "'
        '**Backend:** Kafka, Spark, gRPC, FastAPI, PostgreSQL, Redis").** '
        "Fixed Facts: named technology: Spark appears nowhere in the Portfolio. "
        "Fix: Remove Spark, or name the Portfolio technology it stands for.",
    ]
    terraform_row = (
        "| Infrastructure as code (Terraform or similar) | must | Met directly |"
    )
    assert terraform_row in review


def invented(reason: str) -> AIMessage:
    """Script one Invented Claim, with the judge's reason worded as given."""
    return grounding_reply(
        claim("Cut cloud spend by 40%", "", label="invented", reason=reason)
    )


async def test_two_reviews_with_the_same_blocking_items_stop_the_run_as_a_stall(
    workspace: Path,
):
    # The judge words the same fault differently each Review: a stall compares
    # the failed check and its location, not the wording.
    models = fake_models(
        PASSING_DRAFT,
        PASSING_DRAFT,
        grounding=[
            invented("No Anchor mentions cloud spend."),
            invented("The Portfolio never states a 40% saving."),
        ],
    )

    outcome = await run_tailor(JOB_POSTING, workspace, RunSettings(), models=models)

    assert outcome == RunOutcome(
        status=RunStatus.NO_GROUNDED_DRAFT,
        output_dir=workspace / SAMPLE_FOLDER,
        exit_code=1,
        revisions_used=1,
        stop_reason=StopReason.STALL,
    )
    assert len(models["tailor"].received) == 2
    review = read(outcome.output_dir, "review.md")
    assert "| **Revisions used** | 1 of 3 further Revisions (stopped: stall) |" in (
        review
    )
    assert "| **Best draft** | None (no Revision was grounded) |" in review


async def test_a_new_blocking_item_is_progress_and_does_not_stall(workspace: Path):
    outcome = await run_tailor(
        JOB_POSTING,
        workspace,
        RunSettings(),
        models=fake_models(AIRFLOW_DRAFT, SPARK_DRAFT, PASSING_DRAFT),
    )

    assert (outcome.revisions_used, outcome.stop_reason) == (2, StopReason.PASSED)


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
        "✓ build_checklist",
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
        models=fake_models(
            *(unknown_technology_draft(f"Tool{number}") for number in range(13))
        ),
    )

    assert (outcome.revisions_used, outcome.stop_reason) == (12, StopReason.CAP)


async def test_gaps_are_reported_but_do_not_block_a_pass(workspace: Path):
    outcome = await run_tailor(
        JOB_POSTING, workspace, RunSettings(), models=fake_models()
    )

    assert outcome.status == RunStatus.PASSED
    review = read(outcome.output_dir, "review.md")
    assert (
        "## Gaps\n\n- **must: Service mesh (Istio or Linkerd).** "
        "No Anchor in the Portfolio.\n"
    ) in review
    assert "| Service mesh (Istio or Linkerd) | must (Fixed Fact) | Gap |" in review


async def review_with_fit(
    workspace: Path, fit: dict[str, str], checklist: list[dict[str, str]] | None = None
) -> tuple[RunOutcome, str]:
    """Review the passing draft once, with the fit judge's results scripted."""
    outcome = await run_tailor(
        JOB_POSTING,
        workspace,
        RunSettings(revisions=0),
        models=fake_models(checklist=checklist, fit=fit),
    )
    return outcome, read(outcome.output_dir, "review.md")


def critique_lines(review: str) -> list[str]:
    return [line for line in review.splitlines() if line.startswith("- **C")]


async def test_an_unmet_must_item_that_is_not_a_gap_blocks_a_pass(workspace: Path):
    outcome, review = await review_with_fit(
        workspace, {"R3": "not_met", "R4": "not_met"}
    )

    assert outcome.status == RunStatus.GROUNDED_NOT_PASSED
    assert (
        "| Infrastructure as code (Terraform or similar) | must | Not met |" in review
    )
    [item] = critique_lines(review)
    assert "blocking" in item
    assert "Infrastructure as code" in item


async def test_an_unmet_should_item_is_minor_and_does_not_block_a_pass(
    workspace: Path,
):
    outcome, review = await review_with_fit(
        workspace, {"R4": "not_met", "R5": "not_met"}
    )

    assert outcome.status == RunStatus.PASSED
    assert "| Mentoring and technical direction | should | Not met |" in review
    [item] = critique_lines(review)
    assert "minor" in item
    assert "Mentoring and technical direction" in item


async def test_a_fixed_fact_item_cannot_be_met_by_rewording(workspace: Path):
    outcome, review = await review_with_fit(
        workspace, {"R2": "met_by_rewording", "R4": "not_met"}
    )

    assert outcome.status == RunStatus.GROUNDED_NOT_PASSED
    assert "| Kubernetes | must (Fixed Fact) | Not met |" in review
    [item] = critique_lines(review)
    assert "blocking" in item
    assert "can't be met by rewording" in item


async def test_a_capability_item_can_be_met_by_rewording(workspace: Path):
    outcome, review = await review_with_fit(
        workspace, {"R3": "met_by_rewording", "R4": "not_met"}
    )

    assert outcome.status == RunStatus.PASSED
    assert (
        "| Infrastructure as code (Terraform or similar) | must | Met by rewording |"
        in review
    )


@pytest.mark.parametrize(
    ("item", "row"),
    [
        pytest.param(
            {"requirement": "10+ years of experience", "kind": "fixed_fact"},
            "| 10+ years of experience | should (Fixed Fact) | Gap |",
            id="more-years-than-the-portfolio",
        ),
        pytest.param(
            {"requirement": "Kafka", "kind": "fixed_fact", "gap": True},
            "| Kafka | should (Fixed Fact) | Not met |",
            id="portfolio-technology-the-model-called-a-gap",
        ),
        pytest.param(
            {"requirement": "Active security clearance", "kind": "fixed_fact"},
            "| Active security clearance | should (Fixed Fact) | Not met |",
            id="left-to-the-checklist-model-no-gap",
        ),
        pytest.param(
            {
                "requirement": "Active security clearance",
                "kind": "fixed_fact",
                "gap": True,
            },
            "| Active security clearance | should (Fixed Fact) | Gap |",
            id="left-to-the-checklist-model-gap",
        ),
        pytest.param(
            {
                "requirement": "Workflow orchestration",
                "kind": "capability",
                "gap": True,
            },
            "| Workflow orchestration | should | Not met |",
            id="capability-never-pre-marked",
        ),
    ],
)
async def test_fixed_fact_items_are_pre_marked_as_gaps_against_the_portfolio(
    workspace: Path, item: dict[str, object], row: str
):
    outcome = await run_tailor(
        JOB_POSTING,
        workspace,
        RunSettings(revisions=0),
        models={
            **fake_models(fit={"R1": "not_met"}),
            "checklist": scripted(
                structured_reply(Checklist, items=[{"priority": "should", **item}])
            ),
        },
    )

    assert row in read(outcome.output_dir, "review.md")


async def test_a_pre_marked_gap_the_draft_meets_is_no_longer_a_gap(workspace: Path):
    _, review = await review_with_fit(workspace, {})

    assert "| Service mesh (Istio or Linkerd) | must (Fixed Fact) | Met |" in review
    assert "## Gaps\n\nNone.\n" in review


POOR_FIT_CHECKLIST = [
    *CHECKLIST,
    {"requirement": "Rust", "priority": "must", "kind": "fixed_fact"},
    {"requirement": "Scala", "priority": "must", "kind": "fixed_fact"},
    {"requirement": "Erlang", "priority": "must", "kind": "fixed_fact"},
]
"""Seven "must" items, four of them Gaps (R4, R7, R8, R9)."""

POOR_FIT = {"R4": "not_met", "R7": "not_met", "R8": "not_met", "R9": "not_met"}


async def test_a_poor_fit_is_still_tailored_with_a_poor_fit_banner(workspace: Path):
    outcome = await run_tailor(
        JOB_POSTING,
        workspace,
        RunSettings(),
        models=fake_models(checklist=POOR_FIT_CHECKLIST, fit=POOR_FIT),
    )

    assert outcome == RunOutcome(
        status=RunStatus.PASSED,
        output_dir=workspace / SAMPLE_FOLDER,
        exit_code=0,
        revisions_used=0,
        stop_reason=StopReason.PASSED,
        poor_fit=True,
    )
    resume = read(outcome.output_dir, "resume.md")
    banner = resume.splitlines()[0]
    assert banner.startswith("> **Poor fit.**")
    assert "4 of 7" in banner
    assert resume.endswith(PASSING_DRAFT)
    review = read(outcome.output_dir, "review.md")
    assert '| **Fit** | Poor fit (Gaps: 4 of 7 "must" items) |' in review


async def test_poor_fit_threshold_setting_decides_what_is_a_poor_fit(
    workspace: Path,
):
    outcome = await run_tailor(
        JOB_POSTING,
        workspace,
        RunSettings(poor_fit_threshold=0.6),
        models=fake_models(checklist=POOR_FIT_CHECKLIST, fit=POOR_FIT),
    )

    assert outcome.poor_fit is False
    assert read(outcome.output_dir, "resume.md") == PASSING_DRAFT
    review = read(outcome.output_dir, "review.md")
    assert '| **Fit** | Good fit (Gaps: 4 of 7 "must" items) |' in review


async def test_the_fit_judge_sees_the_checklist_draft_and_portfolio_but_never_the_brief(
    workspace: Path,
):
    marker = "Lean hard into platform leadership for this search."
    brief = workspace / "brief.md"
    brief.write_text(f"{brief.read_text(encoding='utf-8')}\n{marker}\n", "utf-8")
    models = fake_models()

    await run_tailor(JOB_POSTING, workspace, RunSettings(), models=models)

    portfolio = (workspace / "portfolio.md").read_text(encoding="utf-8")
    [messages] = models["fit_judge"].received
    seen = "\n".join(str(message.content) for message in messages)
    assert marker not in seen
    assert portfolio in seen
    assert PASSING_DRAFT in seen
    assert "Service mesh (Istio or Linkerd)" in seen
    [tailor_messages] = models["tailor"].received
    assert marker in str(tailor_messages[0].content)


async def test_the_tailor_receives_the_checklist_with_its_gaps(workspace: Path):
    models = fake_models()

    await run_tailor(JOB_POSTING, workspace, RunSettings(), models=models)

    [[_, user]] = models["tailor"].received
    lines = str(user.content).splitlines()
    [mesh] = [line for line in lines if "Service mesh (Istio or Linkerd)" in line]
    assert "Gap" in mesh
    [kubernetes] = [line for line in lines if line.endswith(" Kubernetes")]
    assert "Gap" not in kubernetes


FABRICATED_ANCHOR = grounding_reply(
    claim(
        "Led a team of 4 engineers building a Kubernetes internal developer platform",
        "Led a team of 6 engineers building a Kubernetes platform.",
    )
)
UNSURE = grounding_reply(
    claim(
        "Scaled the pipeline to ~3M events/day across 14 consumer services",
        "Pipeline handles around 3 million events a day",
        label="invented",
        reason="Unsure the Applicant did the scaling.",
    )
)


@pytest.mark.parametrize(
    ("reply", "mentions"),
    [
        pytest.param(
            FABRICATED_ANCHOR,
            ["Led a team of 6 engineers", "word for word"],
            id="fabricated-anchor",
        ),
        pytest.param(
            UNSURE, ["Scaled the pipeline", "Unsure"], id="judge-labelled-invented"
        ),
    ],
)
async def test_an_invented_claim_blocks_a_pass(
    workspace: Path, reply: AIMessage, mentions: list[str]
):
    outcome = await run_tailor(
        JOB_POSTING,
        workspace,
        RunSettings(revisions=0),
        models=fake_models(grounding=[reply]),
    )

    assert outcome.status == RunStatus.NO_GROUNDED_DRAFT
    review = read(outcome.output_dir, "review.md")
    critique = [line for line in review.splitlines() if line.startswith("- **C")]
    assert_one_blocking_item(critique, "Invented Claim", *mentions)


async def test_a_draft_with_no_grounded_revision_writes_no_resume_and_exits_non_zero(
    workspace: Path,
):
    outcome = await run_tailor(
        JOB_POSTING,
        workspace,
        RunSettings(revisions=1),
        models=fake_models(
            PASSING_DRAFT, PASSING_DRAFT, grounding=[FABRICATED_ANCHOR] * 2
        ),
    )

    assert outcome == RunOutcome(
        status=RunStatus.NO_GROUNDED_DRAFT,
        output_dir=workspace / SAMPLE_FOLDER,
        exit_code=1,
        revisions_used=1,
        stop_reason=StopReason.CAP,
    )
    assert sorted(p.name for p in outcome.output_dir.iterdir()) == [
        "job-posting.md",
        "review.md",
    ]
    review = read(outcome.output_dir, "review.md")
    assert "| **Verdict** | No grounded draft |" in review


async def test_an_invented_claim_is_revised_until_the_draft_is_grounded(
    workspace: Path,
):
    models = fake_models(
        PASSING_DRAFT, PASSING_DRAFT, grounding=[FABRICATED_ANCHOR, GROUNDED]
    )

    outcome = await run_tailor(JOB_POSTING, workspace, RunSettings(), models=models)

    assert (outcome.status, outcome.revisions_used) == (RunStatus.PASSED, 1)
    second_user = models["tailor"].received[1][-1]
    assert "Invented Claim" in str(second_user.content)


async def test_an_anchor_matches_the_portfolio_whatever_its_whitespace(
    workspace: Path,
):
    reply = grounding_reply(
        claim(
            "Moved 40 services off hand-managed EC2 hosts",
            "Moved 40 services\n  off hand-managed   EC2 hosts",
        )
    )

    outcome = await run_tailor(
        JOB_POSTING,
        workspace,
        RunSettings(revisions=0),
        models=fake_models(grounding=[reply]),
    )

    assert outcome.status == RunStatus.PASSED


STRETCH = claim(
    "Architected a Kafka event pipeline for shipment tracking",
    "Replaced a nightly batch job with a Kafka-based event pipeline",
    label="reworded",
    reason="Replacing a batch job is not quite architecting the pipeline.",
    rating="stretch",
)
SOUND = claim(
    "Kubernetes internal developer platform",
    "Kubernetes-based deployment platform",
    label="reworded",
    reason="A deployment platform for every service is an internal developer platform.",
    rating="sound",
)


async def test_a_stretch_does_not_block_a_pass_and_is_listed_in_the_review(
    workspace: Path,
):
    outcome = await run_tailor(
        JOB_POSTING,
        workspace,
        RunSettings(),
        models=fake_models(grounding=[grounding_reply(STRETCH, SOUND)]),
    )

    assert (outcome.status, outcome.exit_code) == (RunStatus.PASSED, 0)
    assert read(outcome.output_dir, "resume.md") == PASSING_DRAFT
    review = read(outcome.output_dir, "review.md")
    assert (
        "## Reworded Claims\n"
        "\n"
        "| Claim | Anchor | Reason | Rating |\n"
        "|---|---|---|---|\n"
        "| Architected a Kafka event pipeline for shipment tracking "
        "| Replaced a nightly batch job with a Kafka-based event pipeline "
        "| Replacing a batch job is not quite architecting the pipeline. "
        "| Stretch |\n"
        "| Kubernetes internal developer platform "
        "| Kubernetes-based deployment platform "
        "| A deployment platform for every service is an internal developer "
        "platform. | Sound |\n"
    ) in review
    critique = [line for line in review.splitlines() if line.startswith("- **C")]
    [item] = critique
    assert "minor" in item
    assert "Stretch" in item


async def test_the_grounding_judge_sees_only_the_portfolio_and_the_draft(
    workspace: Path,
):
    models = fake_models()

    await run_tailor(JOB_POSTING, workspace, RunSettings(), models=models)

    portfolio = (workspace / "portfolio.md").read_text(encoding="utf-8")
    brief = (workspace / "brief.md").read_text(encoding="utf-8")
    [[system, user]] = models["grounding_judge"].received
    assert isinstance(system, SystemMessage)
    assert portfolio in system.content
    assert isinstance(user, HumanMessage)
    assert user.content == PASSING_DRAFT
    for message in (system, user):
        assert brief not in message.content
        assert "Lumen Freight" not in message.content
        assert "internal developer platform, event-driven systems" not in str(
            message.content
        )


async def test_an_earlier_grounded_revision_is_written_when_the_last_is_not(
    workspace: Path,
):
    outcome = await run_tailor(
        JOB_POSTING,
        workspace,
        RunSettings(revisions=1),
        models=fake_models(
            AIRFLOW_DRAFT,
            PASSING_DRAFT,
            grounding=[grounding_reply(SOUND), FABRICATED_ANCHOR],
            fit=[FIT, {}],
        ),
    )

    assert outcome == RunOutcome(
        status=RunStatus.GROUNDED_NOT_PASSED,
        output_dir=workspace / SAMPLE_FOLDER,
        exit_code=0,
        revisions_used=1,
        stop_reason=StopReason.CAP,
    )
    resume = read(outcome.output_dir, "resume.md")
    assert resume.splitlines()[0].startswith("> **Not passed.**")
    assert resume.endswith(AIRFLOW_DRAFT)
    review = read(outcome.output_dir, "review.md")
    assert "| **Verdict** | Not passed |" in review
    assert "| **Best draft** | Revision 1 |" in review
    assert '| **Fit** | Good fit (Gaps: 1 of 4 "must" items) |' in review
    assert "- **must: Service mesh (Istio or Linkerd).** No Anchor" in review
    assert "| Service mesh (Istio or Linkerd) | must (Fixed Fact) | Gap |" in review
    assert "| Kubernetes internal developer platform |" in review
    [item] = critique_lines(review)
    assert "Airflow appears nowhere in the Portfolio" in item
