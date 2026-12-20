"""Unit tests for TailorOutput schema and tailor_resume node."""

from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from hem.nodes.tailor_resume import tailor_resume
from hem.state import AgentState
from hem.types import JobDetails, TailorOutput


def test_validates_complete_valid_tailor_output():
    output = TailorOutput(
        thinking="Phase 1 reasoning here...",
        resume="# Jane Doe\n\n## Professional summary\n...",
    )
    assert output.thinking == "Phase 1 reasoning here..."
    assert output.resume.startswith("# Jane Doe")


def test_rejects_missing_thinking():
    with pytest.raises(ValidationError):
        TailorOutput(resume="# Resume")  # pyright: ignore[reportCallIssue]


def test_rejects_missing_resume():
    with pytest.raises(ValidationError):
        TailorOutput(thinking="Reasoning")  # pyright: ignore[reportCallIssue]


def test_rejects_non_string_fields():
    with pytest.raises(ValidationError):
        TailorOutput(thinking=123, resume="# Resume")  # pyright: ignore[reportArgumentType]
    with pytest.raises(ValidationError):
        TailorOutput(thinking="Reasoning", resume={"content": "# Resume"})  # pyright: ignore[reportArgumentType]


def test_accepts_empty_strings_for_both_fields():
    output = TailorOutput(thinking="", resume="")
    assert output.thinking == ""
    assert output.resume == ""


@pytest.mark.asyncio
async def test_tailor_resume_extracts_resume_draft(base_job_details):
    mock_model = AsyncMock()
    mock_model.ainvoke.return_value = TailorOutput(
        thinking="Phase 1 reasoning",
        resume="# Resume Draft\n\n## Professional summary\n...",
    )

    state: AgentState = {
        "messages": [],
        "job_posting": "raw job text",
        "portfolio": "Portfolio content",
        "brief": "Brief content",
        "job_details": JobDetails(**base_job_details),
        "resume_draft": None,
        "revision": 0,
    }

    result = await tailor_resume(state, model=mock_model)
    assert result == {
        "resume_draft": "# Resume Draft\n\n## Professional summary\n...",
        "revision": 1,
    }
    assert mock_model.ainvoke.await_count == 1


@pytest.mark.asyncio
async def test_tailor_resume_throws_when_portfolio_empty(base_job_details):
    mock_model = AsyncMock()
    state: AgentState = {
        "messages": [],
        "job_posting": "raw job text",
        "portfolio": "   ",
        "brief": "Brief content",
        "job_details": JobDetails(**base_job_details),
    }

    with pytest.raises(ValueError, match="portfolio is empty"):
        await tailor_resume(state, model=mock_model)
    assert mock_model.ainvoke.await_count == 0


@pytest.mark.asyncio
async def test_tailor_resume_throws_when_brief_empty(base_job_details):
    mock_model = AsyncMock()
    state: AgentState = {
        "messages": [],
        "job_posting": "raw job text",
        "portfolio": "Portfolio content",
        "brief": "",
        "job_details": JobDetails(**base_job_details),
    }

    with pytest.raises(ValueError, match="brief is empty"):
        await tailor_resume(state, model=mock_model)
    assert mock_model.ainvoke.await_count == 0


@pytest.mark.asyncio
async def test_tailor_resume_throws_when_job_details_null():
    mock_model = AsyncMock()
    state: AgentState = {
        "messages": [],
        "job_posting": "raw job text",
        "portfolio": "Portfolio content",
        "brief": "Brief content",
        "job_details": None,
    }

    with pytest.raises(ValueError, match="job_details is null"):
        await tailor_resume(state, model=mock_model)
    assert mock_model.ainvoke.await_count == 0
