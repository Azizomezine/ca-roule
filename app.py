"""Vide/Plein dashboard.

    uv run streamlit run app.py

Replays the held-out week (results/replay.parquet from the backtest): pick a moment,
see which stations Timestral says will run empty, ask the agent for truck moves,
approve or reject them as the dispatcher, then reveal what really happened and what
the moves would have changed.
"""

from __future__ import annotations

import json
import os

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pydeck as pdk
import streamlit as st

from videplein import agent, approval, risk, simulate, tracing
from videplein import config as C
from videplein.store import Store

st.set_page_config(page_title="Vide/Plein", page_icon="🚲", layout="wide")
BASEMAP = "https://basemaps.cartocdn.com/gl/positron-gl-style/style.json"
PARIS = pdk.ViewState(latitude=48.8606, longitude=2.3456, zoom=11.3, pitch=0)
OURS, BASE, BASE_LIGHT = "#e63946", "#8d99ae", "#c9ced6"
PAIR_COLOURS = ("#e63946", "#1d6fd6", "#2a9d8f", "#f4a261")
DEFAULT_MOMENT = pd.Timestamp("2026-11-30 07:00", tz=C.TZ)  # a weekday morning rush


@st.cache_resource
def store() -> Store:
    s = Store(C.DB_PATH)
    if s.df("SELECT count() AS n FROM vp.status_15m").n[0] == 0:
        s.load()
    return s


@st.cache_resource
def grid_and_stations():
    s = store()
    return s.matrix(), s.stations()


@st.cache_data
def replay_rows() -> pd.DataFrame | None:
    p = C.RESULTS / "replay.parquet"
    return pd.read_parquet(p) if p.exists() else None


@st.cache_data
def backtest_summary() -> dict | None:
    p = C.RESULTS / "backtest.json"
    return json.loads(p.read_text()) if p.exists() else None


def colours(df: pd.DataFrame, reveal: bool) -> list[list[int]]:
    out = []
    for pe, pf, went in zip(df.p_empty_60, df.p_full_60, df.went_empty_60):
        if reveal and went:
            out.append([20, 20, 20, 230])
        elif pe >= 0.3:
            out.append([230, 57, 70, int(90 + 165 * min(pe, 1))])
        elif pf >= 0.3:
            out.append([29, 111, 214, int(90 + 165 * min(pf, 1))])
        else:
            out.append([150, 150, 150, 70])
    return out


def station_layer(df: pd.DataFrame, reveal: bool) -> pdk.Layer:
    d = pd.DataFrame({"name": df.name, "lat": df.lat, "lon": df.lon, "bikes_now": df.bikes_now.astype(int),
                      "color": colours(df, reveal), "radius": np.clip(df.capacity, 10, 70) * 1.4,
                      "pe": (df.p_empty_60 * 100).round().astype(int), "q50": df.q50_60.round(1)})
    return pdk.Layer("ScatterplotLayer", d, get_position="[lon, lat]", get_fill_color="color",
                     get_radius="radius", pickable=True, stroked=False)


def flagged_layer(df: pd.DataFrame) -> pdk.Layer:
    return pdk.Layer("ScatterplotLayer", df[["lat", "lon"]], get_position="[lon, lat]", get_radius=95, filled=False,
                     stroked=True, get_line_color=[255, 170, 0, 255], line_width_min_pixels=2)


def arc_layer(moves: pd.DataFrame) -> pdk.Layer:
    cols = ["from_lat", "from_lon", "to_lat", "to_lon", "from_name", "to_name", "bikes"]
    return pdk.Layer("ArcLayer", moves[cols], get_source_position="[from_lon, from_lat]",
                     get_target_position="[to_lon, to_lat]", get_source_color=[29, 111, 214, 255],
                     get_target_color=[230, 57, 70, 255], get_width=4, pickable=True)


TOOLTIP = {"html": "<b>{name}</b><br/>bikes now: {bikes_now}<br/>in 60 min (median): {q50}"
                   "<br/>P(empty within 60 min): {pe}%", "style": {"fontSize": "12px"}}

# --------------------------------------------------------------------------------------

