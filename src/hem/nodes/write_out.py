"""Node that writes a run's output folder into the Workspace."""

import re
import shutil
from pathlib import Path

from langchain_core.runnables import RunnableConfig

from hem.review.fit import (
    DEFAULT_POOR_FIT_THRESHOLD,
    gap_count,
    is_poor_fit,
)
from hem.review.grounding import is_grounded
from hem.review.verdict import DEFAULT_REVISIONS, StopReason, best_draft, stop_reason
from hem.state import AgentState
from hem.types import ChecklistResult, Claim, JobDetails, ReviewedDraft, Verdict

NOT_PASSED_BANNER = (
    "> **Not passed.** This Resume Draft still has blocking Critique items "
    "(see review.md). Fix them and check every line against your Portfolio "
    "before you send it."
)


def slugify(text: str) -> str:
    """Lowercase text and join its alphanumeric runs with hyphens."""
    return "-".join(re.findall(r"[a-z0-9]+", text.lower()))


def output_folder(workspace: Path, job_details: JobDetails, name: str | None) -> Path:
    """Return `resumes/<company>/<title>[-<name>]/` inside the Workspace."""
    company = slugify(job_details.company)
    title = slugify(job_details.title)
    # An empty slug would point the folder at a parent, which a rerun then deletes.
    if not company or not title:
        raise ValueError(
            "write_out: job_details company and title need a letter or digit"
        )
    if name:
        suffix = slugify(name)
        if suffix:
            title = f"{title}-{suffix}"
    return workspace / "resumes" / company / title


NO_ITEMS = "None.\n"


def poor_fit_banner(verdict: Verdict) -> str:
    """Say how many "must" items are Gaps, for a Job Posting that is a poor fit."""
    gaps, musts = gap_count(verdict)
    return (
        f'> **Poor fit.** Gaps cover {gaps} of {musts} "must" items in this Job '
        "Posting (see review.md). Weigh that before you apply."
    )


def status_banners(
    verdict: Verdict, poor_fit_threshold: float = DEFAULT_POOR_FIT_THRESHOLD
) -> list[str]:
    """Return the status lines that open resume.md, if any."""
    banners = [] if verdict.passed else [NOT_PASSED_BANNER]
    if is_poor_fit(verdict, poor_fit_threshold):
        banners.append(poor_fit_banner(verdict))
    return banners


def render_resume(
    resume_draft: str,
    verdict: Verdict,
    poor_fit_threshold: float = DEFAULT_POOR_FIT_THRESHOLD,
) -> str:
    """Render resume.md: any status banners, then the Resume Draft."""
    banners = "".join(
        f"{banner}\n\n" for banner in status_banners(verdict, poor_fit_threshold)
    )
    return f"{banners}{resume_draft}"


def fit_summary(verdict: Verdict, poor_fit_threshold: float) -> str:
    """State the fit, as Gaps out of the "must" items."""
    gaps, musts = gap_count(verdict)
    fit = "Poor fit" if is_poor_fit(verdict, poor_fit_threshold) else "Good fit"
    return f'{fit} (Gaps: {gaps} of {musts} "must" items)'


def verdict_label(verdict: Verdict, grounded: bool) -> str:
    """State the best Resume Draft's Verdict for the review.md header."""
    if not grounded:
        return "No grounded draft"
    return "Passed" if verdict.passed else "Not passed"


def best_draft_label(best: ReviewedDraft) -> str:
    """Name the Revision written as resume.md, or say none was grounded."""
    if not is_grounded(best.claims):
        return "None (no Revision was grounded)"
    return f"Revision {best.verdict.revision}"


def render_review(
    job_details: JobDetails,
    best: ReviewedDraft,
    last_revision: int,
    reason: StopReason,
    revisions: int,
    poor_fit_threshold: float = DEFAULT_POOR_FIT_THRESHOLD,
) -> str:
    """Render review.md: a header table, then one section per report part.

    Every part but the Revisions used describes the best Resume Draft.
    """
    verdict, claims = best.verdict, best.claims
    rows = [
        ("Verdict", verdict_label(verdict, is_grounded(claims))),
        (
            "Revisions used",
            f"{last_revision - 1} of {revisions} further Revisions (stopped: {reason})",
        ),
        ("Best draft", best_draft_label(best)),
        ("Fit", fit_summary(verdict, poor_fit_threshold)),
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
    """Render each checklist item with its priority and how the draft meets it."""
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
    return " ".join(text.split()).replace("|", "\\|")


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
    Revision was grounded, no Resume Draft is written: only the review is.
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
    verdict = state.get("verdict")
    if verdict is None:
        raise ValueError("write_out: verdict is null")
    reviewed = state.get("reviewed_drafts", [])
    if not reviewed:
        raise ValueError("write_out: reviewed_drafts is empty")
    reason = stop_reason(state)
    if reason is None:
        raise ValueError("write_out: the Revisions have not stopped")

    folder = output_folder(Path(workspace), job_details, state.get("run_name"))
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)

    revisions = state.get("revisions", DEFAULT_REVISIONS)
    poor_fit_threshold = state.get("poor_fit_threshold", DEFAULT_POOR_FIT_THRESHOLD)
    best = best_draft(reviewed)
    if is_grounded(best.claims):
        (folder / "resume.md").write_text(
            render_resume(best.resume_draft, best.verdict, poor_fit_threshold),
            encoding="utf-8",
        )
    (folder / "job-posting.md").write_text(job_posting, encoding="utf-8")
    (folder / "review.md").write_text(
        render_review(
            job_details,
            best,
            verdict.revision,
            reason,
            revisions,
            poor_fit_threshold,
        ),
        encoding="utf-8",
    )

    return {"output_dir": str(folder)}
