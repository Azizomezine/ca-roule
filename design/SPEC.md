# Vide/Plein dashboard: build spec for `app.py` (round 4)

## Navigation (canonical, round 5): one snippet, used everywhere

```python
replay_t, plan_t, eval_t, live_t, log_t = st.tabs(["Replay last week", "Plan and approve", "Evaluation", "Live now", "Action log"], default="Replay last week", on_change="rerun", key="tab")

def review_plan(origin):            # on_click of "Review the plan for this moment" (Replay)
    st.session_state["origin"] = origin
    st.session_state["tab"] = "Plan and approve"

def compare(origin):                # on_click of "Compare with greedy across 28 moments" (receipt)
    st.session_state["origin"] = origin
    st.session_state["eval_from"] = "plan"
    st.session_state["tab"] = "Evaluation"
```

Programmatic tab switching works in the installed Streamlit 1.68.0: with `key="tab"` and
`on_change="rerun"`, setting `st.session_state["tab"]` in a button's `on_click` callback opens
that tab on the rerun. Checked on 2026-12-05 with `streamlit.testing.v1.AppTest` (a two-tab app:
after the click, `session_state["tab"] == "Plan and approve"` and only the Plan body ran). The
state must be set in the callback, before `st.tabs` runs, never after it.

Session-state keys: `tab` (the tabs widget), `origin` (selected moment, shared by Replay, Plan and
Evaluation), `step` (replay reveal step), `sel` (selected station, table and map), `plan`
(dict origin -> latest proposal `res`), `decide:{proposal_id}` (name, phrase, reason inputs),
`eval_from` ("plan" when Evaluation was opened from a receipt). Wrap each tab body in `if <tab>.open:`.

## D5 and D6 (lead, round 5): tracing and trace links

- **D5.** The untraced guard stays. `propose` is never called with `allow_untraced`. When Langfuse is not configured (`tracer.enabled` false) the Plan tab disables **Ask** and says "Langfuse is off: planning is disabled so every plan has a trace." Replay and Evaluation still work. Screen: `plan-langfuse-off.png`.
- **D6.** The trace link shown for a proposal is only `proposal["trace_url"]` for that id. In the wireframe, example runs keep the label "example of a fresh run (recorded 05 Dec 04:50)" through approval, rejection, the receipt and every log row. A recorded trace is linked by the first example only; a second example of the same recorded case says "trace link appears after a real run", so no two proposals share a trace.

## D4 (lead, round 4): the Plan tab always makes a fresh agent run

```python
FROZEN = "20261205T045046Z-663b8c"                      # results/backtest.json run_id
snap = agent.Snapshot.from_risk(origin, store.risk_at(origin, run_id=FROZEN))
res = agent.propose(store, tracer, origin, snap=snap)   # never executes; one new proposal id
```

1. Each **Ask** or **Ask again** is a new `propose()` call and a new proposal id. The validator retry stays under that id (attempt 1, attempt 2).
2. The greedy fallback is its own proposal: own id, author "greedy rule", no model, no trace, logged as `proposed` when it is proposed. Its label says why it appeared, e.g. "gpt-4.1 plan {id} rejected twice; showing the greedy rule's plan"; "No model key" only when there is no key.
3. Approve, Reject, receipt, what-if (`simulate.replay` on the exact approved moves) and log rows key on that id. Decision inputs live in `st.session_state[f"decide:{id}"]`, so switching moment or proposal starts with empty inputs and Reject disabled.
4. Recorded gpt-4.1 cases (`results/agent_eval.parquet`) are **read-only**: they appear only in the Evaluation per-moment inspector (moves, rationale, attempts, validator reasons, trace link), never with Approve or Reject, and never in the action log.
5. Model and trace labels come from the proposal (`res["llm_model"]`, `res["trace_url"]`), not from the current model setting. Untraced runs cannot happen (D5).
6. In the wireframe, a fresh run's content is the recorded answer for that moment, tagged "example of a fresh run (recorded 05 Dec 04:50)". The cream review strip only switches views; it never writes a proposal, decision or log row (screen check 5).


Reference: `design/wireframe.html` (open it in a browser; the cream strip under the top bar
switches states and is review tooling, not part of the app). Script: `design/wireframe.js`.
Screens: `design/screens/*.png` at 1440x900, `design/screens/1280/*.png` at 1280x800, same
names. Direction and rules: `design/SURFACE-BRIEF.md`, `design/PRODUCT.md`.

