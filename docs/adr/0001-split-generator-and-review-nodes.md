# 1. Split Generator Nodes from Shared Review Node

**Status: Superseded.** Hem now runs autonomously (spec #42): Human Review, the `human_review` and `revise_resume` nodes and the `interrupt()` call are gone, so no node is re-run on resume. The part that survives is that LLM nodes stay pure transformations of state; disk writes happen only in the `write_out` node (see `CODING_STANDARDS.md`).

In LangGraph, resuming execution from an `interrupt()` re-executes the node containing the interrupt from the beginning. Placing the interrupt inside generator nodes (`tailor_resume`, `revise_resume`) caused the LLM call to fire twice per Human Review cycle. We decided to separate draft generation from Human Review by introducing a single, idempotent `human_review` node that handles disk writes and the `interrupt()` call, ensuring LLM calls fire exactly once and draft generation remains a pure transformation.

