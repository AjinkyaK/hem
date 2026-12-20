"""Shared chat-model factory and the model id for each LLM role."""

import os
from typing import Literal, TypedDict

from langchain_anthropic import ChatAnthropic
from pydantic import SecretStr

_HAIKU = "claude-haiku-4-5-20251001"

Role = Literal["extract", "tailor", "grounding_judge"]

EXTRACT_MODEL = _HAIKU
TAILOR_MODEL = _HAIKU
# A placeholder until model choice settles (#42): it only has to differ from
# the tailor's, so the judge doesn't grade its own model's writing.
GROUNDING_JUDGE_MODEL = "claude-sonnet-5-5"

MODEL_IDS: dict[Role, str] = {
    "extract": EXTRACT_MODEL,
    "tailor": TAILOR_MODEL,
    "grounding_judge": GROUNDING_JUDGE_MODEL,
}


class _ApiKeyKwargs(TypedDict, total=False):
    api_key: SecretStr


def build_chat_model(model_id: str) -> ChatAnthropic:
    """Build a ChatAnthropic chat model for the given model id.

    Args:
        model_id: The Anthropic model id for the caller's role.

    Returns:
        A configured ChatAnthropic chat model.
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    # Pass the key only when set: an explicit key outranks a LangSmith gateway
    # key, while an omitted one lets ChatAnthropic resolve it from the env.
    key_kwargs: _ApiKeyKwargs = {}
    if api_key is not None:
        key_kwargs["api_key"] = SecretStr(api_key)
    return ChatAnthropic(
        model_name=model_id,
        max_retries=2,
        # Runtime defaults; pyright reads the positional Field(None) as required.
        timeout=None,
        stop=None,
        **key_kwargs,
    )
