"""Shared chat-model factory and the model id for each LLM role."""

import os
from typing import Literal, TypedDict

from langchain_anthropic import ChatAnthropic
from pydantic import SecretStr

_HAIKU = "claude-haiku-4-5-20251001"

Role = Literal["extract", "checklist", "tailor", "grounding_judge", "fit_judge"]

EXTRACT_MODEL = _HAIKU
CHECKLIST_MODEL = _HAIKU
TAILOR_MODEL = _HAIKU
# A placeholder until model choice settles (#42): it only has to differ from
# the tailor's, so the judge doesn't grade its own model's writing.
GROUNDING_JUDGE_MODEL = "claude-sonnet-5-5"
# The same kind of placeholder, for the same reason.
FIT_JUDGE_MODEL = "claude-sonnet-5-5"

MODEL_IDS: dict[Role, str] = {
    "extract": EXTRACT_MODEL,
    "checklist": CHECKLIST_MODEL,
    "tailor": TAILOR_MODEL,
    "grounding_judge": GROUNDING_JUDGE_MODEL,
    "fit_judge": FIT_JUDGE_MODEL,
}

THINKING_ROLES: frozenset[Role] = frozenset({"fit_judge"})
"""Roles whose default chat model runs with extended thinking on."""


class _ApiKeyKwargs(TypedDict, total=False):
    api_key: SecretStr


class _ThinkingKwargs(TypedDict, total=False):
    thinking: dict[str, str]
    output_config: dict[str, str]


def build_chat_model(model_id: str, *, thinking: bool = False) -> ChatAnthropic:
    """Build a ChatAnthropic chat model for the given model id.

    Args:
        model_id: The Anthropic model id for the caller's role.
        thinking: Whether to turn extended thinking on.

    Returns:
        A configured ChatAnthropic chat model.
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    # Pass the key only when set: an explicit key outranks a LangSmith gateway
    # key, while an omitted one lets ChatAnthropic resolve it from the env.
    key_kwargs: _ApiKeyKwargs = {}
    if api_key is not None:
        key_kwargs["api_key"] = SecretStr(api_key)
    # Current models reject a thinking budget: adaptive thinking plus effort
    # is the only way to turn it on and set its depth.
    thinking_kwargs: _ThinkingKwargs = {}
    if thinking:
        thinking_kwargs["thinking"] = {"type": "adaptive"}
        thinking_kwargs["output_config"] = {"effort": "high"}
    return ChatAnthropic(
        model_name=model_id,
        max_retries=2,
        # Runtime defaults; pyright reads the positional Field(None) as required.
        timeout=None,
        stop=None,
        **key_kwargs,
        **thinking_kwargs,
    )
