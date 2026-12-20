"""Workspace loader: read and validate the Portfolio and Brief before a run."""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

import yaml
from pydantic import BaseModel, ValidationError

from hem.errors import InputError
from hem.types import BriefSettings, PortfolioFacts

_Model = TypeVar("_Model", bound=BaseModel)

EXAMPLE_BRIEF = "examples/workspace/brief.md"
INDEPENDENT_PROJECTS = "Independent projects"
_PROJECT_HEADING = re.compile(r"^(?P<project>.+?) \((?P<role>[^()]+)\)$")


@dataclass(frozen=True)
class Workspace:
    """The Applicant's Portfolio and Brief, raw and parsed."""

    portfolio: str
    portfolio_facts: PortfolioFacts
    brief: str
    brief_settings: BriefSettings


def load_workspace(path: Path) -> Workspace:
    """Read and validate the Workspace's Portfolio and Brief.

    Args:
        path: The Workspace directory.

    Returns:
        The loaded Workspace.

    Raises:
        InputError: A file is missing or invalid. The message names the file
            and the offending key, heading or date.
    """
    portfolio_path = path / "portfolio.md"
    if not portfolio_path.is_file():
        raise InputError(f"No Portfolio found: {portfolio_path} does not exist.")
    brief_path = path / "brief.md"
    if not brief_path.is_file():
        raise InputError(
            f"No Brief found: {brief_path} does not exist. "
            f"Copy {EXAMPLE_BRIEF} from the hem repository as a starter."
        )

    portfolio = portfolio_path.read_text(encoding="utf-8")
    brief = brief_path.read_text(encoding="utf-8")
    portfolio_front, portfolio_body = _split_front_matter("portfolio.md", portfolio)
    portfolio_facts = _validate("portfolio.md", PortfolioFacts, portfolio_front)
    _check_project_bank(portfolio_facts, portfolio_body)
    brief_front, _brief_body = _split_front_matter("brief.md", brief)
    return Workspace(
        portfolio=portfolio,
        portfolio_facts=portfolio_facts,
        brief=brief,
        brief_settings=_validate("brief.md", BriefSettings, brief_front),
    )


def _split_front_matter(filename: str, text: str) -> tuple[object, str]:
    """Split a file into its parsed YAML front matter and its markdown body."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        raise InputError(
            f"{filename}: no YAML front matter (the file must start with a '---' line)."
        )
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            front, body = "".join(lines[1:index]), "".join(lines[index + 1 :])
            break
    else:
        raise InputError(f"{filename}: the YAML front matter has no closing '---'.")

    try:
        return yaml.safe_load(front), body
    except yaml.YAMLError as error:
        raise InputError(f"{filename}: invalid YAML front matter: {error}") from error


def _validate(filename: str, model: type[_Model], front: object) -> _Model:
    """Validate front matter against its model, naming every bad key."""
    if not isinstance(front, dict):
        raise InputError(f"{filename}: the YAML front matter must be a mapping.")
    try:
        return model.model_validate(front)
    except ValidationError as error:
        problems = "\n".join(
            f"  {'.'.join(str(part) for part in issue['loc'])}: {issue['msg']}"
            + (
                f" (got {issue['input']!r})"
                if isinstance(issue["input"], str | int | float)
                else ""
            )
            for issue in error.errors()
        )
        raise InputError(f"{filename}: invalid front matter:\n{problems}") from error


def _check_project_bank(facts: PortfolioFacts, body: str) -> None:
    """Check the Portfolio body's headings against its employers and roles.

    The body holds one `## <Employer>` per employer, in front-matter order, then
    an optional `## Independent projects`. Each `### <Project> (<Role title>)`
    under an employer must name one of that employer's roles.
    """
    roles = {
        employer.name: [role.title for role in employer.roles]
        for employer in facts.employers
    }
    sections: list[str] = []
    in_code_block = False
    for line in body.splitlines():
        if line.startswith("```"):
            in_code_block = not in_code_block
        if in_code_block:
            continue
        if line.startswith("## "):
            section = line[3:].strip()
            if section != INDEPENDENT_PROJECTS and section not in roles:
                raise InputError(
                    f"portfolio.md: heading {line.strip()!r} names no employer in "
                    f"the front matter (employers: {', '.join(roles)}; or "
                    f"'## {INDEPENDENT_PROJECTS}')."
                )
            if INDEPENDENT_PROJECTS in sections:
                raise InputError(
                    f"portfolio.md: heading {line.strip()!r} comes after "
                    f"'## {INDEPENDENT_PROJECTS}', which must be the last section."
                )
            if section in sections:
                raise InputError(f"portfolio.md: heading {line.strip()!r} repeats.")
            sections.append(section)
        elif line.startswith("### "):
            heading = line.strip()
            if not sections:
                raise InputError(
                    f"portfolio.md: project heading {heading!r} is not under an "
                    "employer heading."
                )
            employer = sections[-1]
            if employer == INDEPENDENT_PROJECTS:
                continue
            match = _PROJECT_HEADING.match(heading[4:].strip())
            if match is None:
                raise InputError(
                    f"portfolio.md: project heading {heading!r} under '## {employer}' "
                    "must name its role: '### <Project> (<Role title>)'."
                )
            if match["role"] not in roles[employer]:
                raise InputError(
                    f"portfolio.md: project heading {heading!r} names the role "
                    f"{match['role']!r}, which is not a role at {employer} "
                    f"(roles: {', '.join(roles[employer])})."
                )

    employer_sections = [s for s in sections if s != INDEPENDENT_PROJECTS]
    if employer_sections != list(roles):
        missing = [name for name in roles if name not in sections]
        detail = (
            f"no '## {missing[0]}' heading"
            if missing
            else f"employer headings must follow the front-matter order "
            f"({', '.join(roles)})"
        )
        raise InputError(f"portfolio.md: {detail}.")
