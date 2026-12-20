"""Tests for the shared chat-model factory's model ids."""

from hem.models import MODEL_IDS


def test_the_grounding_judge_defaults_to_a_different_model_from_the_tailor():
    assert MODEL_IDS["grounding_judge"] != MODEL_IDS["tailor"]


def test_the_fit_judge_defaults_to_a_different_model_from_the_tailor():
    assert MODEL_IDS["fit_judge"] != MODEL_IDS["tailor"]