rows = replay_rows()
st.title("Vide/Plein")
st.caption("Timestral forecasts every Velib' station two hours ahead. Mistral Large 4 proposes truck moves. "
           "A dispatcher approves before anything moves.")
if rows is None:
    st.error("No results yet. Run `uv run python -m videplein backtest` first (about 20 minutes).")
    st.stop()

origins = sorted(rows.origin.unique())
label = {o: pd.Timestamp(o).tz_convert(C.TZ).strftime("%a %d %b, %H:%M") for o in origins}
with st.sidebar:
    st.subheader("Replay the held-out week")
    origin = st.select_slider("Moment", options=origins, value=next((o for o in origins if pd.Timestamp(o) == DEFAULT_MOMENT), origins[0]),
                              format_func=lambda o: label[o])
    reveal = st.toggle("Reveal what happened next", value=False,
                       help="Black dots: stations that really hit zero bikes within the hour.")
    st.divider()
    _, llm_label = agent.default_llm()
    has_langfuse = bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"))
    st.write(("✅" if llm_label == C.LLM_MODEL else "⚠️") + " LLM: " + {
        C.LLM_MODEL: C.LLM_MODEL, "stub-greedy": "offline stub (greedy plan)"}.get(
        llm_label, f"{llm_label} (stand-in for Mistral)"))
    st.write(("✅" if has_langfuse else "⚠️") + " Langfuse tracing " + ("on" if has_langfuse else "off"))
    st.write(f"Forecast: {C.MODEL_ID.split('/')[-1]}, CPU, 14-day context")

o_ts = pd.Timestamp(origin).tz_convert(C.TZ)
cur = rows[rows.origin == origin].reset_index(drop=True)
elig = cur[cur.eligible]
flag = elig.sort_values("p_empty_60", ascending=False).head(C.ALERT_BUDGET)
hits = int(flag.went_empty_60.sum())

k = st.columns(6)
k[0].metric("Stations forecast", f"{len(cur):,}")
k[1].metric("Already empty now", int((cur.bikes_now == 0).sum()))
k[2].metric("Likely empty within 1 h", int((elig.p_empty_60 >= 0.5).sum()))
k[3].metric("Likely full within 1 h", int(((cur.p_full_60 >= 0.5) & (cur.docks_now > 0)).sum()),
            help="Plein: no free dock to return a bike.")
k[4].metric("Flagged for the dispatcher", len(flag))
k[5].metric("Flagged that really emptied", f"{hits} / {len(flag)}" if reveal else "hidden",
            help="Revealed by the toggle in the sidebar.")

tab_map, tab_agent, tab_bt, tab_log = st.tabs(["Forecast map", "Agent and approval", "Backtest", "Action log"])

with tab_map:
    left, right = st.columns([3, 2])
    with left:
        st.pydeck_chart(pdk.Deck(layers=[station_layer(cur, reveal), flagged_layer(flag)], initial_view_state=PARIS,
                                 map_style=BASEMAP, tooltip=TOOLTIP), height=560)
        st.caption("Red: likely to run empty within the hour (darker = more likely). Blue: likely full. "
                   "Orange ring: the 30 stations flagged for the dispatcher." +
                   (" Black: really hit zero bikes." if reveal else ""))
    with right:
        st.markdown(f"**{label[origin]}**: the 30 stations most likely to run empty in the next hour")
        show = flag[["name", "bikes_now", "q50_60", "p_empty_60", "minutes_to_empty"]].rename(columns={
            "name": "station", "bikes_now": "bikes now", "q50_60": "median in 60 min",
            "p_empty_60": "P(empty ≤60 min)", "minutes_to_empty": "empty in (min)"})
        if reveal:
            show["really emptied"] = np.where(flag.went_empty_60, "yes", "no")
        st.dataframe(show.round(2), hide_index=True, height=520, use_container_width=True)

