"""Node that builds the checklist each Review judges the Resume Draft's fit by."""

import json
import re

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import Runnable, RunnableConfig

from hem.models import CHECKLIST_MODEL, build_chat_model
from hem.prompts.build_checklist import BUILD_CHECKLIST_SYSTEM_PROMPT
from hem.state import AgentState
from hem.types import Checklist, ChecklistItem, PortfolioFacts

_YEARS = re.compile(r"(\d+)\s*\+?\s*years?\b", re.IGNORECASE)
_TOKEN = re.compile(r"[A-Za-z][\w+#.]*[\w+#]|[A-Za-z]")


def get_structured_model(chat_model: BaseChatModel | None = None) -> Runnable:
    """Bind the Checklist schema to the checklist role's chat model."""
    chat = chat_model if chat_model is not None else build_chat_model(CHECKLIST_MODEL)
    return chat.with_structured_output(Checklist)


def _mentions(text: str, name: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text) is not None


def _named_technologies(requirement: str) -> list[str]:
    """Return the tokens that name something, as the Fixed Facts check reads them.

    A token names something when it has an inner capital or digit (FastAPI,
    EC2), or is capitalised past the start. The first token counts too when
    every word is capitalised, as in "Rust" or "Google Cloud".
    """
    tokens = [match[0] for match in _TOKEN.finditer(requirement)]
    all_capitalised = all(token[0].isupper() for token in tokens)
    return [
        token
        for position, token in enumerate(tokens)
        if any(c.isupper() or c.isdigit() for c in token[1:])
        or (token[0].isupper() and (position > 0 or all_capitalised))
    ]


def code_gap(requirement: str, portfolio: str, facts: PortfolioFacts) -> bool | None:
    """Decide whether a fixed-fact item is a Gap, or None when code can't tell.

    Code decides years of experience and named technologies. Anything else is
    left to the checklist model.
    """
    years = _YEARS.search(requirement)
    if years:
        return facts.years_experience < int(years[1])
    skills = [skill for group in facts.skills.values() for skill in group]
    if any(_mentions(requirement, skill) for skill in skills):
        return False
    names = _named_technologies(requirement)
    if names:
        lowered = portfolio.lower()
        return not any(_mentions(lowered, name.lower()) for name in names)
    return None


def mark_gaps(checklist: Checklist, portfolio: str, facts: PortfolioFacts) -> Checklist:
    """Number the items R1, R2, ... and pre-mark the fixed-fact items that are Gaps.

    A capability item is never pre-marked: only the fit judge can tell whether
    Portfolio experience, reworded, meets it.
    """
    items: list[ChecklistItem] = []
    for number, item in enumerate(checklist.items, start=1):
        gap = False
        if item.kind == "fixed_fact":
            decided = code_gap(item.requirement, portfolio, facts)
            gap = item.gap if decided is None else decided
        items.append(item.model_copy(update={"id": f"R{number}", "gap": gap}))
    return Checklist(items=items)


async def build_checklist(
    state: AgentState,
    _config: RunnableConfig | None = None,
    model: Runnable | None = None,
) -> AgentState:
    """Build the run's checklist from the Job Details, with Gaps pre-marked."""
    job_details = state.get("job_details")
    if job_details is None:
        raise ValueError("build_checklist: job_details is null")
    portfolio = state.get("portfolio", "")
    if not portfolio or not portfolio.strip():
        raise ValueError("build_checklist: portfolio is empty")
    portfolio_facts = state.get("portfolio_facts")
    if portfolio_facts is None:
        raise ValueError("build_checklist: portfolio_facts is null")

    structured_model = model if model is not None else get_structured_model()
    result = await structured_model.ainvoke(
        [
            SystemMessage(
                content=f"{BUILD_CHECKLIST_SYSTEM_PROMPT}\n"
                f"{portfolio_facts.model_dump_json(indent=2)}"
            ),
            HumanMessage(
                content="Job Details:\n"
                + json.dumps(job_details.model_dump(by_alias=True), indent=2)
            ),
        ]
    )

    checklist = (
        result if isinstance(result, Checklist) else Checklist.model_validate(result)
    )
    return {"checklist": mark_gaps(checklist, portfolio, portfolio_facts)}
