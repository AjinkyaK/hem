"""Node that writes every Resume Draft: Revision 1 and each later Revision."""

import json

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import Runnable, RunnableConfig

from hem.models import ainvoke_structured, structured_model
from hem.prompts.tailor_resume import (
    REVISION_REQUEST,
    TAILOR_RESUME_SYSTEM_PROMPT,
)
from hem.review.fit_judge import render_checklist
from hem.state import AgentState
from hem.types import TailorOutput, Verdict


def get_structured_model(chat_model: BaseChatModel | None = None) -> Runnable:
    """Bind the TailorOutput schema to the tailor role's chat model."""
    return structured_model("tailor", TailorOutput, chat_model)


def system_prompt(portfolio: str, brief: str) -> str:
    """Append the Portfolio and Brief, word for word, to the tailoring prompt.

    They are added as-is rather than templated in, so the whole system prompt
    stays identical across Revisions and can be prompt-cached.
    """
    return (
        f"{TAILOR_RESUME_SYSTEM_PROMPT}\n\n"
        f"{_block('portfolio', portfolio)}\n\n"
        f"{_block('brief', brief)}"
    )


def _block(label: str, text: str) -> str:
    closing = "" if text.endswith("\n") else "\n"
    return f"<{label}>\n{text}{closing}</{label}>"


def render_critique(verdict: Verdict) -> str:
    """Render a Verdict's Critique items, one per line, for the tailor."""
    return "".join(
        f"- {item.id} ({item.severity}) at {item.location}. {item.check}: "
        f"{item.evidence} Fix: {item.fix}\n"
        for item in verdict.critique
    )


def revision_request(resume_draft: str, verdict: Verdict) -> str:
    """Ask for the next Revision of a Resume Draft, with its full Critique."""
    return (
        f"{REVISION_REQUEST}\n\n"
        f"{_block('resume_draft', resume_draft)}\n\n"
        f"{_block('critique', render_critique(verdict))}"
    )


async def tailor_resume(
    state: AgentState,
    _config: RunnableConfig | None = None,
    model: Runnable | None = None,
) -> AgentState:
    """Generate the Resume Draft from the Portfolio, Brief and Job Details."""
    portfolio = state.get("portfolio", "")
    if not portfolio or not portfolio.strip():
        raise ValueError("tailor_resume: portfolio is empty")
    brief = state.get("brief", "")
    if not brief or not brief.strip():
        raise ValueError("tailor_resume: brief is empty")
    job_details = state.get("job_details")
    if job_details is None:
        raise ValueError("tailor_resume: job_details is null")

    details = json.dumps(job_details.model_dump(by_alias=True), indent=2)
    user_parts = [f"Job Details:\n{details}"]
    checklist = state.get("checklist")
    if checklist is not None:
        user_parts.append(_block("checklist", render_checklist(checklist)))
    verdict = state.get("verdict")
    previous_draft = state.get("resume_draft")
    if verdict is not None and previous_draft:
        user_parts.append(revision_request(previous_draft, verdict))

    tailor_model = model if model is not None else get_structured_model()
    output = await ainvoke_structured(
        tailor_model,
        [
            SystemMessage(content=system_prompt(portfolio, brief)),
            HumanMessage(content="\n\n".join(user_parts)),
        ],
        TailorOutput,
    )
    return {"resume_draft": output.resume, "revision": state.get("revision", 0) + 1}
