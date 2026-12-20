# Hem

A LangGraph-based workflow that tailors a Resume Draft from an Applicant's Portfolio to a Job Posting, with no input needed once it starts. Domain terms are defined in [`GLOSSARY.md`](GLOSSARY.md).

## Usage

```bash
hem tailor <job> [--workspace PATH] [--revisions N] [--poor-fit-threshold F] [--name NAME]
```

`<job>` is a Job Posting URL, a path to a text file, or the pasted posting. The Workspace (default: the current directory) holds your `portfolio.md` and `brief.md`; copy [`examples/workspace/`](examples/workspace/) as a starter. Hem validates both before calling any model: the Portfolio's YAML front matter (your Fixed Facts), its `## <Employer>` / `### <Project> (<Role title>)` headings, and the Brief's `sections` and `page_budget`. Hem writes `resume.md`, `job-posting.md` and `review.md` into `resumes/<company>/<title>/` in the Workspace, replacing that folder on a rerun. `--name` adds a suffix to the folder name, so two postings with the same company and title don't overwrite each other.

Every Resume Draft gets a Review. On a Critique, Hem writes the next Revision automatically, until a draft passes, the revision cap is reached (Revision 1 plus at most `--revisions` further Revisions, default 3), or two Reviews in a row find the same blocking items (a stall). The run ends with the Verdict, the Revisions used, the stop reason (`passed`, `cap` or `stall`) and the output folder. `resume.md` is the best Revision, not the last: grounded first, then the most "must" and "should" Checklist items met, then the later Revision. `review.md` opens with a header table naming that Revision and lists its remaining Critique items; a `resume.md` that did not pass starts with a status banner.

Each Review also judges fit against a Checklist built once from the Job Details: single requirements, each "must" or "should". A Gap (a requirement the Portfolio facts can't support) never fails a draft, but every other "must" item has to be met. When Gaps cover more than `--poor-fit-threshold` of the "must" items (default 0.5), the run is a poor fit: it still tailors, and reports it in the summary, a `resume.md` banner and the Fit row of `review.md`, which also lists the Gaps and the Checklist results.

Exit codes: `0` when a Resume Draft was written (passed or not), `2` for input or usage errors (a missing or invalid Portfolio or Brief, an unreachable Job Posting URL).

## Architecture

- **run entry point** (`run.py`): reads the job input, loads the Workspace, runs the graph in one streaming call, and returns the run outcome (status, Revisions used, stop reason, output folder, exit code). The CLI (`cli.py`) is a thin argparse wrapper around it.
- **Workspace loader** (`workspace.py`): reads `portfolio.md` and `brief.md`, splits each into YAML front matter and a markdown body, and validates them against the pydantic models in `types.py`. Errors name the file and the bad key, heading or date.
- **graph factory** (`graph.py`): `build_graph(models)` builds the graph from a role -> chat model mapping (roles `extract`, `checklist`, `tailor`, `grounding_judge` and `fit_judge`, defaults in `models.py`). The module-level `graph` that `langgraph.json` and LangGraph Studio load uses the default models. There is no checkpointer.
- **parse_job_posting**: Detects whether the input is a URL or raw text; fetches and extracts clean article text using `httpx` and `trafilatura`.
- **extract_job_details**: Uses Claude structured output (`pydantic` v2 `JobDetails`) to extract Job Details from the Job Posting.
- **build_checklist**: Builds the Checklist once per run from the Job Details, splitting compound requirements. Code pre-marks Fixed Fact items as Gaps where it can (years of experience, named technologies); the `checklist` role's model decides the rest.
- **tailor_resume**: Tailoring: turns the Portfolio, Brief and Job Details into the Resume Draft, and writes every later Revision. Its system prompt holds only method and truth rules, followed by the Portfolio and Brief word for word in `<portfolio>` / `<brief>` blocks. On a Revision, the user message also carries the previous draft and its full Critique.
- **review_resume**: Review: runs the Reviewer's stages over the latest Resume Draft and merges their Critique items into one Verdict. Today that is the code checks in `review/` (Fixed Facts, Structure, Page budget) and the fit judge (`review/fit_judge.py`), which marks each Checklist item met directly, met by rewording, or not met, from the Checklist, draft and Portfolio only. A pure-code conditional edge then routes back to `tailor_resume` on a Critique with Revisions left, or on to `write_out`.
- **write_out**: The only node that writes to disk: writes the output folder in the Workspace.

## Development

### Setup

```bash
uv sync
uv run pre-commit install
```

`uv sync` doesn't install the git hook, so run `uv run pre-commit install` once per clone (worktrees share it). The hook is check-only: it never rewrites files.

### Checks

| Command | Pre-commit hook? | CI? |
|---|---|---|
| `uv run ruff check` | Yes, on staged Python files | Yes |
| `uv run ruff format --check` | Yes, on staged Python files | Yes |
| `uv run pyright` | Yes, on the whole project | Yes |
| `uv run pytest` | No | Yes |

Tests run only in CI, to keep the hook under 3s.

### Run everything locally

```bash
uv run pre-commit run --all-files
uv run pytest
```

### Grounding-judge calibration

A manual eval of the grounding judge against annotated fictional drafts. It needs `ANTHROPIC_API_KEY` and never runs in `pytest` or CI:

```bash
uv run python -m hem.calibration
```

See [`docs/grounding-calibration.md`](docs/grounding-calibration.md) for what it reports and how to read it.

### Fix

```bash
uv run ruff check --fix && uv run ruff format
```

### CI

The `ci` GitHub Actions job runs all four checks (`ruff check`, `ruff format --check`, `pyright`, `pytest`) on every PR and every push to `main`, and it is the required status check.

### Merging to main

Changes reach `main` only through a pull request, which is squash-merged once `ci` passes. Nobody pushes to `main` directly, agents included. The repository ruleset `main` enforces this with no bypass for anyone: it requires a PR and a green `ci` check, allows squash merges only, keeps history linear, and blocks force-pushes and deletion of `main`.

The ruleset is recorded in [`.github/rulesets/main.json`](.github/rulesets/main.json). GitHub doesn't sync this file, so edits made to the ruleset in the UI make it stale.

**Emergency fix.** If a fix must land on `main` without a PR, an admin disables the ruleset, pushes the fix, then re-enables it straight away:

```bash
# Look up the ruleset's id
RULESET_ID=$(gh api repos/AjinkyaK/hem/rulesets --jq '.[] | select(.name == "main") | .id')

# Disable it
gh api --method PUT "repos/AjinkyaK/hem/rulesets/$RULESET_ID" -f enforcement=disabled

# Push the fix
git push origin main

# Re-enable it
gh api --method PUT "repos/AjinkyaK/hem/rulesets/$RULESET_ID" -f enforcement=active
```
