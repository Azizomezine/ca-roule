# Vide/Plein dashboard: build spec for `app.py` (round 2)

Reference: `design/wireframe.html` (open it in a browser; the cream strip under the top bar
switches states and is review tooling, not part of the app). Script: `design/wireframe.js`.
Screens: `design/screens/*.png` at 1440x900, `design/screens/1280/*.png` at 1280x800, same
names. Direction and rules: `design/SURFACE-BRIEF.md`, `design/PRODUCT.md`.

All data in the wireframe is real unless it carries a dashed amber `FIXTURE` or `SAMPLE`
tag. `design/extract_data.py` builds `design/data.js` from committed results only (no
model run) and then re-checks every displayed number; see "Number checks" at the end.

## Decisions taken in round 2 (A3's open questions)

| Question | Decision |
|---|---|
| Plein definition | A station with 0 free docks counts as full only if `bikes_now >= capacity`. With 0 docks and fewer bikes than capacity it is "no free dock (dock fault?)", shown as its own count and never as a forecast hit. Live snapshot 05:04: 45 with no free dock = 29 full + 16 dock fault? |
| Live at 5 am | The headline leads with **new** flags (not yet empty/full, risk >= 50%) and says plainly when there are none: "Nothing new is likely before 06:15". Already-empty/full counts sit on the next line, labelled "not counted above". The demo opens on Replay. |
| Under-confidence | Evaluation states it in a chart title: "Before calibration the forecast is under-confident", with the raw 25% bin: said 25%, 38% ran out (`results/calibration.json`, raw test bin 0.2 to 0.3). |
| Plein in the backtest | Not scored. The Evaluation pass-line box says "Only Vide is scored; Plein is not in the backtest." |
| What "risk" means | `p_empty_60` / `p_full_60` is the peak 15-minute slot score over the next hour, not the probability of running out within the hour. Every column and tooltip says "Peak 15-min risk". |
| Default model state | `openai:gpt-4.1`, shown as "OpenAI gpt-4.1, stand-in for Mistral" (amber). Mistral is a switchable alternative only. |
| Navigation | `st.tabs(..., on_change="rerun", key="tab")` (Streamlit 1.68.0 installed; this makes tabs lazy, and each tab's `.open` is True only for the selected one). Compute Live only inside `if live_tab.open:`. |

## Shared frame

| Piece | Wireframe | Streamlit |
|---|---|---|
| Tabs | five tabs | `live_t, replay_t, plan_t, eval_t, log_t = st.tabs(["Live now", "Replay last week", "Plan and approve", "Evaluation", "Action log"], on_change="rerun", key="tab")`; wrap each body in `if <tab>.open:` |
| Chips | `Timestral-123M`, `ClickHouse`, model chip, Langfuse chip | one `st.markdown` row of `<span class="chip">` (custom CSS). Model chip from `agent.default_llm()[1]`: `mistral...` plain "Mistral Large 4"; `openai:gpt-4.1` amber "OpenAI gpt-4.1, stand-in for Mistral"; `stub-greedy` amber "No model key: greedy rule". Langfuse chip from `tracing.from_env().enabled` (amber "Langfuse off" when false) |
| Headline | one sentence per screen, about 27 px, bold | `st.markdown` with a `.lead` class |
| Provenance | amber-ruled box beside the headline | `st.columns([3, 2])`, right column `st.markdown` |
| Map | SVG atlas: white page, violet dashed arrondissement lines, **light** grey margin band (`#f0f2f5`, labels `#5f6673`); the data is the darkest thing on the map. About 400 px tall at 1280 | `st.pydeck_chart(height=400)`, `map_style=None`, `GeoJsonLayer` from `design/paris.js` outlines (opendata.paris.fr, ODbL), grid `PathLayer` + margin `TextLayer` |
| Map key | **above** the map, one row; checkbox "Show stations below 20%" at its right end, off by default | `st.markdown` key + `st.checkbox("Show stations below 20%", key="calm")` |
| Station marks | `p_empty_60 >= .5` red filled dot `#d6393a`; else `p_full_60 >= .5` blue ring `#1f6fd1`; 0.2 to 0.5 same glyph smaller at 45% opacity; below 0.2 hidden unless the checkbox is on (2 px grey) | two `ScatterplotLayer`s (filled, stroked) |
| Selected station | navy diamond outline (rotated square, `#1b3a6b`), plus its atlas square tinted and its margin letter/number filled navy | `ScatterplotLayer` cannot draw a diamond: use an `IconLayer` with one diamond SVG, or a `PolygonLayer` of 4 points around the station |

### Atlas squares

8 columns A to H across lon 2.212 to 2.488, 6 rows 1 to 6 across lat 48.913 to 48.802
(north is row 1). This box is Paris plus the first ring; outside stations clamp to the edge
squares. The square is a black badge before every station name in every table.

```python
LO0, LO1, LA0, LA1 = 2.212, 2.488, 48.802, 48.913

def square(lat, lon):
    c = int((lon - LO0) / (LO1 - LO0) * 8); r = int((LA1 - lat) / (LA1 - LA0) * 6)
    return f"{'ABCDEFGH'[min(max(c, 0), 7)]}{min(max(r, 0), 5) + 1}"
```

### Palette

| Token | Hex | Use |
|---|---|---|
| vide | `#d6393a` | Vide marks and counts |
| plein | `#1f6fd1` | Plein marks and counts |
| action | `#1b3a6b` | buttons, truck routes, selected marker |
| ink | `#15171c` | text, atlas badges, already-empty/full squares on Live |
| frame | `#f0f2f5` | map margin band |
| page / desk | `#ffffff` / `#e9ecf0` | sheets / app background |
| arr-line | `#a48fc9` | arrondissement dashes |
| warn | bg `#fff4d6`, ink `#6b4a00` | stand-in, fixture and "not traced" |

Font: Archivo (Google Fonts).

## (a) Live now

Screens: `live.png`, `live-loading.png`, `live-unavailable.png`.

```python
rt = live.forecast_now()                 # one row per station; rt.attrs["live"] = meta
new_v = rt[(rt.bikes_now > 0) & (rt.p_empty_60 >= .5)]
new_p = rt[(rt.docks_now > 0) & (rt.p_full_60 >= .5)]
empty = (rt.bikes_now == 0).sum()
full  = ((rt.docks_now == 0) & (rt.bikes_now >= rt.capacity)).sum()
fault = ((rt.docks_now == 0) & (rt.bikes_now <  rt.capacity)).sum()
```

| Component | Content |
|---|---|
| H1 | "Saturday 5 December. New flags for the next hour, {origin} to {origin+60}, at the 50% cutoff:" |
| Two big counts | `len(new_v)` (red dot) "stations likely to run out of bikes", `len(new_p)` (blue ring) "... of free docks". Snapshot 05:04: **0 and 0** |
| Sub line | zero new: "**Nothing new is likely before 06:15.** At 5 am the city is asleep; for the demo, start on Replay last week" (link switches tab). Then "Already now, not counted above: 26 empty, 29 full, 16 with no free dock but fewer bikes than capacity (dock fault?)." |
| Provenance (right) | "**Feed snapshot {as_of}, about 40 min delayed.**" then source, origin window, `forecast_stations`, `history_end`, `gap_slots / 4` h gap counted as unknown. From `rt.attrs["live"]` |
| Map | not-yet stations by the shared marks; already empty or full as small black squares, keyed "Already empty or full now (not a forecast)" |
| Vide table | top 5 with `bikes_now > 0` by `p_empty_60`: square, name, bikes now, "in 60 min" `q10_60` to `q90_60` bikes, **Peak 15-min risk** |
| Plein table | top 5 with `docks_now > 0` by `p_full_60`: docks now, `capacity - q90_60` to `capacity - q10_60` docks, Peak 15-min risk |

States: Loading: `st.status("Forecasting 1,290 stations on CPU, about 40 s")` with three steps (feed, ClickHouse, Timestral); cache `st.cache_data(ttl=600)` keyed on the 15-min slot. Feed unavailable: catch `live.FeedUnavailable`; red callout with each source's outcome (`velib_gbfs: HTTP 403`, open data: timeout 30 s, from `live._get`), **Try again** calls `st.cache_data.clear()` for that function and `st.rerun()` (wired in the wireframe: it goes to loading, then the map), and "Watch last week's replay instead". Never show old data under a Live label.

## (b) Replay last week: one frozen cohort

Screens: `replay-0700.png`, `replay-0730.png`, `replay-0800.png`, `replay-other-moment.png`.

Replay and Evaluation read the **same run** as `results/backtest.json`. All 28 moments are
interactive.

```python
origins = store.origins("holdout")                  # 28 timestamps, Paris time
rt = store.risk_at(origin)                           # columns of results/replay.parquet
el = rt[rt.eligible].sort_values(["p_empty_60", "station_id"], ascending=[False, True])
flagged = el.head(30)                                # reproduces backtest per_origin hits for all 28
band = store.band(origin, flagged.station_id)        # q10, q50, q90, actual per 15-min step, 8 steps
first_zero = band.groupby("station_id").actual.apply(lambda a: next((i + 1 for i, v in enumerate(a) if v == 0), 0))
hit = flagged.went_empty_60                           # the score; first_zero only times the tick
```

| Component | Content |
|---|---|
| Control row | `st.selectbox("Forecast moment", origins, format_func=lambda o: o.strftime("%a %-d %b, %H:%M"))` (no per-moment scores shown before the reveal), Play, and four reveal buttons `st.segmented_control` "07:00 Forecast / 07:30 +30 min / 08:00 +60 min, result / 09:00 +2 h" = step 0, 2, 4, 8. Changing the moment resets the step to 0 |
| Headline before | "30 stations flagged at 07:00. {n} of 30 so far. Result at 08:00." where n = flagged with `went_empty_60` and `first_zero <= step` |
| Headline after (step >= 4) | "**22** of 30 flagged stations ran out of bikes by 08:00." Sub: fewest bikes now 12, same time last week, random 1 (from `backtest.json` `per_origin[i].hits`), "61 stations ran out in all" (`per_origin[i].positives`) |
| Map | shared marks for unflagged stations; the 30 flagged as larger red dots; a black centre once hit; after the reveal unflagged stations that ran out get a small black dot. Selected = diamond |
| Flag table | 30 rows, square, name, bikes at origin, 60-min forecast `q10` to `q90` (step 4 of the band), outcome "empty by 07:15" / "did not" / "watching" |
| Band chart | selected station: start at `bikes_now`, q10 to q90 band, dashed q50, real bikes up to the current step, red "no bikes" line, blue capacity line, dotted "score fixed" at +60 min. Plotly `go.Scatter(fill="tonexty")` |

Play: `@st.fragment(run_every=0.8)` around the map, table and chart while `st.session_state.playing`; stop at step 8. Start with the selector and the four reveal buttons; Play is optional.

## (c) Plan and approve

Screens: `plan-empty`, `plan-loading`, `plan-no-moves`, `plan-provider-error`, `plan-proposed`,
`plan-retried`, `plan-rejected-twice`, `plan-human-rejected`, `plan-approved`, `plan-no-key`,
`plan-openai-untraced`, `plan-mistral-preview` (all `.png`).

The wireframe shows **real gpt-4.1 answers** from `results/agent_eval.parquet` (A2):
proposed = Mon 30 Nov 07:00 (valid first time, 6 moves, 24 bikes, 75 candidates);
retried = Tue 1 Dec 07:00 (first answer: "Belleville - Pyrénées would give more than its 4
spare bikes", second passed); rejected twice = Fri 4 Dec 07:00 ("Mûriers - Père Lachaise
would give more than its 7 spare bikes", then "Place de Passy is served twice"). Rationale,
confidence, trucks and trace URLs are the recorded ones. Plan ids and the operator name are
samples.

```python
res = agent.propose(store, tracer, origin)   # never executes
# proposed: res["id"], status, moves, bikes_total, rationale, confidence, llm_model, attempts,
#           rejected_reasons (list), trucks, truck_assumptions, trace_id, trace_url, traced
# invalid:  res["id"], status, reason, reasons (list), attempts, llm_model, trace_id, trace_url
```

Layout, top to bottom in the right column (decision is above the fold at 1280x800):

1. **Plan card** header: "Plan {id}", stamp (proposed / approved + dry run logged / rejected / invalid x2), "by {model label} · confidence {res['confidence']}".
2. **Attempts list**, one row per model call: `rejected_reasons[i]` rows ("Attempt i: gpt-4.1 answered; validator rejected: {reason}. The model was told why.") then the passing attempt ("validator: 6 of 6 moves legal, no station twice, no donor overdrawn"). Under it: "One trace per run; it holds both calls and both checks" and the link `res["trace_url"]` when `res["traced"]`, else amber "Not traced: Langfuse is off". The trace is per run: `agent.propose` opens one trace with `llm.chat` and `llm.chat.retry` generations, so the link label names both attempts.
3. **Decision**, directly under the verdict: `st.text_input("Your name")`, `st.text_input(f"Type exactly: approve {id}")`, `st.button("Approve dry run", disabled=typed != approval.confirmation_phrase(id) or not name)`; second row `st.text_input("Or reject, with a reason")` + `st.button("Reject", disabled=not (name and reason))`. Approve: `approval.decide(store, id, name, typed)` then `approval.execute(store, id)`. Reject: `approval.decide(store, id, name, reason)`; any text that is not the phrase logs `rejected` with `{"typed": reason}`, so the reason is stored without code changes. Plain page flow, no sticky footer.
4. **Receipts**: approved: green "Approved by **{name}** at {time}. Dry run: 6 moves, 24 bikes written to vp.action_log. No truck received anything." Rejected: red "Rejected by **{name}** at {time}: "{reason}". Logged as rejected; no dry run, nothing sent." plus "Ask for a new plan". Both use the entered name.
5. **What-if** (approved only), under the receipt: big "450 to 15" station-minutes with no bikes at the 12 stations touched (6 receivers + 6 donors; `simulate.replay` `empty_min_without/with`), whole network 9,045 to 8,610 (`empty_min_all_without/with`), donors left empty 15 min (inside both), no free dock whole network 3,015 to 3,015 (`full_min_all_*`). Beside the numbers, two assumptions: **Delivery timing** (the simulation adds every move from the slot after the origin, `arrive_after=1`, while the trucks would arrive 07:14 to 08:37, so it is a best case) and **Riders unchanged** (A2's `replay_caveat`). The headline becomes "Dry run logged by {name}. Simulated minutes with no bikes: 450 to 15 at the 12 stations touched."
6. **Why, and the truck routes**: rationale in quotes, "The model's own words, gpt-4.1, {moment}", then one table per truck from `res["trucks"]`: header "leave by {leave_by HH:MM} · {bikes} bikes · {road_km} km · on time / {late_min} min late"; rows = drop stops in order: #, from (donor) with square, to with square, bikes, **arrive** = `leave_by_min + eta_min` after the origin, **due** = `deadline_min` after the origin. Footer from `res["truck_assumptions"]`: 15 km/h, roads 1.3 x straight line, 5 min a stop.

Map: zoom to the move endpoints plus about 1.5 km; donor small ring, line, receiver numbered disc (truck 1 filled, truck 2 outlined) from `agent.moves_frame(res["moves"], risk_df)`.

States:

| State | Trigger | Shows |
|---|---|---|
| No plan | nothing proposed for this origin | one sentence, "Ask gpt-4.1 stand-in" button |
| Asking | during `propose` | `st.status` with the trace steps. **No Cancel**: Streamlit cannot discard an in-flight `httpx.post` (timeout 120 s in `agent.py`), so the copy says so |
| No legal moves | `len(snap.candidates) == 0` | info callout, model not called, nothing logged. FIXTURE: none of the 28 moments had zero candidates (fewest 31) |
| Provider error | `httpx` timeout or HTTP error from the model call | red callout "OpenAI did not answer within 120 s", Try again, "Show the greedy plan instead". FIXTURE: `propose` raises today; the app must catch it |
| Proposed | `status == "proposed"`, attempts 1 | as above |
| Retried | `status == "proposed"`, `attempts == 2` | the rejected attempt row stays visible above the passing one |
| Rejected twice | `status == "invalid"` | both reasons as attempt rows, red "Rejected twice; counted as no moves", Ask again, Show the greedy plan instead |
| Human rejected | `store.status(id) == "rejected"` | red receipt with name and reason |
| Approved | `executed_dry_run` logged | green receipt + what-if |
| No key | `default_llm()` returns `stub-greedy` | "Code only" attempt row, amber "greedy, no model" chip; never a model name |
| Untraced | `tracer.enabled` false | "Not traced: Langfuse is off" where the link would be |
| Mistral key set | `llm_model` starts with `mistral` | label "Mistral Large 4". In the wireframe this state shows the gpt-4.1 answer under an amber "Layout preview" callout because no Mistral run exists |

## (d) Evaluation

Screens: `eval.png`, `eval-case-invalid.png`.

| Component | Content and source |
|---|---|
| Headline | "446 of 840 Timestral alerts hit (53% vs 40% for "fewest bikes now")." `backtest.json` `alert_budget.methods` |
| Sub line | held-out week, 28 moments x 30 alerts, 1,285 stations; "Protocol frozen before the full backtest (PROTOCOL.md, sha256 8cf5c644). Disclosed: one held-out moment (1 Dec 08:00, not one of the 28) ran once as a smoke test before the rules were written; no parameter changed after it." |
| Pass-line box | gap +13.1 points, 95% CI 8.0 to 18.2 (`added_after_protocol.bootstrap.precision_at_30_timestral_minus_persistence`); error ratio 0.783, CI 0.727 to 0.846 (`...mae60_ratio_timestral_over_persistence`); "Only Vide is scored; Plein is not in the backtest." |
| Hits chart | horizontal bars, labels "446 · 53%", "336 · 40%", "205 · 24%", "58 · 7%"; **dark capped whiskers** = per-method 95% interval, 10,000 resamples of the 28 moments, seed 20261205 (computed in `extract_data.evaluation_block`, since A1 publishes only the paired difference). Caption: 23% of 1,959 run-outs caught |
| Error chart | MAE by horizon; Timestral solid, persistence dashed, same time last week dotted; direct label at 60 min "1.77 vs 2.27 bikes" |
| Calibration | title "Before calibration the forecast is under-confident"; axes "Forecast probability" / "Observed rate"; raw bins (red filled) and isotonic bins (grey open), bins with 30+ rows, from `calibration.json` `test.raw.bins` / `test.isotonic.bins`; callout "said 25%, 38% ran out"; caption ECE 0.0212 to 0.0020, coverage 78% |
| Agent chart | paired differences, mean per moment with 95% CI, two panels (no bikes, no free dock), three rows: greedy minus none (-237.3 / -4.3), LLM minus none (-190.2 / -25.2), LLM minus greedy (+47.1 [12.9, 85.7] / -20.9 [-35.4, -8.0]). Source `agent_eval.json` `paired`. Totals table under it: network station-minutes per arm (243,180 / 236,535 / 237,855 no bikes). Caption names the stand-in, the 4 invalid plans counted as no moves, retry fixed 6 of 10, and `replay_caveat` |
| Case inspector | selectbox over 28 moments (invalid LLM moments tagged in the option text); hits for the four methods, then network no-bike minutes per arm, LLM row tagged "invalid after retry" with the last reason, link to that moment's trace |

No placeholder bars. Plotly: `error_x` with `thickness=1.6, width=6, color=ink`.

## (e) Action log

Screen: `log.png`. `store.events()`: `ts`, `id`, `event`, `actor`, `payload`.

| Column | Content |
|---|---|
| Moment, time | origin label + `ts` |
| Plan | `id` (monospace) |
| Event | stamp: proposed, invalid, approved, rejected, dry run |
| Actor | `agent:openai:gpt-4.1`, `guardrail`, `human:{name}`, `system` exactly as logged |
| Detail | proposed: "{n} moves, {bikes} bikes", plus "after 1 retry ({rejected_reasons[0]})" when `attempts > 1`; invalid: "2 attempts: {reasons joined by '; then '}"; approved: typed phrase; rejected: the reason; dry run: "n moves recorded, no truck sent" |
| Trace | `payload["trace_url"]` (proposed) or `tracer.trace_url(payload["trace_id"])` (invalid); "no model call" for human and system rows |

Filter: `st.segmented_control` over `event`. In the wireframe the proposed and invalid rows are the real eval answers and traces; ids, times and the approval rows are tagged SAMPLE.

## 1280x800

1. `Timestral-123M` and `ClickHouse` chips hide; model and Langfuse chips stay.
2. Plan: the decision row starts at about y=430, above the fold (checked on `screens/1280/plan-proposed.png`).
3. Under 980 px the two columns stack, map first.

## Number checks

`uv run python design/extract_data.py --check` recomputes these from the results files and
fails on any mismatch (87 checks, all passed on 2026-12-05 at 07:15):

| Shown | Value | Source |
|---|---|---|
| Replay hits, each of 28 moments | equals `per_origin[i].hits.timestral` | `replay.parquet` top 30 vs `backtest.json` |
| Replay positives, each moment | equals `per_origin[i].positives` | same |
| Mon 30 Nov 07:00 | 8 of 30 by 07:30, 22 of 30 by 08:00; fewest bikes 12; random 1; 61 ran out | `forecast_steps.parquet`, `backtest.json` |
| Alerts | 446 / 336 / 205 / 58 of 840 | `backtest.json` `alert_budget` |
| MAE at 60 min | 1.774 vs 2.265, ratio 0.783, CI 0.727 to 0.846 | `backtest.json` |
| Coverage | 0.782 | `backtest.json` |
| Calibration | raw bin 0.2 to 0.3: 25% said, 38% observed; isotonic ECE 0.0020 (raw 0.0212) | `calibration.json` |
| Arms, network no-bike minutes | 243,180 / 236,535 / 237,855 = parquet sums | `agent_eval.json` vs `agent_eval.parquet` |
| LLM minus greedy | +47.1 [12.9, 85.7] no bikes; -20.9 [-35.4, -8.0] no dock | `agent_eval.json` `paired` |
| LLM plans | 4 invalid after retry; 10 retries, 6 fixed | `agent_eval.json` |
| Mon 07:00 LLM plan | 6 moves, 24 bikes; touched 450 to 15; network 9,045 to 8,610 | `agent_eval.parquet` |
| Live 05:04 | 0 new Vide, 0 new Plein; 26 empty; 45 no free dock, 16 of them dock fault? | `data.js` live block (A3 snapshot) |

Correction to round 1: the replay screen's "62 ran out" came from a separate Timestral run;
the frozen run says 61, and the wireframe now shows 61.
