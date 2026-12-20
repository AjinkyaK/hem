# Coding Standards

Ruff and pyright (configured in `pyproject.toml`) enforce formatting, imports, Google-style docstrings, and types. This file holds the conventions they can't check.

Some existing code predates a rule here; each gap is tracked as a GitHub issue. Follow the rule, even where the surrounding code doesn't yet.

## Naming

- Name things with [`GLOSSARY.md`](GLOSSARY.md) terms: snake_case in code (`resume_draft`, `job_details`), Capitalized in prose (docstrings, prompts, user-facing messages: "Resume Draft", "Job Details").
- One name per node, shared across the node function, its module `nodes/<node>.py`, its graph node id, and its prompt module `prompts/<node>.py`.
- One name per Review stage that calls a model, shared across its module `review/<stage>.py`, its prompt module `prompts/<stage>.py` and its model role (`grounding_judge`, `fit_judge`).

## Nodes

A node has this shape:

```python
async def tailor_resume(
    state: AgentState,
    _config: RunnableConfig | None = None,
    model: Runnable | None = None,
) -> AgentState:
    """Generate the Resume Draft from the Portfolio and Job Details."""
    portfolio = state.get("portfolio", "")
    if not portfolio or not portfolio.strip():
        raise ValueError("tailor_resume: portfolio is empty")

    structured_model = model if model is not None else get_structured_model()
    ...
    return {"resume_draft": resume_text, "revision": state.get("revision", 0) + 1}
```

- **Guards first.** Read each required field with `state.get(...)` and validate it before any model call or side effect. Raise `ValueError("<node>: <field> is empty")` for a blank string and `ValueError("<node>: <field> is null")` for a missing value.
- **Seams.** Every collaborator a node calls (for example a chat model) is a keyword parameter with a type annotation and a `None` default, resolved as `dep if dep is not None else <default>`. Tests replace collaborators through these seams.
- **Partial update.** Annotate the return as `AgentState` and return only the keys the node changes.
- **Pure generators.** LLM nodes (`extract_job_details`, `tailor_resume`) only transform state. Disk writes happen only in `write_out`, the last node of a run.

## Models and schemas

- Construct `ChatAnthropic` in one shared factory (`models.py`), and define each role's model id once there. The graph factory passes each node its role's chat model. Bind a schema with `structured_model(role, schema, chat_model)` and call it with `ainvoke_structured(...)`, both in `models.py`, so each role's defaults (model id, thinking, structured-output method) are read from one place.
- Structured-output schemas are pydantic models in `types.py`. Fields are snake_case in Python, with camelCase `Field(alias=...)` for the LLM and `populate_by_name=True`.
- System prompts are `<NODE>_SYSTEM_PROMPT` string constants in `prompts/<node>.py`, or `<STAGE>_SYSTEM_PROMPT` in `prompts/<stage>.py` for a Review stage. The node or stage builds the `HumanMessage`.

## State

`AgentState` in `state.py` is the graph's only state. It is `total=False`, so read every key with `.get()`.

## Comments

Write a comment only for a reason the code can't show: a library gotcha, a behaviour you must keep, a non-obvious constraint. The API-key comment above the `ChatAnthropic` call is the model to follow.

## Tests

- Test new behaviour through the run entry point (`run_tailor` in `run.py`), in `tests/test_run.py`: copy `examples/workspace/` into `tmp_path`, pass the Job Posting as pasted text, inject a scripted fake model per role (`tests/fakes.py`), and assert the run outcome and the files written. Never assert which node ran, the state's shape or prompt text.
  - Exception: where the spec mandates which inputs reach a model, or where they sit (the judges never see the Brief, the Portfolio and Brief sit verbatim in the tailor's system prompt), a test may assert that an input reaches or stays out of a model's messages. It never asserts the prompt's own wording.
- Test the CLI only for flag parsing and the outcome to exit-code mapping, with the run function replaced.
- One file per module, `tests/test_<module>.py`, of plain `test_<behaviour>` functions whose names read as a sentence.
- Build `JobDetails` from the `base_job_details` fixture in `tests/conftest.py`.
- Pass `AsyncMock` / `MagicMock` collaborators through the node's seams. In a guard test, also assert the model was never awaited (`await_count == 0`).
- Assert a node's whole return with `==` (`assert result == {"resume_draft": ..., "revision": 2}`), which also proves it is a partial update.
- A test that deliberately passes invalid input to check validation may silence that one line with `# pyright: ignore[<rule>]`, naming the rule. That is the only place a suppression is allowed.
