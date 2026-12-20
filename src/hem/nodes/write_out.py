"""Node that writes a run's output folder into the Workspace."""

import re
import shutil
from pathlib import Path

from langchain_core.runnables import RunnableConfig

from hem.review.fit_judge import gap_count
from hem.review.summary import STATUS_LABELS, RunStatus, RunSummary, summarise_run
from hem.review.verdict import DEFAULT_REVISIONS
from hem.state import AgentState
from hem.text import normalise_whitespace
from hem.types import ChecklistResult, Claim, JobDetails, Verdict

NOT_PASSED_BANNER = (
    "> **Not passed.** This Resume Draft still has blocking Critique items "
    "(see review.md). Fix them and check every line against your Portfolio "
    "before you send it."
)

UNKNOWN_COMPANY = "unknown-company"
UNKNOWN_TITLE = "unknown-title"
NO_ITEMS = "None.\n"


def slugify(text: str) -> str:
    """Lowercase text and join its alphanumeric runs with hyphens."""
    return "-".join(re.findall(r"[a-z0-9]+", text.lower()))


def output_folder(workspace: Path, job_details: JobDetails, name: str | None) -> Path:
    """Return `resumes/<company>/<title>[-<name>]/` inside the Workspace."""
    # An empty slug would point the folder at a parent, which a rerun then deletes.
    company = slugify(job_details.company) or UNKNOWN_COMPANY
    title = slugify(job_details.title) or UNKNOWN_TITLE
    if name:
        suffix = slugify(name)
        if suffix:
            title = f"{title}-{suffix}"
    return workspace / "resumes" / company / title


def gap_share(verdict: Verdict) -> str:
    """State how many "must" items are Gaps, out of all the "must" items."""
    gaps, musts = gap_count(verdict)
    return f'{gaps} of {musts} "must" items'


def status_banners(summary: RunSummary) -> list[str]:
    """Return the status lines that open resume.md, if any."""
    banners = [] if summary.status == RunStatus.PASSED else [NOT_PASSED_BANNER]
    if summary.poor_fit:
        banners.append(
            f"> **Poor fit.** Gaps cover {gap_share(summary.best.verdict)} in this "
            "Job Posting (see review.md). Weigh that before you apply."
        )
    return banners


def render_resume(summary: RunSummary) -> str:
    """Render resume.md: any status banners, then the best Resume Draft."""
    banners = "".join(f"{banner}\n\n" for banner in status_banners(summary))
    return f"{banners}{summary.best.resume_draft}"


def best_draft_label(summary: RunSummary) -> str:
    """Name the Revision written as resume.md, or say none was grounded."""
    if summary.status == RunStatus.NO_GROUNDED_DRAFT:
        return "None (no Revision was grounded)"
    return f"Revision {summary.best.verdict.revision}"


def render_review(job_details: JobDetails, summary: RunSummary, revisions: int) -> str:
    """Render review.md: a header table, then one section per report part.

    Every part but the Revisions used describes the best Resume Draft.
    """
    verdict, claims = summary.best.verdict, summary.best.claims
    fit = "Poor fit" if summary.poor_fit else "Good fit"
    rows = [
        ("Verdict", STATUS_LABELS[summary.status]),
        (
            "Revisions used",
            f"{summary.revisions_used} of {revisions} further Revisions "
            f"(stopped: {summary.stop_reason})",
        ),
        ("Best draft", best_draft_label(summary)),
        ("Fit", f"{fit} (Gaps: {gap_share(verdict)})"),
        ("Key themes", ", ".join(job_details.key_themes)),
    ]
    table = "".join(f"| **{label}** | {value} |\n" for label, value in rows)
    sections = [
        render_gaps(verdict),
        render_checklist_results(verdict),
        render_reworded_claims(claims),
        render_remaining_critique(verdict),
    ]
    return (
        f"# Review: {job_details.title}, {job_details.company}\n"
        "\n"
        "| | |\n"
        "|---|---|\n"
        f"{table}" + "".join(f"\n{section}" for section in sections)
    )


