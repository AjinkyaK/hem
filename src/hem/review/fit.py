"""The fit judge stage: how the Resume Draft meets the checklist, and poor fit."""

from dataclasses import dataclass

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import Runnable

from hem.models import FIT_JUDGE_MODEL, build_chat_model
from hem.prompts.fit_judge import FIT_JUDGE_SYSTEM_PROMPT
from hem.review.fixed_facts import LOCATION_SEPARATOR
from hem.types import (
    Checklist,
    ChecklistItem,
    ChecklistResult,
    CritiqueItem,
    FitJudgment,
    FitResult,
    Verdict,
)

DEFAULT_POOR_FIT_THRESHOLD = 0.5
"""The share of "must" items Gaps may cover before a run is a poor fit."""


def get_structured_model(chat_model: BaseChatModel | None = None) -> Runnable:
    """Bind the FitJudgment schema to the fit judge role's chat model."""
    chat = (
        chat_model
        if chat_model is not None
        else build_chat_model(FIT_JUDGE_MODEL, thinking=True)
    )
    # With thinking on, or on a model that rejects forced tool use, the tool
    # call isn't forced and may not come back: native structured output is safe.
    return chat.with_structured_output(FitJudgment, method="json_schema")


@dataclass(frozen=True)
class FitReview:
    """What the fit judge stage reports: its Critique items and each item's result."""

    critique: list[CritiqueItem]
    results: list[ChecklistResult]


def kind_label(item: ChecklistItem) -> str:
    """Name a checklist item's kind as prose writes it."""
    return "Fixed Fact" if item.kind == "fixed_fact" else "capability"


def render_checklist(checklist: Checklist) -> str:
    """Render the checklist, one item per line, marking its Gaps."""
    return "".join(
        f"- {item.id} ({item.priority}, {kind_label(item)}) {item.requirement}"
        f"{' [Gap: no Anchor found]' if item.gap else ''}\n"
        for item in checklist.items
    )


async def judge_fit(
    resume_draft: str, portfolio: str, checklist: Checklist, model: Runnable
) -> FitReview:
    """Judge each checklist item against the Resume Draft and the Portfolio.

    The judge never sees the Brief. Code enforces two rules the prompt states:
    a fixed-fact item can't be met by rewording, and an item the judge skipped
    is not met. Each unmet item that isn't a Gap becomes a Critique item,
    blocking for "must" and minor for "should".
    """
    reply = await model.ainvoke(
        [
            SystemMessage(
                content=f"{FIT_JUDGE_SYSTEM_PROMPT}\n"
                f"<portfolio>\n{portfolio}\n</portfolio>"
            ),
            HumanMessage(
                content=f"<checklist>\n{render_checklist(checklist)}</checklist>\n\n"
                f"<resume_draft>\n{resume_draft}\n</resume_draft>"
            ),
        ]
    )
    judgment = (
        reply if isinstance(reply, FitJudgment) else FitJudgment.model_validate(reply)
    )
    calls = {call.id: call for call in judgment.results}

    critique: list[CritiqueItem] = []
    results: list[ChecklistResult] = []
    for item in checklist.items:
        call = calls.get(item.id)
        result: FitResult = call.result if call is not None else "not_met"
        reason = call.reason if call is not None else "The fit judge gave no result."
        if item.kind == "fixed_fact" and result == "met_by_rewording":
            result = "not_met"
            reason = f"A Fixed Fact can't be met by rewording. {reason}"
        checked = ChecklistResult(item=item, result=result)
        results.append(checked)
        if not checked.met and not checked.gap:
            critique.append(_unmet(item, reason))
    return FitReview(critique=critique, results=results)


def _unmet(item: ChecklistItem, reason: str) -> CritiqueItem:
    if item.kind == "fixed_fact":
        fix = (
            f"State {item.requirement} as the Portfolio does, if it does. "
            "Never reword or invent a Fixed Fact."
        )
    else:
        fix = (
            f"Bring out the Portfolio experience that shows {item.requirement}, "
            "in the Job Posting's terms. Never invent it."
        )
    return CritiqueItem(
        severity="blocking" if item.priority == "must" else "minor",
        location=f'Checklist{LOCATION_SEPARATOR}"{item.requirement}"',
        check=f"Checklist ({item.priority})",
        evidence=reason,
        fix=fix,
    )


def gap_count(verdict: Verdict) -> tuple[int, int]:
    """Return how many "must" items are Gaps, and how many "must" items there are."""
    musts = [result for result in verdict.checklist if result.item.priority == "must"]
    return sum(result.gap for result in musts), len(musts)


def is_poor_fit(verdict: Verdict, threshold: float) -> bool:
    """Whether Gaps cover more than `threshold` of the "must" items."""
    gaps, musts = gap_count(verdict)
    return musts > 0 and gaps / musts > threshold
