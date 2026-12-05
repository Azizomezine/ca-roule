# Build check: Streamlit app vs wireframe, 1280x800

Run on 2026-12-05, 11:03 to 11:16 Paris, Streamlit 1.68.0, `uv run streamlit run app.py
--server.headless true --server.port 8599`, driven with agent-browser at 1280x800.
Reference: `design/screens/1280/<name>.png`. Build: `design/build-screens/1280/<name>.png`.

Failure states (timeout, HTTP error, trace refused, retry timeout, rejected twice, retried, no
legal moves, Langfuse off, greedy fallback) ran through a fault wrapper (scratchpad, not
committed) that served the same `app.py` with a fake LLM, a fake Langfuse client and a scratch
chDB, on port 8598. So those runs never reached OpenAI, Langfuse or the real action log.

## Real runs (port 8599)

| Plan | Event path | Langfuse trace id |
|---|---|---|
| 5fea2a22 | proposed (6 moves, 24 bikes) > approved by Camille > dry run | 256e05f44a237aebfdc773e3f2add34a |
| 4a99f797 | proposed > rejected, reason typed as "approve 4a99f797" | 48b11317a455c7af441c70d6cac0ce0c |
| 9f1e1435 | proposed > approved > dry run (after the layout fix) | c82959ee65d4bff46745f6ec09390cc5 |

Three real gpt-4.1 calls in all. `evaluate.readback` for 10:03 to 10:09 UTC found 3
`velib-rebalance` traces, 3 `llm.chat` generations and 3 `human_decision` scores.

## Per state

| State | Verdict | Notes |
|---|---|---|
| replay-0700 | matches | Control row, headline "30 stations flagged at 07:00. 0 of 30 so far", map, top-30 table, band chart |
| replay-0730 | matches | Same layout; hits so far from `first_zero <= step` |
| replay-0800 | matches | "22 of 30 ... by 08:00. 61 ran out in the scored cohort"; fewest bikes 12, last week 10, random 1; Review button |
| replay-other-moment | matches | Fri 4 Dec 07:00 at step 4: 12 of 30, 23 ran out (equals `backtest.json` per_origin) |
| plan-empty | matches | Review opened Plan for Mon 30 Nov 07:00 with no proposal, 75 legal moves |
| plan-proposed | matches | Header, attempt row, trace link, truck lines, rationale, decision. Decision row starts near y=660, not y=520 |
| plan-approved | matches | Header, receipt, what-if and log share one id; 450 to 15 at 12 stations; 9,045 no action, 8,610 this plan; best-case line ends above y=800. Truck lines and rationale leave the card after a decision so this fits |
| plan-human-rejected | matches | Red receipt quotes the reason "approve 4a99f797"; log says `rejected`, no approval |
| plan-retried | matches | Rejected attempt 1 row stays above the passing attempt 2 |
| plan-rejected-twice | matches | Both reasons, "Rejected twice; counted as no moves", Ask again, greedy button on the same moment |
| plan-greedy-fallback | matches | Own id, "by greedy rule, no model", label "gpt-4.1 plan {id} rejected twice; showing the greedy rule's plan", Code only row, no trace |
| plan-timeout | matches | "Attempt 1: no answer from OpenAI within 120 s (no HTTP status)", no Approve, no trace link |
| plan-retry-timeout | matches | Attempt 1 with its reason, then "Attempt 2: no answer (timeout after 120 s)"; never "not called" |
| plan-http-error | matches | "Attempt 1: OpenAI responded HTTP 429" |
| plan-tracing-error | matches | "Langfuse is configured but refused this run's trace; the model was not called. Not a model failure." |
| plan-no-moves | matches | Header and body say 0 legal moves; model not called, nothing logged |
| plan-langfuse-off | matches | Ask disabled, "Langfuse is off: planning is disabled so every plan has a trace.", button to Evaluation |
| eval | matches | 446 of 840, 53% vs 40%; pass-line box (+13.1, CI 8.0 to 18.2; 0.783, CI 0.727 to 0.846), agent verdict (+47.1, CI 12.9 to 85.7; -20.9, CI -35.4 to -8.0; 4 of 28 invalid) and moment summary (9,045 / 8,520 / 8,610) all above y=800 when opened from the receipt |
| eval-case-invalid | matches | Fri 4 Dec 07:00 inspector: "Mûriers - Père Lachaise would give more than its 7 spare bikes", then "Place de Passy is served twice"; read-only |
| live | matches | Recorded 05:04 example on its own button, tagged "recorded example, not live": 0 and 0 new flags; 26 empty, 29 full, 16 dock fault |
| live-now (no reference) | built | Real refresh at 11:05: GBFS snapshot, window 11:15 to 12:15, 0 and 0 new flags, 39 empty, 15 full, 9 dock fault |
| live-loading | differs | Screenshot caught the start of the run; the status box is collapsed, the wireframe shows the three steps open |
| log | matches | Rows for both real plans, ids, actors exactly as logged, reason for the rejection, trace links |
| live-expired | not captured | The live forecast was current during the check; the expired branch exists in code but was not seen in the browser |
| live-unavailable | not captured | No feed failure induced; `FeedUnavailable` branch not seen in the browser |
| plan-loading | not captured | `st.status` was on screen only during the 15 s call |
| plan-no-key | not captured | Needs the server started without `OPENAI_API_KEY` |
| plan-mistral-preview | not built | Wireframe-only layout preview; no Mistral run exists. The app labels "Mistral Large 4" only when `llm_model` starts with `mistral` |

## Differences left (all screens)

1. No basemap removal: pydeck still draws the Carto tiles under the atlas where the white
   page polygon does not cover them (bottom strip of the Plan map).
2. Archivo is loaded but Streamlit's own font wins in most widgets.
3. Map margin letters and numbers are a pydeck `TextLayer`, not the filled navy band; the
   selected station's square is not tinted.
4. Truck receivers are numbered discs; the wireframe's donor ring and leg styling is simpler here.
5. Long station names in the top-30 table are cut to fit the outcome column at 1280.
6. After Ask, a collapsed `st.status` line stays above the headline for that one rerun.
