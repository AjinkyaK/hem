"""Node that reviews a Resume Draft and merges its stages into one Verdict."""

from langchain_core.runnables import Runnable, RunnableConfig

from hem.review.code_checks import run_code_checks
from hem.review.fit_judge import get_structured_model as get_fit_judge_model
from hem.review.fit_judge import judge_fit
from hem.review.grounding_judge import (
    get_structured_model as get_grounding_judge_model,
)
from hem.review.grounding_judge import grounding_critique, judge_grounding
from hem.review.verdict import merge_verdict
from hem.state import AgentState
from hem.types import CritiqueItem, ReviewedDraft


async def review_resume(
    state: AgentState,
    _config: RunnableConfig | None = None,
    grounding_model: Runnable | None = None,
    fit_model: Runnable | None = None,
) -> AgentState:
    """Review the latest Resume Draft and record its Verdict.

    Each Revision's draft is kept with its Review, so the best draft can be
    written out even when a later Revision is worse.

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
    checklist = state.get("checklist")
    if checklist is None:
        raise ValueError("review_resume: checklist is null")

    grounding_judge = (
        grounding_model if grounding_model is not None else get_grounding_judge_model()
    )
    fit_judge = fit_model if fit_model is not None else get_fit_judge_model()
    claims = await judge_grounding(resume_draft, portfolio, grounding_judge)
    fit = await judge_fit(resume_draft, portfolio, checklist, fit_judge)
    critique: list[CritiqueItem] = [
        *run_code_checks(resume_draft, portfolio, portfolio_facts, brief_settings),
        *grounding_critique(claims),
        *fit.critique,
    ]
    verdict = merge_verdict(revision, critique).model_copy(
        update={"checklist": fit.results}
    )
    reviewed = ReviewedDraft(resume_draft=resume_draft, verdict=verdict, claims=claims)
    return {
        "verdict": verdict,
        "reviewed_drafts": [*state.get("reviewed_drafts", []), reviewed],
    }
