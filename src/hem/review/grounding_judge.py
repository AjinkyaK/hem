"""The grounding judge: label each Claim against the Portfolio, then verify its Anchor."""

from collections.abc import Iterable

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import Runnable

from hem.models import ainvoke_structured, structured_model
from hem.prompts.grounding_judge import GROUNDING_JUDGE_SYSTEM_PROMPT
from hem.text import normalise_whitespace
from hem.types import LOCATION_SEPARATOR, Claim, CritiqueItem, GroundingOutput

INVENTED_CLAIM = "Invented Claim"
STRETCH = "Stretch"
_GROUNDING_FIX = (
    "Soften it to what the Portfolio supports, move it to the role its Anchor "
    "comes from, or remove it."
)


def get_structured_model(chat_model: BaseChatModel | None = None) -> Runnable:
    """Bind the GroundingOutput schema to the grounding judge's chat model."""
    return structured_model("grounding_judge", GroundingOutput, chat_model)


def system_prompt(portfolio: str) -> str:
    """Append the Portfolio, word for word, to the auditor instructions."""
    closing = "" if portfolio.endswith("\n") else "\n"
    return f"{GROUNDING_JUDGE_SYSTEM_PROMPT}\n<portfolio>\n{portfolio}{closing}</portfolio>"


async def judge_grounding(
    resume_draft: str, portfolio: str, model: Runnable
) -> list[Claim]:
    """Label every Claim in the draft against the Portfolio, Anchors verified.

    The judge gets a fresh context holding only the Portfolio and the draft,
    never the Job Details or the Brief.

    Args:
        resume_draft: The Resume Draft's markdown.
        portfolio: The raw Portfolio text.
        model: The grounding judge with GroundingOutput bound.

    Returns:
        The draft's Claims, any whose Anchor is missing from the Portfolio
        relabelled Invented.
    """
    output = await ainvoke_structured(
        model,
        [
            SystemMessage(content=system_prompt(portfolio)),
            HumanMessage(content=resume_draft),
        ],
        GroundingOutput,
    )
    return verify_anchors(output.claims, portfolio)


def verify_anchors(claims: Iterable[Claim], portfolio: str) -> list[Claim]:
    """Relabel Invented every Claim whose Anchor isn't word for word in the Portfolio.

    Whitespace is normalised on both sides; nothing else is.
    """
    source = normalise_whitespace(portfolio)
    verified: list[Claim] = []
    for claim in claims:
        anchor = normalise_whitespace(claim.anchor)
        if claim.label != "invented" and (not anchor or anchor not in source):
            reason = (
                f'Its Anchor "{claim.anchor}" does not appear word for word '
                "in the Portfolio."
                if anchor
                else "It has no Anchor in the Portfolio."
            )
            claim = claim.model_copy(
                update={"label": "invented", "reason": reason, "rating": None}
            )
        verified.append(claim)
    return verified


def is_grounded(claims: Iterable[Claim]) -> bool:
    """Whether a Resume Draft is grounded: none of its Claims is Invented."""
    return not any(claim.label == "invented" for claim in claims)


def is_stretch(claim: Claim) -> bool:
    """Whether a Claim is a Stretch. An unrated Reworded Claim counts as one."""
    return claim.label == "reworded" and claim.rating != "sound"


def grounding_critique(claims: Iterable[Claim]) -> list[CritiqueItem]:
    """Turn Claims into Critique items: Invented is blocking, a Stretch minor."""
    items: list[CritiqueItem] = []
    for claim in claims:
        location = f'{claim.section}{LOCATION_SEPARATOR}"{claim.text}"'
        if claim.label == "invented":
            items.append(
                CritiqueItem(
                    severity="blocking",
                    location=location,
                    check=INVENTED_CLAIM,
                    evidence=claim.reason or "No Anchor in the Portfolio supports it.",
                    fix=_GROUNDING_FIX,
                )
            )
        elif is_stretch(claim):
            items.append(
                CritiqueItem(
                    severity="minor",
                    location=location,
                    check=STRETCH,
                    evidence=f'Anchor: "{claim.anchor}". {claim.reason}'.strip(),
                    fix="Soften it to what its Anchor supports.",
                )
            )
    return items
