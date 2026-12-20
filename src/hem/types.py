"""Domain schemas and type definitions."""

import re
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    PositiveInt,
    model_validator,
)

ExperienceLevel = Literal[
    "entry",
    "mid",
    "senior",
    "staff",
    "principal",
    "executive",
    "unknown",
]


class JobDetails(BaseModel):
    """Structured extraction capturing 14 fields from a Job Posting."""

    model_config = ConfigDict(populate_by_name=True)

    title: str
    company: str
    required_skills: list[str] = Field(alias="requiredSkills")
    preferred_skills: list[str] = Field(alias="preferredSkills")
    responsibilities: list[str]
    experience_level: ExperienceLevel = Field(alias="experienceLevel")
    key_themes: list[str] = Field(alias="keyThemes")
    location_remote_policy: str = Field(alias="locationRemotePolicy")
    industry_domain: str = Field(alias="industryDomain")
    soft_skills: list[str] = Field(alias="softSkills")
    education_certifications: list[str] = Field(alias="educationCertifications")
    company_values_culture: list[str] = Field(alias="companyValuesCulture")
    high_priority_keywords: list[str] = Field(alias="highPriorityKeywords")
    ats_keywords: list[str] = Field(alias="atsKeywords")


class TailorOutput(BaseModel):
    """Structured output for resume tailoring with explicit thinking step."""

    thinking: str
    resume: str


_YEAR_MONTH = re.compile(r"\d{4}-(0[1-9]|1[0-2])")


def _year_month(value: str) -> str:
    if not _YEAR_MONTH.fullmatch(value):
        raise ValueError("expected a YYYY-MM date")
    return value


def _year_month_or_present(value: str) -> str:
    if value != "present" and not _YEAR_MONTH.fullmatch(value):
        raise ValueError("expected a YYYY-MM date or 'present'")
    return value


YearMonth = Annotated[str, AfterValidator(_year_month)]
"""A `YYYY-MM` date, as the Portfolio writes it."""

YearMonthOrPresent = Annotated[str, AfterValidator(_year_month_or_present)]
"""A `YYYY-MM` end date, or `present` for a role held now."""


class _WorkspaceModel(BaseModel):
    """Workspace front matter: unknown keys are errors, so typos get named."""

    model_config = ConfigDict(extra="forbid")


class Link(_WorkspaceModel):
    """A labelled link in the Applicant's contact details."""

    label: str
    url: str


class Contact(_WorkspaceModel):
    """The Applicant's contact details."""

    email: str
    phone: str
    location: str
    links: list[Link] = Field(default_factory=list)


class EmployerRole(_WorkspaceModel):
    """One title held at an employer, with its dates."""

    title: str
    start: YearMonth
    end: YearMonthOrPresent

    @model_validator(mode="after")
    def _starts_by_its_end(self) -> Self:
        # `YYYY-MM` strings sort in date order.
        if self.end != "present" and self.start > self.end:
            raise ValueError(f"start {self.start} is after end {self.end}")
        return self


class Employer(_WorkspaceModel):
    """An employer and the roles held there, newest first."""

    name: str
    location: str
    roles: list[EmployerRole] = Field(min_length=1)

    @model_validator(mode="after")
    def _roles_newest_first(self) -> Self:
        starts = [role.start for role in self.roles]
        if starts != sorted(starts, reverse=True):
            raise ValueError(
                f"roles must be listed newest first (starts: {', '.join(starts)})"
            )
        return self


class Education(_WorkspaceModel):
    """A degree and when it was completed."""

    degree: str
    institution: str
    end: YearMonth


class PortfolioFacts(_WorkspaceModel):
    """The Portfolio's front matter: the Applicant's Fixed Facts."""

    name: str
    contact: Contact
    years_experience: int
    employers: list[Employer]
    education: list[Education]
    skills: dict[str, list[str]]


class PageBudget(_WorkspaceModel):
    """The most lines and words a Resume Draft may use."""

    lines: PositiveInt
    words: PositiveInt


class BriefSettings(_WorkspaceModel):
    """The Brief's front matter: required sections, in order, and the page budget."""

    sections: list[str] = Field(min_length=1)
    page_budget: PageBudget


Severity = Literal["blocking", "minor"]
"""How much a Critique item matters: only blocking items decide the Verdict."""


