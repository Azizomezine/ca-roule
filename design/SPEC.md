# Vide/Plein dashboard: build spec for `app.py`

Reference: `design/wireframe.html` (open it in a browser; the strip under the top bar
switches states). Screens: `design/screens/*.png` at 1440x900, `design/screens/1280/` at
1280x800. Direction and rules: `design/SURFACE-BRIEF.md`, `design/PRODUCT.md`.

Data the wireframe shows is real unless marked. `design/extract_data.py` produced it from
`results/backtest.json`, `results/replay.parquet`, one Timestral run at Mon 30 Nov 07:00 and
one `live.forecast_now()` run on 2026-12-05. Stand-ins are listed per screen under
"Not built yet".

## Shared frame

| Piece | Wireframe | Streamlit |
|---|---|---|
| Top bar | wordmark, five tabs, system chips | `st.tabs(["Live now", "Replay last week", "Plan and approve", "Evaluation", "Action log"])`; chips as one `st.markdown` row of `<span class="chip">` (custom CSS) |
| Chips | `Timestral-123M`, `ClickHouse`, model chip, Langfuse chip | model chip text from `agent.default_llm()[1]`: `mistral-large-...` plain; `openai:gpt-4.1` amber "stand-in"; `stub-greedy` amber "no LLM key". Langfuse chip from `tracer.enabled` (amber "Langfuse off" when false) |
| Headline | one sentence, 40 to 56 px, Vide count in red and Plein count in blue | `st.markdown` with a `.headline` class. One headline per screen, nothing else at that size |
| Map | SVG atlas: light page, violet dashed arrondissement lines, black margin band with letters B to G and numbers 3 to 5 | `st.pydeck_chart` with `map_style=None` and a `GeoJsonLayer` of arrondissements (`design/paris.js` holds the outlines, opendata.paris.fr, ODbL). Grid squares: a `PathLayer` for the lines plus a `TextLayer` for margin labels. See "Atlas squares" below |
| Station marks | `p_empty_60 >= 0.5`: filled red dot `#d6393a`; else `p_full_60 >= 0.5`: blue ring `#1f6fd1` on white; 0.2 to 0.5: the same glyph, smaller, at 50 % opacity; otherwise a 2 px grey dot | `ScatterplotLayer` with `filled`/`stroked` per row (pydeck takes `get_line_color`, `stroked=True`, `filled` as a column via two layers: one filled, one stroked). Colour never alone: Plein is a ring, Vide is a dot, both labelled in the legend |
| Wireframe strip | "Wireframe only" state switcher | not built; it is review tooling |

### Atlas squares

Every station gets a square like `D4`. Grid over the Paris bounding box used by the
wireframe (`BOX` in `wireframe.html`): 8 columns A to H across lon 2.155 to 2.550, 6 rows
1 to 6 across lat 48.758 to 48.954 (north is row 1). Paris proper falls in B to G and
2 to 5. Add it once as a helper in `app.py`:

```python
LO0, LO1, LA0, LA1 = 2.155, 2.55, 48.758, 48.954

def square(lat, lon):
    c = int((lon - LO0) / (LO1 - LO0) * 8); r = int((LA1 - lat) / (LA1 - LA0) * 6)
    return f"{'ABCDEFGH'[min(max(c, 0), 7)]}{min(max(r, 0), 5) + 1}"
```

The square is printed as a black badge before every station name in every table, so a
judge can find the station on the map. `st.dataframe` cannot draw a badge; use
`column_config.TextColumn` with the square as its own narrow column, or render small
tables as HTML through `st.markdown` (the plan tables are 3 rows each, HTML is fine).

### Palette (validated with the dataviz validator)

