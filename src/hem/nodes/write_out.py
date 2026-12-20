"""Node that writes a run's output folder into the Workspace."""

import re
import shutil
from pathlib import Path

from langchain_core.runnables import RunnableConfig

from hem.state import AgentState
from hem.types import JobDetails

NOT_REVIEWED_BANNER = (
    "> **Not reviewed.** No Reviewer checked this Resume Draft. "
    "Check every line against your Portfolio before you send it."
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


def render_review(job_details: JobDetails) -> str:
    """Render the review report for a Resume Draft no Reviewer has checked."""
    key_themes = ", ".join(job_details.key_themes)
    return (
        f"# Review: {job_details.title}, {job_details.company}\n"
        "\n"
        "| | |\n"
        "|---|---|\n"
        "| **Verdict** | Not reviewed |\n"
        f"| **Key themes** | {key_themes} |\n"
    )


async def write_out(
    state: AgentState,
    _config: RunnableConfig | None = None,
) -> AgentState:
    """Write resume.md, job-posting.md and review.md into the job's folder.

    This is the only node that writes to disk. A rerun replaces the whole folder.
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
    resume_draft = state.get("resume_draft")
    if resume_draft is None:
        raise ValueError("write_out: resume_draft is null")
    if not resume_draft.strip():
        raise ValueError("write_out: resume_draft is empty")

    folder = output_folder(Path(workspace), job_details, state.get("run_name"))
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)

    (folder / "resume.md").write_text(
        f"{NOT_REVIEWED_BANNER}\n\n{resume_draft}", encoding="utf-8"
    )
    (folder / "job-posting.md").write_text(job_posting, encoding="utf-8")
    (folder / "review.md").write_text(render_review(job_details), encoding="utf-8")

    return {"output_dir": str(folder)}
