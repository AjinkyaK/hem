"""Node that reviews a Resume Draft and merges its stages into one Verdict."""

from langchain_core.runnables import Runnable, RunnableConfig

from hem.review.code_checks import run_code_checks
from hem.review.grounding import grounding_critique, judge_grounding
from hem.review.verdict import merge_verdict
from hem.state import AgentState
from hem.types import CritiqueItem


async def review_resume(
    state: AgentState,
    _config: RunnableConfig | None = None,
    grounding_model: Runnable | None = None,
) -> AgentState:
    """Review the latest Resume Draft and record its Verdict.

    Every stage runs every round, so the tailor always gets a complete Critique.
    """
    resume_draft = state.get("resume_draft")
    if resume_draft is None:
        raise ValueError("review_resume: resume_draft is null")
    if not resume_draft.strip():
        raise ValueError("review_resume: resume_draft is empty")
    portfolio = state.get("portfolio", "")
    if not portfolio or not portfolio.strip():
        raise ValueError("review_resume: portfolio is empty")
    portfolio_facts = state.get("portfolio_facts")
    if portfolio_facts is None:
        raise ValueError("review_resume: portfolio_facts is null")
    brief_settings = state.get("brief_settings")
    if brief_settings is None:
        raise ValueError("review_resume: brief_settings is null")
    revision = state.get("revision")
    if revision is None:
        raise ValueError("review_resume: revision is null")

    claims = await judge_grounding(resume_draft, portfolio, grounding_model)
    critique: list[CritiqueItem] = [
        *run_code_checks(resume_draft, portfolio, portfolio_facts, brief_settings),
        *grounding_critique(claims),
        # Later stages (grounding judge, fit judge) add their items here.
    ]
    return {"verdict": merge_verdict(revision, critique), "claims": claims}