| Token | Hex | Use |
|---|---|---|
| vide | `#d6393a` | Vide marks and counts |
| plein | `#1f6fd1` | Plein marks and counts |
| calm | `#a7adb8` | stations with no risk |
| action | `#1b3a6b` | the one action colour: buttons, truck routes |
| ink / margin | `#15171c` | text, map margin band |
| page | `#ffffff` | every work area (sheet) |
| map-ground | `#f4f5f7` | land outside Paris on the map |
| desk | `#e9ecf0` | app background behind the sheets |
| arr-line | `#8a6fb8` | arrondissement dashes |
| warn | bg `#fff4d6`, ink `#6b4a00` | stand-in and "not traced" chips |

Vide vs Plein: CVD delta E 23.2, normal-vision delta E 32.9 (pass). Font: Archivo
(Google Fonts) through one `<link>` in `st.markdown`; fall back to the Streamlit font if
the network is off.

## (a) Live now

Screens: `live.png`, `live-loading.png`, `live-unavailable.png`.

Headline: "Saturday 5 December, 05:04. Next hour, to 06:15:" then two big counts side by
side, a red dot with "N stations likely without bikes" and a blue ring with "M stations
likely without free docks". Sub line: how many are not yet empty or full; when all of them
already are, it says so ("at 5 am the city is asleep"). Provenance box on the right.

| Component | Data |
|---|---|
| Headline counts | `rt = live.forecast_now()`; Vide `(rt.p_empty_60 > 0.5).sum()`, Plein `(rt.p_full_60 > 0.5).sum()` |
| Provenance line | `rt.attrs["live"]`: `source` (`paris_opendata` shown as "Paris open data copy of the Velib' feed"), `as_of`, `origin`, `history_end`, `gap_slots`, `feed_stations`, `forecast_stations`, `stale_stations` |
| Map | all rows of `rt`: `lat`, `lon`, `p_empty_60`, `p_full_60` |
| Vide index table (right) | top 10 by `p_empty_60`: square, `name`, `bikes_now`, `minutes_to_empty` ("by 05:45"), `p_empty_60` as "82 %" |
| Plein index table | top 10 by `p_full_60`: square, `name`, `docks_now`, `p_full_60` |
| "Already empty / full" note | `(rt.bikes_now == 0).sum()`, `(rt.docks_now == 0).sum()` as one line, not a list |
| Band on row hover | `q10_60`, `q50_60`, `q90_60` for that station |

States:

- Loading: `with st.spinner("Fetching the Velib' feed and forecasting 1,290 stations, about 1 minute")`. Cache with `st.cache_data(ttl=600)` keyed on the 15-minute slot.
- Feed unavailable: catch `live.FeedUnavailable`; show `e.attempts` as a two-row table (source, outcome, for example `velib_gbfs: HTTP 403`), then one button "Open Replay instead". Never fall back to old data under a Live label.

Streamlit notes: map 60 % width via `st.columns([3, 2])`. The forecast takes about 41 s on
CPU (measured 2026-12-05), so the first paint must not block other tabs: compute Live
only when its tab is active, or precompute at startup in a thread.

## (b) Replay last week

Screens: `replay-0700.png` (forecast only), `replay-0730.png`, `replay-0800.png` (outcome revealed).

Before the reveal: "30 stations flagged at 07:00. Result at 08:00." with "Press play or drag
the time." After: "**22** of 30 flagged stations really ran out of bikes by 08:00." with the
baselines in the sub line (fewest bikes now, random).

| Component | Data |
|---|---|
| Moment strip | one chip per forecast moment. A1: `Store.origins()` returns the 28 held-out origins. Today: `replay_rows().origin.unique()` |
| Scrubber | Play button plus a slider 0 to 8 (15-minute steps, 07:00 to 09:00). Forecast is shown at every step; outcome dots appear from step 4 (60 min) on |
| Map | `replay.parquet` rows at that origin: `p_empty_60`, `p_full_60`, `went_empty_60` after reveal. A1: `Store.risk_at(origin)` |
| Flag list | 30 rows with the highest `p_empty_60` among `eligible`; after reveal each row gets a tick (went empty) or a dash |
| Band chart | one station at a time: last 2 h of bikes (solid), q10 to q90 band, q50 line, actual after reveal (dots). A1: `Store.band(origin, station_ids)` returning past, q10, q50, q90, actual per station. Today `extract_data.replay_moment()` builds the same from `Grid.until` + `F.timestral` + `Grid.window` |
| Score line | "62 stations ran out in all; 30 flags cannot catch every one." from `hits`, `positives` |

