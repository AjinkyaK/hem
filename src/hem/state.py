"""State definition for the Hem graph."""

from typing import Annotated

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages
from typing_extensions import TypedDict

from hem.types import (
    BriefSettings,
    Checklist,
    Claim,
    JobDetails,
    PortfolioFacts,
    Verdict,
)


class RunInput(TypedDict, total=False):
    """What a run starts with: the graph's input, as Studio shows it."""

    job_posting: str
    workspace: str
    portfolio: str
    portfolio_facts: PortfolioFacts
    brief: str
    brief_settings: BriefSettings
    run_name: str | None
    revisions: int
    poor_fit_threshold: float


class AgentState(RunInput, total=False):
    """The central state of the resume tailoring workflow."""

    messages: Annotated[list[BaseMessage], add_messages]
    job_details: JobDetails | None
    checklist: Checklist | None
    resume_draft: str | None
    revision: int
    verdict: Verdict | None
    claims: list[Claim]
    output_dir: str
