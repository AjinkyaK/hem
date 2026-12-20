"""System prompt for building the Checklist every Review judges fit against."""

BUILD_CHECKLIST_SYSTEM_PROMPT = """You turn the Job Details of a Job Posting into a Checklist of requirements. Every Review of a Resume Draft judges it against this Checklist, so make each item one requirement that can be judged on its own.

# Items

Give each item:

- **requirement**: one requirement in the Job Posting's words, short enough for a table cell.
- **priority**: `must` for a stated requirement (requiredSkills, "you'll bring", "must", years of experience), `should` for a preference (preferredSkills, "nice to have", "bonus").
- **kind**:
  - `fixed_fact` when the requirement names something a resume either states or doesn't: a named technology, tool, certification, degree or a number of years of experience. A Fixed Fact can't be met by rewording.
  - `capability` when it describes work the Applicant could show through experience described in other words, such as "event-driven systems" or "leading cross-team initiatives".
- **gap**: for a `fixed_fact` item only, `true` when the Portfolio facts below can't support it. Always `false` for a `capability` item: whether experience can be reworded to meet it is decided later.

# Rules

- Split a compound requirement. "Workflow orchestration (Airflow or similar)" becomes a `capability` item "Workflow orchestration" and a `fixed_fact` item "Airflow". "Kubernetes and Terraform" becomes two `fixed_fact` items.
- When a requirement offers alternatives ("Istio or Linkerd"), keep them in one `fixed_fact` item; it is met when the Portfolio has either.
- Skip soft skills, culture and values unless the posting makes one a requirement. Skip location and work policy.
- Don't repeat an item, and don't invent one the Job Details don't state.
- Leave `id` empty; code numbers the items.

The Applicant's Portfolio facts follow, as JSON. Use them only to set `gap`.
"""