Streamlit notes: `st.slider` plus a Play button that loops with `time.sleep(0.6)` and
`st.rerun()` inside a fragment (`@st.fragment`) so only the map and list redraw. Band
chart: plotly `go.Scatter` with `fill="tonexty"` for q10 to q90; one y axis (bikes).

## (c) Plan and approve

Screens: `plan-empty.png`, `plan-loading.png`, `plan-proposed.png`, `plan-retried.png`,
`plan-rejected-twice.png`, `plan-no-key.png`, `plan-openai-untraced.png`, `plan-approved.png`.

Headline: "6 moves, 24 bikes, 2 trucks. Waiting for a person to approve."
Sub line: "Code found **75 legal moves**; the model may only pick from them. Budget: 2 trucks, 3 stops each."

| Component | Data |
|---|---|
| Ask button (empty state) | `agent.propose(store, tracer, origin, ...)` |
| Status stamp | `res["status"]` then `store.status(res["id"])`: proposed, invalid x2, approved, rejected; executed shows as approved plus the dry run line |
| Model line | `res["llm_model"]`; label stand-ins as in the chips |
| Rationale | `res["rationale"]`, `res["confidence"]` |
| Validator line | passed: "6 of 6 moves legal, no station twice, no donor overdrawn". Failed: `res["reason"]` from `agent.validate` |
| Map (zoomed to the plan's squares) | `agent.moves_frame(res["moves"], risk_df)`: `from_lat`, `from_lon`, `to_lat`, `to_lon`, `bikes`. Stop numbers per truck |
| Truck tables | A2: `proposal["trucks"]` = list of `{truck, stops: [{move_id, from, to, bikes, distance_m, leave_by, due_min}]}`. Today the wireframe's split is illustrative (`extract_data.truck_routes`, 12 km/h, 5 min margin) and labelled so |
| Trace link | `res["trace_url"]` when `res["traced"]`; else amber "Not traced: Langfuse is off" |
| Decision block | name input, typed phrase input, Approve (disabled until `typed == approval.confirmation_phrase(id)`), Reject. Calls `approval.decide(store, id, operator, typed)` |
| After approval | `approval.execute(store, id)` returns the DRY RUN message; show it verbatim with the stamp APPROVED, dry run |
| What-if | per receiver: recorded bikes vs bikes with the move, from `simulate.replay(grid, origin, moves, cap)` `actual` / `after`; totals `empty_min_without` 555 to `empty_min_with` 30, `full_min_without` 15 to `full_min_with` 15, `donors_emptied_min` 15. Label: "Replay of the recorded tape with the moves added. Riders are not modelled." |

States:

| State | Trigger | Shows |
|---|---|---|
| No plan | no proposal for this origin | one sentence plus "Ask the agent" |
| Loading | during `propose` | `st.status` with the trace steps in order: ClickHouse, Timestral, risk table, candidates, LLM, validator |
| Guardrail retried | first `invalid`, second `proposed` | amber note "First answer rejected: {reason}. Asked again." then the plan. Both events stay in the log |
| Rejected twice | two `invalid` events | stamp "invalid x2", both reasons, buttons "Ask again" and "Use the greedy plan instead"; the greedy plan is labelled greedy wherever it appears |
| No API key | `default_llm()` returns `stub-greedy` | chip "No model: greedy" in the top bar and "greedy, no model" on the plan; note "No model key is set, so this button returns the greedy plan, labelled as such." |
| OpenAI, untraced | `openai:gpt-4.1` and `tracer.enabled` false | both amber chips; rationale tagged "test stand-in for Mistral" |

Streamlit notes: the Decision block falls below the fold at 1280x800. Keep it in the right
column directly under the truck tables and add a "Go to decision" anchor next to the
stamp; a sticky footer needs custom CSS on `[data-testid="stVerticalBlock"]` and is fragile
across Streamlit versions. Zoom: compute `initial_view_state` from the bounding box of
the move endpoints plus 400 m.

## (d) Evaluation

Screen: `eval.png`.

Headline: "Flagged stations really ran out **53 %** of the time. Picking the emptiest stations
managed 40 %." Sub line: held-out week 28 Nov to 4 Dec 2026, 28 moments, 1,285 stations,
protocol sha256. Right box: "Pass line met", error ratio 0.783.

| Component | Data (`results/backtest.json` unless named) |
|---|---|
| Precision chart | top-30 precision per method with 95 % bootstrap CI: timestral [0.463, 0.594], persistence [0.354, 0.446], seasonal_week [0.202, 0.288], random [0.045, 0.096]. Bootstrap over the 28 forecast moments, 4000 resamples, seed 20261205 (`extract_data.evaluation`) |
| Difference line | timestral minus persistence: [0.081, 0.181], excludes 0 |
| Error by horizon | MAE per horizon step, timestral vs persistence, `mae_by_h`. MAE60 ratio CI [0.727, 0.847] |
| Calibration | predicted `p_empty_60` bin mean vs observed `went_empty_60` rate, from `replay.parquet` `eligible` rows, 11 bins, point size by n. Plain caption: "Points above the line: the forecast is too cautious" |
| Three-arm comparison | measured today: no action 7,305 empty minutes, greedy 660 (`what_if_greedy_plan`). LLM arm from A2: `results/agent_eval.json` (per arm: empty minutes saved, full minutes, donors emptied, moves, CIs) and `results/agent_eval.parquet` (one row per moment and arm). Today hatched and labelled "Placeholder until the agent evaluation runs" |
| Case inspector | pick a moment: LLM plan vs greedy vs none, side by side, from `agent_eval.parquet` |
| Coverage chip | q10 to q90 coverage 78 % from `backtest.json` |

Streamlit notes: plotly, one y axis per chart, `error_x`/`error_y` for CIs. Four charts in
a 2x2 `st.columns` grid at 1440; they stack at 1280 only if the grid has three columns, so
keep it at two.

## (e) Action log and traces

Screen: `log.png`.

Headline: "N events, K dry run, **0** real truck moves." Nothing is deleted; a cancelled
action stays as its own event.

| Component | Data |
|---|---|
| Log table | `store.events()`: `ts`, `id`, `event`, `actor`, `payload` (one-line summary: moves and bikes, reason, operator) |
| Filter buttons | All, proposed, invalid, approved, rejected, executed; `st.segmented_control` over `event` |
| Trace column | `json.loads(payload)["trace_id"]` linked to `trace_url` when present |
| Actor | `agent:<model>`, `guardrail`, the operator's name |

The wireframe rows are examples (marked "example") because no live session has run yet.

## 1280 and narrower

Measured on the 1280x800 captures:

1. Optional chips (`ClickHouse`) hide; model and Langfuse chips stay.
2. Replay scrubber ticks compress to every second label.
3. Plan: the Decision block sits below the fold (see the note in (c)).
4. Under 980 px the two columns stack, map first.

## Not built yet (named for the other agents)

| Name | Owner | Used by |
|---|---|---|
| `Store.origins()` | A1 | Replay moment strip |
| `Store.risk_at(origin)` | A1 | Replay map and flag list |
| `Store.band(origin, station_ids)` | A1 | Replay band chart |
| `proposal["trucks"]` | A2 | Plan truck tables and leave-by times |
| `results/agent_eval.json`, `results/agent_eval.parquet` | A2 | Evaluation three-arm chart and case inspector |
