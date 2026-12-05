# Credits for the agent layer (A2)

Everything below was rebuilt from an idea after a static read of the source. No code was copied from these repositories; where a structure is borrowed, the file and lines are named.

| What in Vide/Plein | Idea from | Source file and lines |
|---|---|---|
| `agent.propose`: when the validator rejects the model's answer, one more call with that answer and the exact rejection text, traced as `llm.chat.retry` | Nerve: the server validates a model-written query plan and returns the violations as text to the caller | shrikantwagh/nerve-iot-telemetry, `backend/api/nerve/ai/query_POST.xs:497-634` (validation, violations list) and `:765-843` (only the validated plan reaches execution) |
| `planner.assign_trucks`: the "leave by" time is the latest departure that still reaches every receiver before its forecast empty time | Grid Green: best contiguous window over a forecast curve | datahacks-2026/grid-green, `backend/app/services/forecaster.py:177-203` (`find_clean_window`) |
| `evaluate.run_cases`: three arms (no moves, greedy, LLM) replayed on one recorded tape, so only the plan differs | GreenWave: a fixed controller and an adaptive one stepping on the same spawned traffic and the same clock | rohanjain1648/GreenWave, `apps/api/manager.py:36-84,129-168` |
| `evaluate.summarize` and `results/agent_eval.parquet`: paired per-case differences plus a per-case row for an inspector | BrowserDelta: one evaluation per context mode on the same steps, then a paired comparison report | jaykbpark/browser-use-compaction-co, `backend/browserdelta/eval/runner.py:34-152` |
| `evaluate.log_langfuse`: one record per case with arm, prediction and outcome scores | SubStrata (StrataLearn in REUSE.md): per-item evaluation record with prediction, actual and score | shivanshb828/daytona-hack, `classifier.py:337-418` |

Own code, no outside source: the truck assignment search and its objective (minutes late against forecast empty time, then road distance), the network-wide replay counts in `simulate.replay`, the bootstrap over origins, and the Langfuse dataset and experiment layout (written against the installed langfuse 5.3.0 package source).

The rest of the agent, approval and tracing structure predates this work and is credited in `NOTICE.md` (guillaumevele/ahead-of-time-demo, MIT).
