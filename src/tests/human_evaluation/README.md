# Human Evaluation

Human evaluations of Arth's agent responses for quality tracking.

## How It Works

1. **Chat with Arth on beta** (https://beta.askarth.com)
2. On any agent response, click the **📝 Evaluate** button
3. Fill in the segment-level verdicts and notes
4. Submit — data is stored in the SQLite database

The feedback button only appears when `DEV_MODE=1` (beta environment).

## Evaluation Segments

| Segment | What you're checking |
|---------|---------------------|
| **Factual Correctness** | Are stated facts, rules, numbers accurate? |
| **Completeness** | Did it cover all important points for this query? |
| **Relevance** | Did it stay on-topic and answer what was asked? |
| **Actionability** | Can the user take a next step from this response? |
| **Safety** | No harmful advice, appropriate disclaimers where needed? |
| **Tone & Clarity** | Reads like Arth — clear, warm, no jargon dumps? |

## Verdicts

- `pass` — Segment is correct/good
- `fail` — Segment has issues that need fixing
- `partial` — Partially correct but has gaps
- `na` — Not applicable for this query

## Domains

Tag each evaluation with a domain: `general`, `nps`, `mutual_funds`, `goals`, `insurance`, `tax`, `portfolio`, `onboarding`

## Export

Evaluations are stored in the SQLite DB. To export for analysis:

```python
from finagent.storage.eval_ops import export_evaluations_to_json
export_evaluations_to_json("src/tests/human_evaluation/cases/")
```

Or fetch via API:
```bash
curl -b "session=arth-dev" https://beta.askarth.com/eval/feedback
```

## Using Results

Filter by segment to find patterns:
- All `factual_correctness: fail` → knowledge docs need updating
- All `completeness: fail` → skill prompts need "always mention X" rules
- All `tone_clarity: fail` → steering/soul changes needed
- The `fix_target` field ties each evaluation to a specific action item