with tab_agent:
    st.markdown(f"**{label[origin]}**. The planner lists every possible move (a donor with spare bikes "
                f"within {C.DONOR_RADIUS_M} m of a flagged station). The model only chooses among them and "
                f"explains; a validator re-checks every number. Budget: {C.TRUCKS} trucks × "
                f"{C.STOPS_PER_TRUCK} stops.")
    snap = agent.Snapshot.from_risk(o_ts, cur)
    st.caption(f"{len(snap.candidates)} candidate moves at this moment.")
    key = f"plan-{origin}"
    if st.button("Ask the agent for a plan", type="primary"):
        tracer = tracing.from_env()
        with st.spinner("Agent running…"):
            res = agent.propose(store(), tracer, o_ts, snap=snap, allow_untraced=True)
        st.session_state[key] = {"res": res, "tracer": tracer}
    entry = st.session_state.get(key)
    if entry:
        res, tracer = entry["res"], entry["tracer"]
        if res["status"] != "proposed":
            st.error(f"The guardrail rejected the model's answer: {res.get('reason')}")
        else:
            mv = agent.moves_frame(res["moves"], cur)
            a, b = st.columns([3, 2])
            with a:
                st.pydeck_chart(pdk.Deck(layers=[station_layer(cur, False), arc_layer(mv)], initial_view_state=PARIS,
                                         map_style=BASEMAP, tooltip={"text": "{bikes} bikes: {from_name} → {to_name}"}),
                                height=460)
            with b:
                st.markdown(f"**Plan `{res['id']}`** by `{res['llm_model']}`, confidence **{res['confidence']}**")
                st.write(res["rationale"])
                st.dataframe(mv[["bikes", "from_name", "to_name", "distance_m", "to_p_empty_60", "from_p_full_60"]].rename(columns={
                    "from_name": "from", "to_name": "to", "distance_m": "m", "to_p_empty_60": "to P(empty)",
                    "from_p_full_60": "from P(full)"}),
                    hide_index=True, use_container_width=True)
                if res.get("trace_url"):
                    st.link_button("Open the Langfuse trace", res["trace_url"])
                elif not res.get("traced"):
                    st.caption("Untraced run: Langfuse keys are not set.")

            st.divider()
            st.markdown("**Dispatcher decision.** Nothing moves without this.")
            status = store().status(res["id"])
            if status == "proposed":
                c1, c2, c3 = st.columns([2, 3, 1])
                who = c1.text_input("Dispatcher name", key=f"who-{res['id']}")
                typed = c2.text_input(f"Type `{approval.confirmation_phrase(res['id'])}` to approve, anything else rejects",
                                      key=f"typed-{res['id']}")
                if c3.button("Submit", key=f"go-{res['id']}"):
                    try:
                        decision = approval.decide(store(), res["id"], who, typed)
                        tracer.score(res.get("trace_id"), "human_decision", decision, comment=f"by {who}")
                        tracer.flush()
                        st.rerun()
                    except approval.ApprovalError as err:
                        st.error(str(err))
            else:
                st.info(f"Status: **{status}**")
            dry_key = f"dry-{res['id']}"
            if store().status(res["id"]) == "approved" and st.button("Dispatch (dry run)"):
                st.session_state[dry_key] = approval.execute(store(), res["id"])
                st.rerun()
            if dry_key in st.session_state:
                st.code(st.session_state[dry_key])
            if store().status(res["id"]) in ("approved", "executed_dry_run", "rejected"):
                st.divider()
                st.markdown("**What would these moves have changed?** Same recorded two hours, with and without the plan.")
                grid, stations = grid_and_stations()
                hist = grid.until(o_ts)
                sim = simulate.replay(grid, o_ts, res["moves"], risk.capacity(hist, stations))
                m1, m2, m3, m4 = st.columns(4)
                m1.metric("Minutes with zero bikes, without", sim["empty_min_without"])
                m2.metric("With the plan", sim["empty_min_with"],
                          delta=sim["empty_min_with"] - sim["empty_min_without"], delta_color="inverse")
                m3.metric("Minutes with no free dock", f"{sim['full_min_without']} → {sim['full_min_with']}",
                          help="Plein, at the same stations: delivered bikes take docks, removed bikes free them.")
                m4.metric("Donor minutes emptied by the plan", sim["donors_emptied_min"])
                if res.get("trace_id") and not st.session_state.get(f"scored-{res['id']}"):
                    st.session_state[f"scored-{res['id']}"] = True
                    tracer.score(res["trace_id"], "empty_minutes_avoided",
                                 float(sim["empty_min_without"] - sim["empty_min_with"]))
                    tracer.flush()
                row = {sid: i for i, sid in enumerate(grid.station_ids)}
                t = pd.date_range(o_ts, periods=C.HORIZON, freq=C.STEP)
                fig = go.Figure()
                for m, colour in zip(res["moves"][:4], PAIR_COLOURS):
                    i = row[m["to_id"]]
                    fig.add_scatter(x=t, y=sim["actual"][i], name=f"{m['to_name'][:22]}: real",
                                    mode="lines+markers", line=dict(color=colour))
                    fig.add_scatter(x=t, y=sim["after"][i], name=f"{m['to_name'][:22]}: with plan",
                                    line=dict(color=colour, dash="dash"))
                fig.update_layout(height=320, margin=dict(l=10, r=10, t=10, b=10), yaxis_title="bikes",
                                  legend=dict(font=dict(size=10)))
                st.plotly_chart(fig, use_container_width=True)
                st.caption("Approximation: a stop shifts the station's recorded curve by the bikes delivered "
                           "(capped at capacity; donors floored at zero). It ignores riders who would have "
                           "taken the extra bikes.")