All data in the wireframe is real unless it carries a dashed amber `FIXTURE` or `SAMPLE`
tag. `design/extract_data.py` builds `design/data.js` from committed results only (no
model run) and then runs the data check on every displayed number; `design/check_screens.sh`
drives the page and asserts behaviour. See "Data check" and "Screen checks" at the end.

## Decisions taken in round 2 (A3's open questions)

| Question | Decision |
|---|---|
| Plein definition | A station with 0 free docks counts as full only if `bikes_now >= capacity`. With 0 docks and fewer bikes than capacity it is "no free dock (dock fault?)", shown as its own count and never as a forecast hit. Live snapshot 05:04: 45 with no free dock = 29 full + 16 dock fault? |
| Live at 5 am | The headline leads with **new** flags (not yet empty/full, risk >= 50%) and says plainly when there are none: "Nothing new is likely before 06:15". Already-empty/full counts sit on the next line, labelled "not counted above". The demo opens on Replay. |
| Under-confidence | Evaluation states it in a chart title: "Before calibration the forecast is under-confident", with the raw 25% bin: said 25%, 38% ran out (`results/calibration.json`, raw test bin 0.2 to 0.3). |
| Plein in the backtest | Not scored. The Evaluation pass-line box says "Only Vide is scored; Plein is not in the backtest." |
| What "risk" means | `p_empty_60` / `p_full_60` is the peak 15-minute slot score over the next hour, not the probability of running out within the hour. Every column and tooltip says "Peak 15-min risk". |
| Default model state | `openai:gpt-4.1`, shown as "OpenAI gpt-4.1, stand-in for Mistral" (amber). Mistral is a switchable alternative only. |
| Navigation | Superseded in round 3: see D2 below. |

## Decisions taken in round 3 (lead D1 to D3)

| | Decision |
|---|---|
| D1 Agent verdict | Evaluation shows a plain verdict box beside the forecast pass line, both inside the first viewport at 1280x800 and 1440x900 (asserted by `check_screens.sh`): "Against greedy, gpt-4.1 (stand-in) was worse on no-bike minutes, +47.1 station-minutes per moment (95% CI 12.9 to 85.7), and better on no-free-dock minutes, -20.9 (95% CI -35.4 to -8.0). 4 of 28 plans stayed invalid after one retry and counted as no moves." Every paired effect in the agent chart prints its CI endpoints next to the mean. |
| D2 Landing and demo path | Default tab is Replay at Mon 30 Nov 07:00; Live stays a tab. Navigation is the canonical snippet above, Streamlit >= 1.68 (1.68.0 installed; `default` and lazy `.open` both need it). Path: Replay reveal, button **Review the plan for this moment** opens Plan for the same moment; on the receipt, **Compare with greedy across 28 moments** opens Evaluation with that moment in the inspector. A moment with no recorded LLM case shows "No recorded LLM plan for this moment" and the greedy plan, labelled; all 28 have one today. |
| D3 Approval contract | Approve and Reject are separate actions. Approve is enabled only when the typed text equals `approval.confirmation_phrase(id)` for the proposal on screen. Reject always records `rejected` with the typed reason and never parses it as a phrase. Every receipt, what-if and log row is bound to that one immutable proposal id. |

### Required code changes (outside design/, for the builder)

| Change | Why |
|---|---|
| Add `approval.reject(store, action_id, name, reason)`: logs `rejected`, actor `human:{name}`, payload `{"reason": reason}` | `approval.decide` logs `approved` whenever the text equals the phrase, so a reason typed as "approve {id}" would approve. Reject must never go through `decide`. |
| Add `run_id` to `Store.risk_at(origin, run_id=None)`, `Store.band(origin, ids, run_id=None)` and `Store.origins(split, run_id=None)`; the app passes `backtest.json` `run_id` (`20261205T045046Z-663b8c`) to all three | Both read `max(run_id)` today, so a later run would silently change Replay while Evaluation still quotes the frozen one. |
| In `app.py`, wrap `agent.propose` and tell three failures apart: `httpx.TimeoutException` (timeout), other `httpx.HTTPError` (HTTP status), `tracing.UntracedRunError` or a Langfuse client error (tracing) | each has its own state and copy; a tracing failure is not a model failure. |
| Check `len(snap.candidates) == 0` before calling `propose` | the No legal moves state never reaches the provider and logs nothing. |

