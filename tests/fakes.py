"""Scripted fake chat models for tests that go through the run entry point."""

from collections.abc import Callable, Sequence
from typing import Any

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatResult
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from pydantic import BaseModel, Field


class ScriptedChatModel(GenericFakeChatModel):
    """Fake chat model that replies with scripted messages and records each call.

    It accepts `with_structured_output`, so a node can bind its schema to it. An
    extra call beyond the script raises, which fails the test.
    """

    received: list[list[BaseMessage]] = Field(default_factory=list)

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type | Callable | BaseTool],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable:
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.received.append(messages)
        return super()._generate(messages, stop, run_manager, **kwargs)


def structured_reply(schema: type[BaseModel], **args: Any) -> AIMessage:
    """Script one structured-output turn as the tool call the schema parses."""
    return AIMessage(
        content="",
        tool_calls=[{"name": schema.__name__, "args": args, "id": "call"}],
    )


def scripted(*replies: AIMessage) -> ScriptedChatModel:
    """Build a fake chat model that returns the given replies in order."""
    return ScriptedChatModel(messages=iter(replies))
