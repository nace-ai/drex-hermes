---
name: drex-decide
description: When and how to call the drex_decide tool for calibrated yes/no, pick-one and score decisions.
---

# drex_decide

Use `drex_decide` when a step depends on a judgement you would otherwise make by feel:
triage, routing, "is this safe to retry", "how bad is this". Drex returns numbers, so you
can branch on them instead of on your own prose.

Put what you know in `state` (full text, do not shorten it). Ask one or more questions in
`questions`, each with an id of your choice. You can mix types in one call.

| Type | Use it for | You send | You get back |
|---|---|---|---|
| `noul` | A yes/no question | `instructions` | `noul`: probability of yes, 0 to 1 |
| `choice` | Pick exactly one option | `instructions`, `criteria`: object of option name to what it means | `choice`: the option, plus `probabilities` per option |
| `score` | Rate on an ordered scale | `instructions`, `criteria`: array of levels, lowest first | `score`: a number from 0 to the last level index, plus `legend` |

Example:

```json
{
  "state": "The deploy failed on the migration step with a timeout.",
  "questions": {
    "next": {
      "type": "choice",
      "instructions": "What should the agent do next?",
      "criteria": {"retry": "Retry the migration", "rollback": "Roll back the deploy", "escalate": "Ask a human"}
    }
  }
}
```

Reading the result: `confidence` says how sure Drex is. When it is low (a choice with
close `probabilities`, a `noul` near 0.5), say so and ask the user or gather more facts
before acting. Report the numbers you used. If the tool returns an `error`, fix the input
if the message names a path, otherwise carry on without Drex and say you did.