## Shared frame

| Piece | Wireframe | Streamlit |
|---|---|---|
| Tabs | five tabs | `replay_t, plan_t, eval_t, live_t, log_t = st.tabs(["Replay last week", "Plan and approve", "Evaluation", "Live now", "Action log"], default="Replay last week", on_change="rerun", key="tab")` (the canonical snippet, see Navigation); wrap each body in `if <tab>.open:` |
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

Screens: `live.png` (recorded example, clock set to 05:10), `live-expired.png` (real clock), `live-loading.png`, `live-unavailable.png`.

The only embedded snapshot is the recorded one of 5 Dec 05:04. The page computes snapshot age
and the forecast window's remaining minutes from the **real clock** (`pd.Timestamp.now(tz="Europe/Paris")`).
Once `now > origin + 60 min` the state is **Expired**: "The last forecast expired at 06:15. No
current flags.", map and tables hidden, buttons **Refresh the live forecast** and **Watch last
week's replay**. The 05:04 success screen is tagged "recorded example, clock set to 05:10"; it is
not the live success path.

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
| H1 | "New flags at the 50% peak-slot cutoff, {origin} to {origin+60}" |
| Two big counts | `len(new_v)` (red dot) "stations likely to run out of bikes", `len(new_p)` (blue ring) "... of free docks". Snapshot 05:04: **0 and 0** |
| Sub line | zero new: "**No new flags at the 50% peak-slot cutoff before 06:15.** At 5 am the city is asleep; the demo starts on Replay last week" (link switches tab). Then "At snapshot 05:04, not counted above: 26 empty, 29 full, 16 other no-dock (dock fault?)." |
| Provenance (right) | "**Feed snapshot {as_of}, {age} old**" (age from the real clock), source, "Forecast window {origin} to {origin+60}, **{n} min left**" or "**expired {t} ago**", `forecast_stations`, `gap_slots / 4` h gap counted as unknown. From `rt.attrs["live"]` |
| Map | not-yet stations by the shared marks; already empty or no dock as small black squares, keyed "Empty or no dock at snapshot (not a forecast)" |
| Vide table | top 4 (so both tables fit the first view at 1280x800) with `bikes_now > 0` by `p_empty_60`: square, name, bikes now, "in 60 min" `q10_60` to `q90_60` bikes, **Peak 15-min risk** |
| Plein table | top 4 with `docks_now > 0` by `p_full_60`: docks now, `capacity - q90_60` to `capacity - q10_60` docks, Peak 15-min risk |

States: Loading: `st.status("Forecasting 1,290 stations on CPU, about 40 s")` with three steps (feed, ClickHouse, Timestral); cache `st.cache_data(ttl=600)` keyed on the 15-min slot. Feed unavailable: catch `live.FeedUnavailable`; red callout with each source's outcome (`velib_gbfs: HTTP 403`, open data: timeout 30 s, from `live._get`), **Try again** and **Refresh the live forecast** are always a fresh fetch judged on the real clock: `st.cache_data.clear()` for that function and `st.rerun()`. The recorded 05:04 snapshot is a separate, labelled action, **Show the recorded example (05:04)**, never the result of a refresh. Never show old data under a Live label.

## (b) Replay last week: one frozen cohort

Screens: `replay-0700.png`, `replay-0730.png`, `replay-0800.png`, `replay-other-moment.png`.

Replay and Evaluation read the **same run** as `results/backtest.json`, called on screen "the
frozen backtest's scored cohort". All 28 moments are interactive. Footnote under the page: the
cohort keeps only `eligible` stations, as in `videplein/backtest.py`: `eligible = (bikes_now > 0) & seen`,
where `seen` = at least one reading in the four scored 15-min slots. That set aside 100 rows with
bikes but no reading, over the 28 moments. Times are slot ends: `forecast_steps.target_ts` is the
slot start, so step k shows as `target_ts + 15 min` ("empty by 07:30" = a zero in the slot ending
07:30), and the reveal buttons 07:30 / 08:00 / 09:00 are the ends of slots 2, 4 and 8. The
headline puts "61 ran out in the scored cohort" next to "22 of 30". **Operational (Live) alert selection must not
use the `eligible` filter**: it needs the future, which Live does not have.

