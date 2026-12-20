"""Graph construction for Hem."""

from collections.abc import Mapping
from functools import partial
from typing import Literal

from langchain_core.language_models import BaseChatModel
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from hem.models import MODEL_IDS, THINKING_ROLES, Role, build_chat_model
from hem.nodes.build_checklist import build_checklist
from hem.nodes.build_checklist import (
    get_structured_model as checklist_structured_model,
)
from hem.nodes.extract_job_details import extract_job_details
from hem.nodes.extract_job_details import (
    get_structured_model as extract_structured_model,
)
from hem.nodes.parse_job_posting import parse_job_posting
from hem.nodes.review_resume import review_resume
from hem.nodes.tailor_resume import get_structured_model as tailor_structured_model
from hem.nodes.tailor_resume import tailor_resume
from hem.nodes.write_out import write_out
from hem.review.fit import get_structured_model as fit_structured_model
from hem.review.grounding import get_structured_model as grounding_structured_model
from hem.review.verdict import stop_reason
from hem.state import AgentState, RunInput


def route_after_review(state: AgentState) -> Literal["tailor_resume", "write_out"]:
    """Revise on a Critique with Revisions left; otherwise write the run out."""
    return "tailor_resume" if stop_reason(state) is None else "write_out"


def build_graph(
    models: Mapping[Role, BaseChatModel] | None = None,
) -> CompiledStateGraph:
    """Build the Hem graph, filling each model role from `models` or its default.

    Args:
        models: Chat models by role. A role left out gets its default model
            from the shared factory.

    Returns:
        The compiled graph, with no checkpointer.
    """
    given = models if models is not None else {}

    def chat_model(role: Role) -> BaseChatModel:
        model = given.get(role)
        if model is not None:
            return model
        return build_chat_model(MODEL_IDS[role], thinking=role in THINKING_ROLES)

    builder = StateGraph(AgentState, input_schema=RunInput)
    builder.add_node("parse_job_posting", parse_job_posting)
    builder.add_node(
        "extract_job_details",
        partial(
            extract_job_details,
            model=extract_structured_model(chat_model("extract")),
        ),
    )
    builder.add_node(
        "build_checklist",
        partial(
            build_checklist,
            model=checklist_structured_model(chat_model("checklist")),
        ),
    )
    builder.add_node(
        "tailor_resume",
        partial(
            tailor_resume,
            model=tailor_structured_model(chat_model("tailor")),
        ),
    )
    builder.add_node(
        "review_resume",
        partial(
            review_resume,
            grounding_model=grounding_structured_model(chat_model("grounding_judge")),
            fit_model=fit_structured_model(chat_model("fit_judge")),
        ),
    )
    builder.add_node("write_out", write_out)

    builder.add_edge(START, "parse_job_posting")
    builder.add_edge("parse_job_posting", "extract_job_details")
    builder.add_edge("extract_job_details", "build_checklist")
    builder.add_edge("build_checklist", "tailor_resume")
    builder.add_edge("tailor_resume", "review_resume")
    # The explicit path map is what lets Studio draw the tailor ⇄ review loop.
    builder.add_conditional_edges(
        "review_resume",
        route_after_review,
        {"tailor_resume": "tailor_resume", "write_out": "write_out"},
    )
    builder.add_edge("write_out", END)

    compiled = builder.compile()
    compiled.name = "MainAgent"
    return compiled


graph = build_graph()
