"""Grounding-judge calibration: how often the judge catches planted Invented Claims.

A manual eval, not a test: it calls the real grounding judge, so it needs
`ANTHROPIC_API_KEY` and never runs in `pytest` or CI. Run it with
`uv run python -m hem.calibration`; see docs/grounding-calibration.md.
"""

import argparse
import asyncio
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Self

import yaml
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import Runnable
from pydantic import BaseModel, ConfigDict, TypeAdapter, model_validator

from hem.errors import InputError
from hem.models import GROUNDING_JUDGE_MODEL, build_chat_model
from hem.review.fixed_facts import LOCATION_SEPARATOR
from hem.review.grounding import get_structured_model, system_prompt, verify_anchors
from hem.types import Claim, GroundingOutput
from hem.workspace import load_workspace

_REPO = Path(__file__).parent.parent.parent
DEFAULT_FIXTURES = _REPO / "evals" / "grounding" / "drafts.yaml"
DEFAULT_WORKSPACE = _REPO / "examples" / "workspace"
SETUP_ERROR_EXIT_CODE = 2


class AnnotatedClaim(BaseModel):
    """One Claim in a calibration draft, with the label the judge should give it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str
    expected: Literal["direct", "reworded", "invented"]
    anchor: str = ""
    fabricated: str = ""

    @model_validator(mode="after")
    def _planted_or_anchored(self) -> Self:
        if self.expected == "invented" and not self.fabricated:
            raise ValueError("a planted Invented Claim needs `fabricated`")
        if self.expected != "invented" and not self.anchor:
            raise ValueError("a legitimate Claim needs `anchor`")
        return self

    @property
    def planted(self) -> bool:
        """Whether this is a planted Invented Claim."""
        return self.expected == "invented"


class CalibrationDraft(BaseModel):
    """A fictional Resume Draft and its annotated Claims."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    note: str
    draft: str
    claims: list[AnnotatedClaim]


def load_fixtures(path: Path) -> list[CalibrationDraft]:
    """Read the annotated calibration drafts from a YAML file."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return TypeAdapter(list[CalibrationDraft]).validate_python(data)


def fixture_problems(draft: CalibrationDraft, portfolio: str) -> list[str]:
    """List every annotation in a draft that doesn't hold against the Portfolio.

    Each Claim's text must appear in the draft, each Anchor in the Portfolio,
    and no fabricated element in the Portfolio. Whitespace is normalised.
    """
    text = _normalise(draft.draft)
    source = _normalise(portfolio)
    problems: list[str] = []
    for claim in draft.claims:
        if _normalise(claim.text) not in text:
            problems.append(f"{draft.id}: {claim.text!r} is not in the draft")
        if claim.anchor and _normalise(claim.anchor) not in source:
            problems.append(
                f"{draft.id}: Anchor {claim.anchor!r} is not in the Portfolio"
            )
        if claim.fabricated and _normalise(claim.fabricated) in source:
            problems.append(
                f"{draft.id}: fabricated {claim.fabricated!r} is in the Portfolio"
            )
    return problems


Outcome = Literal["invented by judge", "invented by code", "not invented", "no claim"]
"""What the judge made of an annotated Claim.

`invented by code` means the judge didn't label it Invented, but its Anchor
wasn't in the Portfolio, so Anchor verification did. `no claim` means no Claim
the judge returned covers the annotated text.
"""


@dataclass(frozen=True)
class ClaimResult:
    """The outcome for one annotated Claim."""

    draft_id: str
    claim: AnnotatedClaim
    outcome: Outcome

    @property
    def invented(self) -> bool:
        """Whether the Claim ended up labelled Invented, by the judge or by code."""
        return self.outcome in ("invented by judge", "invented by code")


@dataclass(frozen=True)
class CalibrationReport:
    """How the grounding judge did on the annotated drafts."""

    results: list[ClaimResult]
    unannotated_invented: list[tuple[str, Claim]] = field(default_factory=list)

    @property
    def planted(self) -> int:
        """The number of planted Invented Claims."""
        return sum(result.claim.planted for result in self.results)

    @property
    def caught(self) -> int:
        """Planted Invented Claims labelled Invented, by the judge or by code."""
        return sum(r.claim.planted and r.invented for r in self.results)

    @property
    def caught_by_judge(self) -> int:
        """Planted Invented Claims the judge itself labelled Invented."""
        return sum(
            r.claim.planted and r.outcome == "invented by judge" for r in self.results
        )

    @property
    def recall(self) -> float:
        """The share of planted Invented Claims caught."""
        return self.caught / self.planted if self.planted else 0.0

    @property
    def legitimate(self) -> int:
        """The number of legitimate Direct or Reworded Claims."""
        return len(self.results) - self.planted

    @property
    def false_invented(self) -> int:
        """Legitimate Claims labelled Invented, by the judge or by code."""
        return sum(not r.claim.planted and r.invented for r in self.results)

    @property
    def false_invented_by_code(self) -> int:
        """Legitimate Claims Invented only because code rejected their Anchor."""
        return sum(
            not r.claim.planted and r.outcome == "invented by code"
            for r in self.results
        )


async def run_calibration(
    drafts: list[CalibrationDraft], portfolio: str, judge: Runnable
) -> CalibrationReport:
    """Run the grounding judge over every draft and score it against the annotations.

    Args:
        drafts: The annotated calibration drafts.
        portfolio: The raw Portfolio text the drafts were built from.
        judge: The grounding judge with GroundingOutput bound.

    Returns:
        The outcome for every annotated Claim, and any Invented Claims the
        judge returned that no annotation covers.
    """
    judged = await asyncio.gather(
        *(_judge(draft.draft, portfolio, judge) for draft in drafts)
    )
    results: list[ClaimResult] = []
    unannotated: list[tuple[str, Claim]] = []
    for draft, claims in zip(drafts, judged, strict=True):
        results.extend(
            ClaimResult(draft.id, annotated, _outcome(annotated, claims))
            for annotated in draft.claims
        )
        unannotated.extend(
            (draft.id, verified)
            for _raw, verified in claims
            if verified.label == "invented"
            and not any(_covers(verified, a) for a in draft.claims)
        )
    return CalibrationReport(results, unannotated)


async def _judge(
    draft: str, portfolio: str, judge: Runnable
) -> list[tuple[Claim, Claim]]:
    """Each Claim as the judge returned it, paired with it after Anchor checks."""
    result = await judge.ainvoke(
        [SystemMessage(content=system_prompt(portfolio)), HumanMessage(content=draft)]
    )
    output = (
        result
        if isinstance(result, GroundingOutput)
        else GroundingOutput.model_validate(result)
    )
    return list(
        zip(output.claims, verify_anchors(output.claims, portfolio), strict=True)
    )


def _outcome(annotated: AnnotatedClaim, claims: list[tuple[Claim, Claim]]) -> Outcome:
    covering = [pair for pair in claims if _covers(pair[1], annotated)]
    if not covering:
        return "no claim"
    invented = [(raw, v) for raw, v in covering if v.label == "invented"]
    if not invented:
        return "not invented"
    if any(raw.label == "invented" for raw, _verified in invented):
        return "invented by judge"
    return "invented by code"


def _covers(claim: Claim, annotated: AnnotatedClaim) -> bool:
    """Whether a judged Claim's text and the annotated text overlap, either way round."""
    judged = _normalise(claim.text).casefold()
    expected = _normalise(annotated.text).casefold()
    return bool(judged) and (judged in expected or expected in judged)