with tab_bt:
    bt = backtest_summary()
    if bt is None:
        st.warning("results/backtest.json is missing.")
    else:
        st.markdown(f"Held-out week **{bt['holdout'][0][:10]} to {bt['holdout'][1][:10]}**, {bt['origins']} "
                    f"forecast moments, {bt['stations']:,} stations. Protocol written before the first run "
                    f"(PROTOCOL.md, sha256 `{bt['protocol_sha256'][:12]}`). Every row postdates Timestral's release.")
        a, b = st.columns(2)
        mae = bt["mae_by_horizon_min"]
        fig = go.Figure()
        for n, lab, colour in (("timestral", "Timestral-123M", OURS), ("persistence", "bikes stay the same", BASE),
                               ("seasonal_week", "same time last week", BASE_LIGHT)):
            fig.add_scatter(x=mae["minutes"], y=mae[n], name=lab, mode="lines+markers", line=dict(color=colour))
        fig.update_layout(height=340, xaxis_title="minutes ahead", yaxis_title="mean abs. error (bikes)",
                          margin=dict(l=10, r=10, t=30, b=10), title="Forecast error")
        a.plotly_chart(fig, use_container_width=True)
        ab = bt["alert_budget"]["methods"]
        names = {"timestral": "Timestral P(empty)", "persistence": "fewest bikes now",
                 "seasonal_week": "emptiest last week", "random": "random"}
        fig2 = go.Figure(go.Bar(x=[names[n] for n in names], y=[ab[n]["precision"] for n in names],
                                text=[f"{ab[n]['hits']} hits" for n in names], textposition="outside",
                                marker_color=[OURS, BASE, BASE_LIGHT, BASE_LIGHT]))
        fig2.update_layout(height=340, yaxis_title="share of flagged that really emptied", yaxis_range=[0, 1],
                           margin=dict(l=10, r=10, t=30, b=10),
                           title=f"Top {bt['alert_budget']['k_per_origin']} flagged per moment")
        b.plotly_chart(fig2, use_container_width=True)
        w = bt["what_if_greedy_plan"]
        c = st.columns(4)
        c[0].metric("60-min error vs 'stay the same'", f"×{bt['mae60_ratio_vs_persistence']}")
        c[1].metric("q10–q90 interval coverage", f"{bt['coverage_q10_q90']:.0%}", help="nominal 80%")
        c[2].metric("Zero-bike minutes, greedy plan", f"{w['empty_min_without']:,} → {w['empty_min_with']:,}")
        c[3].metric("Pass line (fixed in advance)", "passed" if bt["pass_line"]["passed"] else "not passed",
                    help=bt["pass_line"]["rule"])

with tab_log:
    ev = store().events()
    if ev.empty:
        st.caption("No actions yet.")
    else:
        ev = ev.assign(ts=pd.to_datetime(ev.ts, utc=True).dt.tz_convert(C.TZ).dt.strftime("%d %b %H:%M:%S"))
        st.dataframe(ev.rename(columns={"ts": "time (Paris)"}), hide_index=True, use_container_width=True)