class CritiqueItem(BaseModel):
    """One located change the Reviewer asks of a Resume Draft."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(
        default="",
        description="Numbered C1, C2, ... when the Verdict is merged.",
    )
    severity: Severity
    location: str
    check: str
    evidence: str
    fix: str

    @classmethod
    def blocking(cls, location: str, check: str, evidence: str, fix: str) -> Self:
        """Build a blocking Critique item."""
        return cls(
            severity="blocking",
            location=location,
            check=check,
            evidence=evidence,
            fix=fix,
        )


LOCATION_SEPARATOR = " \N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK} "
"""Joins the parts of a Critique item's location, after the section name."""


Priority = Literal["must", "should"]
"""How much the Job Posting asks for a Checklist item."""

ChecklistKind = Literal["capability", "fixed_fact"]
"""Whether a Checklist item can be met by rewording (capability) or not."""

FitResult = Literal["met_directly", "met_by_rewording", "not_met"]
"""The fit judge's call on one Checklist item."""


class ChecklistItem(BaseModel):
    """One requirement of the Job Posting, judged on its own at every Review."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(default="", description="Numbered R1, R2, ... by code.")
    requirement: str = Field(description="One requirement, never a compound one.")
    priority: Priority
    kind: ChecklistKind
    gap: bool = Field(
        default=False,
        description=(
            "For a fixed_fact item only: true when the Portfolio facts can't "
            "support it."
        ),
    )


class Checklist(BaseModel):
    """The fixed list of requirements every Review judges a Resume Draft against."""

    model_config = ConfigDict(frozen=True)

    items: list[ChecklistItem]


class ItemJudgment(BaseModel):
    """The fit judge's call on one Checklist item, with its reason."""

    id: str
    result: FitResult
    reason: str


class FitJudgment(BaseModel):
    """Structured output of the fit judge: one call per Checklist item."""

    results: list[ItemJudgment]


class ChecklistResult(BaseModel):
    """A Checklist item and how the Resume Draft under Review meets it."""

    model_config = ConfigDict(frozen=True)

    item: ChecklistItem
    result: FitResult

    @property
    def met(self) -> bool:
        """Whether the Resume Draft meets the item, directly or by rewording."""
        return self.result != "not_met"

    @property
    def gap(self) -> bool:
        """Whether the item is a Gap: pre-marked as one, and not met after all."""
        return self.item.gap and not self.met


class Verdict(BaseModel):
    """The outcome of one Review: a pass, or a Critique."""

    model_config = ConfigDict(frozen=True)

    revision: int
    critique: list[CritiqueItem]
    checklist: list[ChecklistResult] = Field(default_factory=list)

    @property
    def passed(self) -> bool:
        """Whether the Resume Draft passed: no blocking Critique item."""
        return not any(item.severity == "blocking" for item in self.critique)

    def met_count(self, priority: Priority) -> int:
        """Count the Checklist items of one priority the Resume Draft meets."""
        return sum(
            result.met and result.item.priority == priority for result in self.checklist
        )


ClaimLabel = Literal["direct", "reworded", "invented"]
"""How a Claim stands against the Portfolio."""

RewordingRating = Literal["sound", "stretch"]
"""Whether a Reworded Claim stays within what its Anchor supports."""


class Claim(BaseModel):
    """One Claim in a Resume Draft, labelled against the Portfolio."""

    model_config = ConfigDict(frozen=True)

    section: str = Field(description="The draft section the Claim sits in.")
    text: str = Field(description="The Claim, quoted word for word from the draft.")
    label: ClaimLabel
    anchor: str = Field(
        description="The Portfolio quote the Claim rests on, word for word; "
        "empty when there is none."
    )
    reason: str = Field(
        default="",
        description="For a Reworded or Invented Claim, one line on why.",
    )
    rating: RewordingRating | None = Field(
        default=None, description="For a Reworded Claim only."
    )


class GroundingOutput(BaseModel):
    """Structured output of the grounding judge: every Claim in the draft."""

    claims: list[Claim]


class ReviewedDraft(BaseModel):
    """One Revision's Resume Draft and what its Review found, kept to pick the best."""

    model_config = ConfigDict(frozen=True)

    resume_draft: str
    verdict: Verdict
    claims: list[Claim]
