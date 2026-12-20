"""Node for parsing job input (handling plain text vs URL extraction)."""

import httpx
import trafilatura
from langchain_core.runnables import RunnableConfig

from hem.errors import InputError
from hem.state import AgentState


def is_url(input_str: str) -> bool:
    """Check if input begins with http:// or https://."""
    stripped = input_str.lstrip()
    return stripped.startswith("http://") or stripped.startswith("https://")


async def fetch_and_strip_html(url: str) -> str:
    """Fetch HTML content from a URL and extract readable text.

    Raises:
        InputError: The URL can't be reached or holds no readable text.
    """
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(url, follow_redirects=True)
    except httpx.HTTPError as error:
        raise InputError(f"Failed to fetch job posting from {url}: {error}") from error
    if response.status_code >= 400:
        raise InputError(
            f"Failed to fetch job posting from {url}: "
            f"{response.status_code} {response.reason_phrase}"
        )

    content = trafilatura.extract(response.text, include_comments=False)
    if not content or not content.strip():
        raise InputError(
            f"Failed to extract readable job posting content from {url}. "
            "Paste the posting text instead."
        )
    return content.strip()


async def parse_job_posting(
    state: AgentState,
    _config: RunnableConfig | None = None,
) -> AgentState:
    """Parse job_posting: return plain text as-is or fetch and parse if a URL."""
    job_posting = state.get("job_posting", "")
    if not job_posting or not job_posting.strip():
        raise ValueError("parse_job_posting: job_posting is empty")

    trimmed_input = job_posting.strip()
    if not is_url(trimmed_input):
        return {"job_posting": job_posting}

    text = await fetch_and_strip_html(trimmed_input)
    return {"job_posting": text}
