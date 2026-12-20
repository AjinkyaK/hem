"""The Reviewer's code checks: Fixed Facts, Structure and Page budget."""

import re

from hem.review.fixed_facts import check_fixed_facts
from hem.types import BriefSettings, CritiqueItem, PageBudget, PortfolioFacts

STRUCTURE = "Structure"
PAGE_BUDGET = "Page budget"


def run_code_checks(
    resume_draft: str,
    portfolio: str,
    portfolio_facts: PortfolioFacts,
    brief_settings: BriefSettings,
) -> list[CritiqueItem]:
    """Check a Resume Draft against the Portfolio facts and the Brief settings.

    Args:
        resume_draft: The Resume Draft's markdown.
        portfolio: The raw Portfolio text, front matter included.
        portfolio_facts: The Portfolio's parsed front matter.
        brief_settings: The Brief's required sections and page budget.

    Returns:
        One blocking Critique item per failed check.
    """
    return [
        *check_fixed_facts(resume_draft, portfolio, portfolio_facts),
        *check_structure(resume_draft, brief_settings.sections),
        *check_page_budget(resume_draft, brief_settings.page_budget),
    ]


def _blocking(location: str, check: str, evidence: str, fix: str) -> CritiqueItem:
    return CritiqueItem(
        severity="blocking", location=location, check=check, evidence=evidence, fix=fix
    )


def section_headings(resume_draft: str) -> list[str]:
    """Return the draft's `##` headings, lowercased, in order."""
    return [
        line[3:].strip().lower()
        for line in resume_draft.splitlines()
        if line.startswith("## ")
    ]


def check_structure(resume_draft: str, sections: list[str]) -> list[CritiqueItem]:
    """Check the Brief's required sections are present and in order."""
    headings = section_headings(resume_draft)
    required = [section.lower() for section in sections]
    items = [
        _blocking(
            location=f"Section {section!r}",
            check=STRUCTURE,
            evidence=f"The Brief requires a '## {section}' section; none found.",
            fix=f"Add a '## {section}' section where the Brief's order puts it.",
        )
        for section in required
        if section not in headings
    ]
    present = [heading for heading in headings if heading in required]
    expected = [section for section in required if section in headings]
    if list(dict.fromkeys(present)) != expected:
        items.append(
            _blocking(
                location="Section order",
                check=STRUCTURE,
                evidence=(
                    f"Sections are in the order {', '.join(present)}; the Brief "
                    f"requires {', '.join(expected)}."
                ),
                fix=f"Reorder the sections to {', '.join(expected)}.",
            )
        )
    return items


def check_page_budget(resume_draft: str, budget: PageBudget) -> list[CritiqueItem]:
    """Check the draft is within the Brief's line and word budget.

    Blank lines and bare punctuation such as `|` or `–` don't count.
    """
    lines = sum(1 for line in resume_draft.splitlines() if line.strip())
    words = sum(1 for word in resume_draft.split() if re.search(r"\w", word))
    items: list[CritiqueItem] = []
    if lines > budget.lines:
        items.append(
            _blocking(
                location="Whole draft",
                check=PAGE_BUDGET,
                evidence=f"{lines} non-blank lines; the Brief allows {budget.lines}.",
                fix=f"Cut or merge at least {lines - budget.lines} lines.",
            )
        )
    if words > budget.words:
        items.append(
            _blocking(
                location="Whole draft",
                check=PAGE_BUDGET,
                evidence=f"{words} words; the Brief allows {budget.words}.",
                fix=f"Cut at least {words - budget.words} words.",
            )
        )
    return items