def render_gaps(verdict: Verdict) -> str:
    """Render the requirements no Anchor in the Portfolio could support."""
    items = "".join(
        f"- **{result.item.priority}: {result.item.requirement}.** "
        "No Anchor in the Portfolio.\n"
        for result in verdict.checklist
        if result.gap
    )
    return f"## Gaps\n\n{items or NO_ITEMS}"


def _result_label(result: ChecklistResult) -> str:
    if result.gap:
        return "Gap"
    if result.result == "not_met":
        return "Not met"
    if result.item.kind == "fixed_fact":
        return "Met"
    return "Met directly" if result.result == "met_directly" else "Met by rewording"


def render_checklist_results(verdict: Verdict) -> str:
    """Render each Checklist item with its priority and how the draft meets it."""
    rows = "".join(
        f"| {result.item.requirement} | {result.item.priority}"
        f"{' (Fixed Fact)' if result.item.kind == 'fixed_fact' else ''} "
        f"| {_result_label(result)} |\n"
        for result in verdict.checklist
    )
    return (
        "## Checklist\n\n| Item | Priority | Result |\n|---|---|---|\n" + rows
        if rows
        else f"## Checklist\n\n{NO_ITEMS}"
    )


def render_reworded_claims(claims: list[Claim]) -> str:
    """Render every Reworded Claim with its Anchor, reason and rating."""
    rows = "".join(
        f"| {_cell(claim.text)} | {_cell(claim.anchor)} | {_cell(claim.reason)} "
        f"| {'Sound' if claim.rating == 'sound' else 'Stretch'} |\n"
        for claim in claims
        if claim.label == "reworded"
    )
    if not rows:
        return f"## Reworded Claims\n\n{NO_ITEMS}"
    return (
        "## Reworded Claims\n\n"
        "| Claim | Anchor | Reason | Rating |\n"
        f"|---|---|---|---|\n{rows}"
    )


def _cell(text: str) -> str:
    return normalise_whitespace(text).replace("|", "\\|")


def render_remaining_critique(verdict: Verdict) -> str:
    """Render the Critique items the best Resume Draft still has."""
    items = "".join(
        f"- **{item.id} ({item.severity}, {item.location}).** "
        f"{item.check}: {item.evidence} Fix: {item.fix}\n"
        for item in verdict.critique
    )
    return f"## Remaining Critique\n\n{items or NO_ITEMS}"


async def write_out(
    state: AgentState,
    _config: RunnableConfig | None = None,
) -> AgentState:
    """Write resume.md, job-posting.md and review.md into the job's folder.

    This is the only node that writes to disk. A rerun replaces the whole folder.
    resume.md is the best Revision's Resume Draft, not the last. When no
    Revision was grounded, no Resume Draft is written: only review.md is.
    """
    workspace = state.get("workspace", "")
    if not workspace or not workspace.strip():
        raise ValueError("write_out: workspace is empty")
    job_posting = state.get("job_posting", "")
    if not job_posting or not job_posting.strip():
        raise ValueError("write_out: job_posting is empty")
    job_details = state.get("job_details")
    if job_details is None:
        raise ValueError("write_out: job_details is null")
    summary = summarise_run(state)

    folder = output_folder(Path(workspace), job_details, state.get("run_name"))
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)

    if summary.status != RunStatus.NO_GROUNDED_DRAFT:
        (folder / "resume.md").write_text(render_resume(summary), encoding="utf-8")
    (folder / "job-posting.md").write_text(job_posting, encoding="utf-8")
    revisions = state.get("revisions", DEFAULT_REVISIONS)
    (folder / "review.md").write_text(
        render_review(job_details, summary, revisions), encoding="utf-8"
    )

    return {"output_dir": str(folder)}