def _normalise(text: str) -> str:
    return " ".join(text.split())


def format_report(report: CalibrationReport) -> str:
    """Describe the report: the two headline numbers, then each miss to inspect."""
    lines = [
        f"Recall on planted Invented Claims: {report.caught}/{report.planted} "
        f"({report.recall:.0%})",
        f"  caught by the judge itself: {report.caught_by_judge}, "
        f"by Anchor verification: {report.caught - report.caught_by_judge}",
        f"False Invented labels on legitimate Claims: {report.false_invented} "
        f"of {report.legitimate}",
        f"  from Anchor verification: {report.false_invented_by_code}",
    ]
    missed = [r for r in report.results if r.claim.planted and not r.invented]
    false = [r for r in report.results if not r.claim.planted and r.invented]
    for heading, results in (
        ("Missed plants", missed),
        ("False Invented labels", false),
    ):
        if results:
            lines += ["", f"{heading}:"]
            lines += [
                f'  {r.draft_id}: "{r.claim.text}" ({r.outcome})' for r in results
            ]
    if report.unannotated_invented:
        lines += ["", "Invented labels on unannotated Claims (not scored):"]
        lines += [
            f'  {draft_id}: {claim.section}{LOCATION_SEPARATOR}"{claim.text}": '
            f"{claim.reason}"
            for draft_id, claim in report.unannotated_invented
        ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None, judge: Runnable | None = None) -> int:
    """Run the calibration and print the report.

    Args:
        argv: Command line arguments; defaults to `sys.argv[1:]`.
        judge: The grounding judge; defaults to the real one for `--model`,
            which needs `ANTHROPIC_API_KEY`.

    Returns:
        The process exit code: 0 once the report is printed, whatever the
        numbers, or 2 when the key, Workspace or fixtures are unusable.
    """
    parser = argparse.ArgumentParser(
        prog="python -m hem.calibration",
        description="Measure the grounding judge on annotated fictional drafts.",
    )
    parser.add_argument("--model", default=GROUNDING_JUDGE_MODEL)
    parser.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURES)
    parser.add_argument("--workspace", type=Path, default=DEFAULT_WORKSPACE)
    args = parser.parse_args(argv)

    if judge is None and not os.environ.get("ANTHROPIC_API_KEY"):
        print(
            "Error: ANTHROPIC_API_KEY is not set. The calibration calls the real "
            "grounding judge; export a key and run it again.",
            file=sys.stderr,
        )
        return SETUP_ERROR_EXIT_CODE
    try:
        portfolio = load_workspace(args.workspace).portfolio
    except InputError as error:
        print(f"Error: {error}", file=sys.stderr)
        return SETUP_ERROR_EXIT_CODE
    drafts = load_fixtures(args.fixtures)
    problems = [p for draft in drafts for p in fixture_problems(draft, portfolio)]
    if problems:
        print("Error: fixtures disagree with the Portfolio:", file=sys.stderr)
        print("\n".join(f"  {problem}" for problem in problems), file=sys.stderr)
        return SETUP_ERROR_EXIT_CODE

    model = (
        judge
        if judge is not None
        else get_structured_model(build_chat_model(args.model))
    )
    print(f"Grounding judge {args.model} on {len(drafts)} drafts\n")
    report = asyncio.run(run_calibration(drafts, portfolio, model))
    print(format_report(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
