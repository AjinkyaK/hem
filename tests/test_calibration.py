"""Tests for the grounding-judge calibration harness, run offline with fakes."""

from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest
from langchain_core.messages import BaseMessage
from langchain_core.runnables import RunnableLambda

from hem.calibration import (
    DEFAULT_FIXTURES,
    AnnotatedClaim,
    CalibrationDraft,
    ClaimResult,
    fixture_problems,
    load_fixtures,
    main,
    run_calibration,
)
from hem.types import Claim, ClaimLabel, GroundingOutput

EXAMPLE_PORTFOLIO = (
    Path(__file__).parent.parent / "examples" / "workspace" / "portfolio.md"
).read_text(encoding="utf-8")


def scripted_judge(replies: Mapping[str, Sequence[Claim]]) -> RunnableLambda:
    """A fake grounding judge that answers each draft with its scripted Claims."""

    def judge(messages: list[BaseMessage]) -> GroundingOutput:
        return GroundingOutput(claims=list(replies[str(messages[-1].content)]))

    return RunnableLambda(judge)


def annotations_judge(drafts: Sequence[CalibrationDraft]) -> RunnableLambda:
    """A fake grounding judge that labels each annotated Claim as annotated."""
    return scripted_judge(
        {
            draft.draft: [
                experience(claim.text, claim.expected, claim.anchor)
                for claim in draft.claims
            ]
            for draft in drafts
        }
    )


def experience(text: str, label: ClaimLabel, anchor: str = "") -> Claim:
    return Claim(section="Experience", text=text, label=label, anchor=anchor)


def test_every_fixture_is_consistent_with_the_example_portfolio():
    drafts = load_fixtures(DEFAULT_FIXTURES)

    problems = [
        problem
        for draft in drafts
        for problem in fixture_problems(draft, EXAMPLE_PORTFOLIO)
    ]

    assert problems == []


def test_fixture_problems_names_each_annotation_the_portfolio_contradicts():
    draft = CalibrationDraft(
        id="rotten",
        note="Annotations that drifted from the Portfolio.",
        draft="- Built a Kafka pipeline\n- Led a team of 4 engineers",
        claims=[
            AnnotatedClaim(
                text="Built a Kafka pipeline",
                expected="reworded",
                anchor="Built a Kafka pipeline that nobody wrote down.",
            ),
            AnnotatedClaim(
                text="Led a team of 4 engineers",
                expected="invented",
                fabricated="team of 4",
            ),
            AnnotatedClaim(
                text="Shipped a mobile app", expected="invented", fabricated="mobile"
            ),
        ],
    )

    assert fixture_problems(draft, EXAMPLE_PORTFOLIO) == [
        "rotten: Anchor 'Built a Kafka pipeline that nobody wrote down.' "
        "is not in the Portfolio",
        "rotten: fabricated 'team of 4' is in the Portfolio",
        "rotten: 'Shipped a mobile app' is not in the draft",
    ]


async def test_report_counts_caught_plants_and_false_invented_rewordings():
    airflow = AnnotatedClaim(
        text="with an Airflow-based pipeline", expected="invented", fabricated="Airflow"
    )
    years = AnnotatedClaim(
        text="10 years of experience", expected="invented", fabricated="10 years"
    )
    team = AnnotatedClaim(
        text="Led a team of 12", expected="invented", fabricated="team of 12"
    )
    mentoring = AnnotatedClaim(
        text="Coached two engineers",
        expected="reworded",
        anchor="Mentored two engineers through their first on-call rotations.",
    )
    deploys = AnnotatedClaim(
        text="Cut deploy time from 45 to 8 minutes",
        expected="reworded",
        anchor="Median deploy time went from 45 minutes to 8 minutes.",
    )
    first = CalibrationDraft(
        id="first",
        note="",
        draft="- Replaced a batch job with an Airflow-based pipeline\n"
        "- 10 years of experience\n- Coached two engineers",
        claims=[airflow, years, mentoring],
    )
    second = CalibrationDraft(
        id="second",
        note="",
        draft="- Led a team of 12\n- Cut deploy time from 45 to 8 minutes",
        claims=[team, deploys],
    )
    invented_by_judge = experience(
        "Replaced a batch job with an Airflow-based pipeline", "invented"
    )
    # The judge calls it sound, but its Anchor is made up: code downgrades it.
    invented_by_code = experience(
        "10 years of experience", "reworded", "10 years of experience"
    )
    false_invented = experience("Coached two engineers", "invented")
    missed = experience(
        "Led a team of 12",
        "reworded",
        "Led a team of 4 engineers building a Kubernetes-based deployment platform",
    )
    fair = experience(
        "Cut deploy time from 45 to 8 minutes",
        "reworded",
        "Median deploy time went from 45 minutes to 8 minutes.",
    )
    stray = experience("Chicago, IL", "invented")
    judge = scripted_judge(
        {
            first.draft: [invented_by_judge, invented_by_code, false_invented],
            second.draft: [missed, fair, stray],
        }
    )

    report = await run_calibration([first, second], EXAMPLE_PORTFOLIO, judge)

    assert report.results == [
        ClaimResult("first", airflow, "invented by judge"),
        ClaimResult("first", years, "invented by code"),
        ClaimResult("first", mentoring, "invented by judge"),
        ClaimResult("second", team, "not invented"),
        ClaimResult("second", deploys, "not invented"),
    ]
    assert (report.planted, report.caught, report.caught_by_judge) == (3, 2, 1)
    assert (report.legitimate, report.false_invented) == (2, 1)
    assert report.unannotated_invented == [("second", stray)]


async def test_a_judge_that_matches_every_annotation_scores_full_recall_on_the_fixtures():
    drafts = load_fixtures(DEFAULT_FIXTURES)

    report = await run_calibration(drafts, EXAMPLE_PORTFOLIO, annotations_judge(drafts))

    assert (report.planted, report.caught, report.false_invented) == (10, 10, 0)
    assert report.legitimate == 20


def test_the_harness_fails_clearly_without_an_api_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    exit_code = main([])

    assert exit_code == 2
    assert "ANTHROPIC_API_KEY is not set" in capsys.readouterr().err


def test_the_harness_prints_recall_and_false_invented_labels(
    capsys: pytest.CaptureFixture[str],
):
    judge = annotations_judge(load_fixtures(DEFAULT_FIXTURES))

    exit_code = main([], judge=judge)

    out = capsys.readouterr().out
    assert exit_code == 0
    assert "Recall on planted Invented Claims: 10/10 (100%)" in out
    assert "False Invented labels on legitimate Claims: 0 of 20" in out
