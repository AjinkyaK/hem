"""Node for generating the first Resume Draft (Revision 1) via Tailoring."""

import json
from typing import cast

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import Runnable, RunnableConfig

from hem.models import TAILOR_MODEL, build_chat_model
from hem.prompts.tailor_resume import (
    TAILOR_RESUME_SYSTEM_PROMPT,
)
from hem.state import AgentState
from hem.types import JobDetails, TailorOutput


def get_structured_model(chat_model: BaseChatModel | None = None) -> Runnable:
    """Bind the TailorOutput schema to the tailor role's chat model."""
    chat = chat_model if chat_model is not None else build_chat_model(TAILOR_MODEL)
    return chat.with_structured_output(TailorOutput)


async def tailor_resume(
    state: AgentState,
    _config: RunnableConfig | None = None,
    model: Runnable | None = None,
) -> AgentState:
    """Generate the Resume Draft from the Portfolio and Job Details."""
    portfolio = state.get("portfolio", "")
    if not portfolio or not portfolio.strip():
        raise ValueError("tailor_resume: portfolio is empty")
    job_details = state.get("job_details")
    if not job_details:
        raise ValueError("tailor_resume: job_details is null")

    if isinstance(job_details, JobDetails):
        details_str = json.dumps(job_details.model_dump(by_alias=True), indent=2)
    elif isinstance(job_details, dict):
        details_str = json.dumps(job_details, indent=2)
    else:
        details_str = str(job_details)

    structured_model = model if model is not None else get_structured_model()
    result = await structured_model.ainvoke(
        [
            SystemMessage(content=TAILOR_RESUME_SYSTEM_PROMPT),
            HumanMessage(
                content=f"Portfolio:\n{portfolio}\n\nJob Details:\n{details_str}"
            ),
        ]
    )

    resume_text = (
        result.resume
        if isinstance(result, TailorOutput)
        else cast(dict, result)["resume"]
    )
    return {"resume_draft": resume_text, "revision": 1}