```python
origins = store.origins("holdout", run_id=FROZEN)    # 28 timestamps, Paris time; run_id is a required code change
rt = store.risk_at(origin, run_id=BT_RUN_ID)         # columns of results/replay.parquet; run_id is a required code change
el = rt[rt.eligible].sort_values(["p_empty_60", "station_id"], ascending=[False, True])
flagged = el.head(30)                                # reproduces backtest per_origin hits for all 28
band = store.band(origin, flagged.station_id, run_id=BT_RUN_ID)  # q10, q50, q90, actual per 15-min step, 8 steps
first_zero = band.groupby("station_id").actual.apply(lambda a: next((i + 1 for i, v in enumerate(a) if v == 0), 0))
hit = flagged.went_empty_60                           # the score; first_zero only times the tick
```

| Component | Content |
|---|---|
| Control row | `st.selectbox("Forecast moment", origins, format_func=lambda o: o.strftime("%a %-d %b, %H:%M"))` (no per-moment scores shown before the reveal), Play, and four reveal buttons `st.segmented_control` "07:00 Forecast / 07:30 +30 min / 08:00 +60 min, result / 09:00 +2 h" = step 0, 2, 4, 8. Changing the moment resets the step to 0 |
| Headline before | "30 stations flagged at 07:00. {n} of 30 so far. Result at 08:00." where n = flagged with `went_empty_60` and `first_zero <= step` |
| Headline after (step >= 4) | "**22** of 30 flagged stations ran out of bikes by 08:00." Sub: fewest bikes now 12, same time last week, random 1 (from `backtest.json` `per_origin[i].hits`), "61 stations ran out in all" (`per_origin[i].positives`). Then the button **Review the plan for this moment** (D2) |
| Map | shared marks for unflagged stations; the 30 alerts get their own glyph, a red disc with an ink outline, keyed "Top-30 alert (any score)", because 26 of Monday's 30 score below 50% and would otherwise look like pale dots; a black centre once hit ("Alert, hit zero"); after the reveal unflagged stations that ran out get a small black dot. Selected = diamond |
| Flag table | 30 rows, square, name, bikes at origin, 60-min forecast `q10` to `q90` (step 4 of the band), outcome "empty by 07:15" / "did not" / "watching" |
| Band chart | selected station: start at `bikes_now`, q10 to q90 band, dashed q50, real bikes up to the current step, red "no bikes" line, blue capacity line, dotted "score fixed" at +60 min. Plotly `go.Scatter(fill="tonexty")` |

