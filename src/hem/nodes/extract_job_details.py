"""Node for extracting structured Job Details from a Job Posting."""

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import Runnable, RunnableConfig

from hem.models import ainvoke_structured, structured_model
from hem.prompts.extract_job_details import (
    EXTRACT_JOB_DETAILS_SYSTEM_PROMPT,
)
from hem.state import AgentState
from hem.types import JobDetails


def get_structured_model(chat_model: BaseChatModel | None = None) -> Runnable:
    """Bind the JobDetails schema to the extract role's chat model."""
    return structured_model("extract", JobDetails, chat_model)


async def extract_job_details(
    state: AgentState,
    _config: RunnableConfig | None = None,
    model: Runnable | None = None,
) -> AgentState:
    """Extract 14 structured Job Details fields from job_posting."""
    job_posting = state.get("job_posting", "")
    if not job_posting or not job_posting.strip():
        raise ValueError("extract_job_details: job_posting is empty")

    extract_model = model if model is not None else get_structured_model()
    job_details = await ainvoke_structured(
        extract_model,
        [
            SystemMessage(content=EXTRACT_JOB_DETAILS_SYSTEM_PROMPT),
            HumanMessage(content=job_posting),
        ],
        JobDetails,
    )
    return {"job_details": job_details}
