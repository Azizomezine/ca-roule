# Five-minute demo script

Follows the organizers' demo order (slide 12): trigger, orchestrator plan, SQL and forecast call, decision with its range, Langfuse trace. Dashboard: `uv run streamlit run app.py`, then the Plan tab. One "Ask Mistral Large 4" takes about 50 to 75 s, so start it before you begin talking, or show a plan already on screen.

## 0. One line (10 s)

Every weekday morning about 600 of Paris's 1,500 Velib' stations hit zero bikes. Vide/Plein forecasts every station two hours ahead with Timestral, lets Mistral Large 4 agents plan truck moves, and nothing moves until a dispatcher approves.

## 1. The trigger (30 s)

Replay tab, Monday 30 November, 07:00, a moment from the held-out week. Timestral has forecast all 1,285 stations; red stations will probably run empty within the hour. Say how many stations are above 50% (the orchestrator's brief quotes it, e.g. 29).

## 2. The orchestrator's plan and who does each step (60 s)

Plan tab, "Ask Mistral Large 4". Read the agents panel top to bottom:

1. Forecast agent (code): ClickHouse history, Timestral, risk table, every legal truck move (75 at this moment).
2. Orchestrator (Large 4): decides how many of the 6 truck stops to use and briefs the others.
3. Drafter (Large 4): picks moves from the legal list only; a code validator rejects anything illegal and sends the reason back once.
4. Critic (Large 4): checks the plan against the forecast and can send it back once.
5. You: type `approve <id>`. Execution is a dry run.

The model never computes a number: code lists the legal moves and their sizes, the model chooses.

## 3. The SQL and the forecast call (45 s)

Open "SQL and forecast call" under the agents panel: the ClickHouse query that cut the history strictly before 07:00, the stored forecast it read, and the Timestral parameters (model, revision, context, horizon, quantiles, number of series). Every forecast is stored in ClickHouse with its run id and model.

## 4. The decision with its range (45 s)

Truck table. Read one row: "Duhamel: Timestral says 0 bikes in 60 minutes (0 to 1). 5 bikes keep it stocked at the median, and in the fast-drain case." Point at "leave by 07:02, every drop before its deadline". Then approve with your name and the exact phrase; show the what-if replay: minutes with zero bikes at the touched stations, with and without the plan, and the donor minutes the plan emptied.

## 5. The Langfuse trace (30 s)

Click "Langfuse trace": one trace per run, one span per agent, every prompt, every validator check, tokens, latency (about 50 to 75 s) and cost (about $0.02 to $0.03 a run).

## 6. Evidence and honest misses (60 s)

Evaluation tab:
- Held-out week (28 Nov to 4 Dec, after Timestral's release), 28 moments, pass line written in PROTOCOL.md before the run: of the top 30 stations flagged at each moment, 446 of 840 really emptied within the hour, against 336 for "bikes stay the same", 205 for "same time last week" and 58 for random. Error at 60 minutes is 0.78 of the persistence baseline (95% CI 0.73 to 0.85).
- Calibration: raw risk scores understate emptying (3.7% predicted vs 5.8% observed); an isotonic fit on the week before cuts calibration error from 0.021 to 0.002.
- The miss, said plainly: on the same 28 moments the Large 4 agents still leave slightly more empty-station minutes than a plain greedy rule (+27 per moment, down from +85 before we gave them the greedy plan as a floor), but they relieve full stations better (18 fewer no-dock minutes per moment) and produced a valid plan at all 28 moments.

## 7. What we built today (15 s)

The forecasting, backtest and first dashboard were built before 10:30; everything listed in README "Built during the event" was built today.