Keep the forecast-moment selector and the reveal buttons visible while reading: put them in the first row of the tab, and the 30-row flag table in `st.container(height=320)` so the page itself barely scrolls (no custom sticky CSS in Streamlit; the wireframe's sticky bar only shows the intent). Sub line before the reveal: "Forecast scores were fixed at 07:00. The replay ranks the backtest's scored cohort, which keeps stations with bikes at 07:00 and at least one reading in the next hour." The four manual reveal steps are required; animated Play (`@st.fragment(run_every=0.8)` while `st.session_state.playing`, stop at step 8) is optional. The selected station lives in `st.session_state["sel"]`, shared by the table and the map (`on_select="rerun"` on both).

## (c) Plan and approve

Screens: `plan-empty`, `plan-loading`, `plan-no-moves`, `plan-timeout`, `plan-http-error`,
`plan-tracing-error`, `plan-proposed`, `plan-retried`, `plan-rejected-twice`, `plan-greedy-fallback`,
`plan-human-rejected`, `plan-approved`, `plan-no-key`, `plan-langfuse-off`, `plan-retry-timeout`, `plan-mistral-preview`
(all `.png`). Every state follows D4.

As examples of fresh runs the wireframe reuses the recorded gpt-4.1 answers from `results/agent_eval.parquet` (A2):
proposed = Mon 30 Nov 07:00 (valid first time, 6 moves, 24 bikes, 75 candidates);
retried = Tue 1 Dec 07:00 (first answer: "Belleville - Pyrénées would give more than its 4
spare bikes", second passed); rejected twice = Fri 4 Dec 07:00 ("Mûriers - Père Lachaise
would give more than its 7 spare bikes", then "Place de Passy is served twice"). Rationale,
confidence, trucks and trace URLs are the recorded ones. Plan ids (a sample hash, new on every Ask) and the operator name are
samples; the app uses `res["id"]`.

**Proposal identity (D3, D4).** The page holds the latest proposal per moment: `st.session_state["plan"][origin] = res`. The header, the phrase, the receipt, the what-if and every log row read
`res["id"]` and `res["bikes_total"]` from that object; nothing is keyed by tab state. Retried
example: approving Tue 1 Dec's plan shows its own id and 27 bikes in the header, receipt and log.
Fixtures (No legal moves, Provider error, Mistral preview) have no Approve control.

**Handoff.** In the replay context:

```python
rt = store.risk_at(origin, run_id=BT_RUN_ID)
snap = agent.Snapshot.from_risk(origin, rt)
if not tracer.enabled: show_planning_off()                # D5: Ask disabled, no propose() call
elif not snap.candidates: show_no_moves()               # before any provider call
else:
    try: res = agent.propose(store, tracer, origin, snap=snap)
    except httpx.TimeoutException as e: show_failure("timeout", e)   # attempt 1 or the retry: show the stage
    except httpx.HTTPStatusError as e: show_failure("http", e)       # there was a response: show e.response.status_code
    except httpx.HTTPError as e: show_failure("network", e)          # no response: no status
    except Exception as e: show_failure("tracing", e)                # Langfuse error after tracing was configured
# proposed: res["id"], status, moves, bikes_total, rationale, confidence, llm_model, attempts,
#           rejected_reasons (list), trucks, truck_assumptions, trace_id, trace_url, traced
# invalid:  res["id"], status, reason, reasons (list), attempts, llm_model, trace_id, trace_url
```

Failure copy names the stage. A failure on the retry call keeps attempt 1 and its validator reason visible, then "Attempt 2: no answer (timeout after 120 s)" or "Attempt 2: HTTP {status}". An HTTP status appears only when there was a response. "The model was not called" appears only when the failure came before any call (planning off, no legal moves, trace refused). To know the stage, `propose` must record the attempt number on the exception or in its trace; if it cannot, the app says "during the model call" without an attempt number.
Langfuse trace links open only for someone signed in to the project, so every link reads
"Langfuse trace (sign-in needed)"; the presenter signs in before the demo.

Layout, top to bottom in the right column (decision is above the fold at 1280x800):

1. **Plan card** header: "Plan {id}", stamp (proposed / approved + dry run logged / rejected / invalid x2 / preview), "by {model label} · confidence {res['confidence']}".
2. **Attempts list**, one row per model call: `rejected_reasons[i]` rows ("Attempt i: gpt-4.1 answered; validator rejected: {reason}. The model was told why.") then the passing attempt ("validator: 6 of 6 moves legal, no receiver twice, no donor overdrawn"). Under it: "One trace per run; it holds both calls and both checks" and the link `res["trace_url"]` + "(sign-in needed)" when `res["traced"]`, else amber "Not traced: Langfuse is off". The trace is per run: `agent.propose` opens one trace with `llm.chat` and `llm.chat.retry` generations, so the link label names both attempts.
3. **Trucks, then the model's words**, above the decision: one line per truck, "Truck 1: 10 bikes, starts 07:19 at its first donor, last drop 08:37, every drop before its deadline" (start = `leave_by_min`, last drop = max of `leave_by_min + eta_min` over its drops). When `late_min > 0` the line is red with a warning icon: "Truck 1: 15 bikes, ..., **25 min late** for a deadline" (Friday's greedy fallback). Then "The clock starts at the first donor; the depot leg is not modelled." Then the rationale in quotes, clamped to 3 lines (full text on hover).
4. **Decision**, directly under it: `st.text_input("Your name")`, `st.text_input(f"Type exactly: approve {id}")`, `st.button("Approve dry run", disabled=typed.strip() != approval.confirmation_phrase(id) or not name.strip())`, matching `approval.decide`, which compares `typed.strip()` exactly: spaces at the ends are ignored, case is not (the hint under the buttons says so); second row `st.text_input("Or reject, with a reason")` + `st.button("Reject", disabled=not (name and reason))`. Approve: `approval.decide(store, id, name, typed)` then `approval.execute(store, id)`. Reject: `approval.reject(store, id, name, reason)` (required code change, see D3); never `decide`, which would approve a reason that happens to equal the phrase. Plain page flow, no sticky footer.
5. **Receipts**: approved: green "Plan **{id}** approved by **{name}** at {time}. Dry run: {n} moves, {bikes} bikes written to vp.action_log. No truck received anything." Rejected: red "Plan **{id}** rejected by **{name}** at {time}: "{reason}". Logged as rejected; no dry run, nothing sent. A new request gets a new proposal id." Both end with **Compare with greedy across 28 moments** (D2).
6. **What-if** (approved only), inside the plan card right under the receipt so the big number, the network line and the timing assumption are all above y=800 at 1280x800 (screen check). Titled "What would plan {id} have changed?": big "450 to 15" no-bike station-minutes at the **N stations this plan touches**, N = `len({from_id} | {to_id})` from the moves (12 on Mon 07:00 = 6 receivers + 6 donors; 11 on 28 Nov 12:00 and 30 Nov 12:00, where one donor serves two moves). "The 15 includes 15 min at donors the plan emptied." Whole network, two numbers only: "9,045 no action · 8,610 this plan", and no free dock "3,015 · 3,015", then "Other plans for this moment: Evaluation". The three-way comparison (no action, greedy, gpt-4.1) lives in the Evaluation moment summary, so a greedy receipt never quotes an invalid gpt-4.1 case as a plan. Beside the numbers, two assumptions: **Delivery timing** (the simulation adds every move from the slot after the origin, `arrive_after=1`, while the trucks would arrive 07:14 to 08:37, so it is a best case) and **Riders unchanged** (A2's `replay_caveat`). The headline becomes "Dry run logged by {name}. Simulated minutes with no bikes: 450 to 15 at the 12 stations touched."
7. **Truck routes**: one table per truck from `res["trucks"]`: header "leave by {leave_by HH:MM} · {bikes} bikes · {road_km} km · on time / {late_min} min late"; rows = drop stops in order: #, from (donor) with square, to with square, bikes, **arrive** = `leave_by_min + eta_min` after the origin, **due** = `deadline_min` after the origin; when `deadline_min >= 120` (horizon fallback, e.g. Clichy - Douai on Mon 07:00) show "not within 2 h": not forecast to run out within the 2 h horizon. Footer from `res["truck_assumptions"]`: 15 km/h, roads 1.3 x straight line, 5 min a stop.

Map: zoom to the move endpoints plus about 1.5 km; donor small ring, line, receiver numbered disc (truck 1 filled, truck 2 outlined) from `agent.moves_frame(res["moves"], risk_df)`.

States:

| State | Trigger | Shows |
|---|---|---|
| No plan | nothing proposed for this origin | one sentence, "Ask gpt-4.1 stand-in" button |
| Asking | during `propose` | `st.status` with the trace steps. **No Cancel**: Streamlit cannot discard an in-flight `httpx.post` (timeout 120 s in `agent.py`), so the copy says so |
| No legal moves | `len(snap.candidates) == 0` | info callout, model not called, nothing logged; the header and body both say 0 legal moves. FIXTURE: none of the 28 moments had zero candidates (fewest 33) |
| Timeout | `httpx.TimeoutException` on attempt 1 | "Attempt 1: no answer from OpenAI within 120 s (no HTTP status)", Try again (new run), "Show the greedy plan for {time}" (a greedy proposal labelled "OpenAI timed out; showing the greedy rule's plan"). FIXTURE |
| Retry timeout | timeout on attempt 2, after the validator rejected attempt 1 | attempt 1 row with its reason, then "Attempt 2: no answer (timeout after 120 s)". FIXTURE (`plan-retry-timeout.png`) |
| HTTP error | `httpx.HTTPStatusError` | "Attempt 1: OpenAI responded HTTP 429 (rate limited)", same buttons. FIXTURE |
| Trace refused | Langfuse error after tracing was configured (unconfigured tracing is D5) | "Langfuse is configured but refused this run's trace ... the model was not called. Not a model failure", same buttons. FIXTURE. None of the three shows a trace link unless the failed run opened one |
| Proposed | `status == "proposed"`, attempts 1 | as above |
| Retried | `status == "proposed"`, `attempts == 2` | the rejected attempt row stays visible above the passing one |
| Rejected twice | `status == "invalid"` | both reasons as attempt rows, red "Rejected twice; counted as no moves", Ask again, "Show the greedy plan for {time}", which stays on the same moment |
| Human rejected | `store.status(id) == "rejected"` | red receipt with name and reason |
| Approved | `executed_dry_run` logged | green receipt + what-if |
| No key | `default_llm()` returns `stub-greedy` | "Code only" attempt row, amber "greedy, no model" chip; never a model name |
| Planning off (D5) | `tracer.enabled` false | Ask disabled; "Langfuse is off: planning is disabled so every plan has a trace."; button to Evaluation |
| Mistral key set | `llm_model` starts with `mistral` | label "Mistral Large 4". In the wireframe this state is a **non-actionable layout preview**: stamp "preview", header "label: Mistral Large 4 · answer: OpenAI gpt-4.1", no Approve or Reject, no trace link, callout "No decision here", because no Mistral run exists |

## (d) Evaluation

Screens: `eval.png`, `eval-case-invalid.png`.

| Component | Content and source |
|---|---|
| Headline | "446 of 840 Timestral alerts hit (53% vs 40% for "fewest bikes now")." `backtest.json` `alert_budget.methods` |
| Moment summary | third box in the verdict row: the selected moment (from the receipt, the replay, or the inspector), its hits vs fewest bikes and random, and network no-bike minutes for no action, greedy and gpt-4.1, with "invalid after retry" when so. Above the fold at 1280x800 (screen check) |
| Sub line | held-out week, 28 moments x 30 alerts, 1,285 stations, protocol frozen first (PROTOCOL.md, sha256 8cf5c644); "One other held-out moment (1 Dec 08:00) ran once as a smoke test before the rules; nothing changed after it." |
| Verdict row | two boxes side by side under the headline (D1): left the forecast pass line, right the agent verdict, amber pill "Agent: mixed, worse on empty stations" |
| Pass-line box | gap +13.1 points, 95% CI 8.0 to 18.2 (`added_after_protocol.bootstrap.precision_at_30_timestral_minus_persistence`); error ratio 0.783, CI 0.727 to 0.846 (`...mae60_ratio_timestral_over_persistence`); "Only Vide is scored; Plein is not in the backtest." |
| Hits chart | horizontal bars, labels "446 · 53%", "336 · 40%", "205 · 24%", "58 · 7%"; **dark capped whiskers** = per-method 95% interval, 10,000 resamples of the 28 moments, seed 20261205 (computed in `extract_data.evaluation_block`, since A1 publishes only the paired difference). Caption: 23% of 1,959 run-outs caught |
| Error chart | MAE by horizon; Timestral solid, persistence dashed, same time last week dotted; direct label at 60 min "1.77 vs 2.27 bikes" |
| Calibration | title "Raw scores understated run-out risk" (raw mean score 3.7% vs 5.8% observed, `calibration.json` `test.raw.mean_pred` vs `test.positive_rate`); axes "Peak 15-min score (raw) or calibrated probability" / "Observed run-out within the hour"; raw bins (red filled) and isotonic bins (grey open), bins with 30+ rows, from `calibration.json` `test.raw.bins` / `test.isotonic.bins`; callout "said 25%, 38% ran out"; caption ECE 0.0212 to 0.0020, coverage 78% |
| Agent chart | paired differences, mean per moment with 95% CI, two panels (no bikes, no free dock), three rows: greedy minus none (-237.3 / -4.3), LLM minus none (-190.2 / -25.2), LLM minus greedy (+47.1 / -20.9). Each mean is printed with its CI endpoints above the interval, e.g. "+47.1 (+12.9 to +85.7)". Source `agent_eval.json` `paired`. Totals table under it: network station-minutes per arm (243,180 / 236,535 / 237,855 no bikes). Caption names the stand-in, the 4 invalid plans counted as no moves, retry fixed 6 of 10, and `replay_caveat` |
| Case inspector | selectbox over 28 moments (invalid LLM moments tagged in the option text); hits for the four methods, network no-bike minutes per arm, then the **recorded gpt-4.1 case, read-only** (D4): attempts with validator reasons, rationale, trace link. No Approve or Reject |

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

Filter: `st.segmented_control` over `event`. Every row carries the proposal id it belongs to. Only real events: proposals from Ask (and greedy fallbacks), and Approve or Reject clicks. Recorded evaluation answers never appear here (D4). Empty state: "No events yet. Rows appear when a plan is proposed on the Plan tab and when someone approves or rejects it."

## 1280x800

1. `Timestral-123M` and `ClickHouse` chips hide; model and Langfuse chips stay.
2. Plan: the decision row starts at about y=520, above the fold (checked on `screens/1280/plan-proposed.png`).
3. Live: both tables (4 rows each) fit the first view.
4. Evaluation: the agent verdict box ends above y=800 (asserted).
5. Under 980 px the two columns stack, map first.

## Data check

`uv run python design/extract_data.py --check` recomputes these from the results files and
fails on any mismatch. A row with no reference value fails (round 2 let it pass). It checks
`data.js` against `results/`; what the browser shows is checked separately (Screen checks). 99 rows,
all passed on 2026-12-05 at 07:31:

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
| Live 05:04 | 0 new Vide, 0 new Plein; 26 empty; 45 no free dock = 29 full + 16 dock fault? | `data.js` live block (A3 snapshot) |
| What-if comparator | Mon 07:00 greedy 8,520; donor-emptied 15 | `agent_eval.parquet` |
| Touched stations | 12 (Mon 07:00), 11 (28 Nov 12:00), 11 (30 Nov 12:00) | LLM moves in `agent_eval.parquet` |
| Retried plan | Tue 1 Dec 07:00, 27 bikes | `agent_eval.parquet` |
| No-moves fixture note | fewest candidates 33 | `agent_eval.parquet` |
| Calibration title | raw mean 3.7%, observed 5.8% | `calibration.json` |
| Cohort footnote | 100 bike-positive rows outside `eligible` | `replay.parquet` |
| Alert glyph | 26 of Mon 07:00's 30 alerts below 50% | `replay.parquet` |

## Screen checks

`bash design/check_screens.sh` drives `wireframe.html` with agent-browser and exits 1 on any
failure (19 assertions, all passed on 2026-12-05 at 08:05). Displayed numbers are compared with
`design/display_refs.py`, which recomputes them from `results/` and never reads `data.js`:
446 of 840, 446 · 53%, 336 · 40%, 205 · 24%, 58 · 7%, error ratio 0.783 (CI 0.727 to 0.846),
gap CI 8.0 to 18.2, +47.1 (95% CI 12.9 to 85.7), -20.9 (95% CI -35.4 to -8.0), the chart labels
with their CI ends, 4 of 28 invalid, 22 of 30, 61 in the scored cohort, 450 to 15, and
9,045 no action · 8,610 this plan (receipt) and 9,045 / 8,520 / 8,610 (Evaluation summary). The app build should repeat them against Streamlit.

1. Default tab is Replay at Mon 30 Nov 07:00.
2. Replay text matches results (22 of 30, 61).
3. Evaluation text matches results (hits, ratio, CIs, +47.1, -20.9).
4. The reveal button opens Plan for the same moment, with no proposal yet.
5. Clicking every review control twice writes no proposal, decision or log row.
6. Approving the retried plan (phrase typed with spaces at the ends): header, receipt, what-if and log share one id, 27 bikes, one approval.
7. An uppercase phrase never enables Approve; Reject with the text "approve {id}" logs `rejected` and no approval.
8. Ask again makes a new id; a typed reason does not carry to another proposal or moment.
9. Friday fallback: greedy is its own proposal, says gpt-4.1 was rejected twice (not "No model key"), stays on Friday, and shows "25 min late".
10. No legal moves says 0 once; Timeout, HTTP error and Tracing error have no Approve and no trace link; the Mistral preview has no Approve.
11. D5: with Langfuse off, Ask is disabled with the planning-off message and no Approve exists.
16. D6: a second example of the same recorded case shows no trace link ("trace link appears after a real run"); the example label stays on the receipt and on all 3 log rows.
17. Friday greedy receipt: only "no action · this plan", never a gpt-4.1 or greedy comparator.
18. Retry timeout: attempt 1 with its reason, then "no answer (timeout after 120 s)", and never "not called".
19. The replay control bar stays on screen after scrolling 700 px.
12. Approved receipt: 450 to 15, the network line and the timing assumption end above y=800 at 1280x800.
13. Evaluation opened from a receipt: the moment summary (Friday) and the verdict end above y=800.
14. The same at 1440x900.
15. Live: the real clock shows the expired state, and Try again stays on the real clock.

**Mutation proof.** `bash design/check_mutation.sh` copies the page to a temp folder, changes
`data.js` (446 hits to 111; +47.1 to 0) and requires `check_screens.sh` to fail on each copy.
Run on 2026-12-05: 2 of 2 mutants caught.

Correction to round 1: the replay screen's "62 ran out" came from a separate Timestral run;
the frozen run says 61, and the wireframe now shows 61.
