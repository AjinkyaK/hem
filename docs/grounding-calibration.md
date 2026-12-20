# Grounding-judge calibration

A manual eval that measures how far to trust the grounding judge. It runs the real judge over about 10 fictional Resume Drafts with planted Invented Claims and legitimate Reworded Claims, then reports:

- **recall on planted Invented Claims**: how many plants ended up labelled Invented;
- **false Invented labels on legitimate Claims**: how many Direct or Reworded Claims ended up labelled Invented.

Each number is split into what the judge labelled itself and what Anchor verification downgraded afterwards (an Anchor not found word for word in the Portfolio). The pass bar is the driving dev's call.

## Run it

It calls the Anthropic API, so it needs a key. It is not part of `uv run pytest` or CI.

```bash
ANTHROPIC_API_KEY=sk-ant-... uv run python -m hem.calibration
```

Options:

- `--model <id>`: the judge's model (default `GROUNDING_JUDGE_MODEL` in `src/hem/models.py`).
- `--fixtures <path>`: the annotated drafts (default `evals/grounding/drafts.yaml`).
- `--workspace <path>`: the Workspace whose Portfolio the drafts come from (default `examples/workspace`).

It exits 2 without a key, or when the fixtures disagree with the Portfolio, and 0 once it has printed the report, whatever the numbers. Record the results (model, recall, false Invented count, and anything listed as missed) on the calibration issue.

## How it scores

An annotated Claim counts as labelled Invented when some Claim the judge returns overlaps its text (either quote contains the other, ignoring case and whitespace) and is Invented. A plant the judge returns no Claim for counts as missed. Invented labels on Claims no annotation covers, such as the header, are listed but not scored.

## The fixtures

`evals/grounding/drafts.yaml` holds the drafts, built only from the example Portfolio's fictional data. A planted Invented Claim names its `fabricated` element (a swapped tool such as Airflow, a changed Fixed Fact, an inflated number). A legitimate Claim names its `anchor`, word for word from the Portfolio. `tests/test_calibration.py` checks every annotation against `examples/workspace/portfolio.md` and runs the scoring with a fake judge, so CI catches fixture rot without a key. Edit the Portfolio and the fixtures together.
