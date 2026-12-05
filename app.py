"""Vide/Plein dashboard (design/SPEC.md, round 5).

    uv run streamlit run app.py

Replay last week (default): one frozen backtest run, reveal what happened step by step.
Plan and approve: a fresh agent run for the replayed moment, approved or rejected by a named
dispatcher. Evaluation: the frozen backtest and the three-arm agent evaluation. Live now:
Timestral on the current Paris feed. Action log: every proposal and decision.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import httpx
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pydeck as pdk
import streamlit as st

from videplein import agent, approval, daily_plan, live, planner, risk, simulate, tracing
from videplein import config as C
from videplein.store import Store

st.set_page_config(page_title="Ça Roule", page_icon="🚲", layout="wide")

FROZEN = "20261205T045046Z-663b8c"  # results/backtest.json run_id
DEFAULT_MOMENT = pd.Timestamp("2026-11-30 07:00", tz=C.TZ)
VIDE, PLEIN, ACTION, INK = "#d6393a", "#1f6fd1", "#1b3a6b", "#15171c"
# Atlas frame: every Velib' station (2.165 to 2.538 E, 48.743 to 48.958 N) plus a small margin,
# cut into 10 columns (A to J) and 8 rows (1 to 8): squares of about 2.8 x 3.1 km.
LO0, LO1, LA0, LA1 = 2.158, 2.545, 48.737, 48.964
COLS, NROWS = "ABCDEFGHIJ", 8
# Map palette "radar": dark streets, red radar rings for Vide, cyan for Plein, green for donors and trucks.
R_RED, R_CYAN, R_GREEN, R_GOLD = [255, 70, 70], [60, 220, 255], [80, 255, 170], [255, 230, 120]
R_LINE, R_DOT = [70, 170, 220], [90, 110, 130]
KEY_VIDE, KEY_PLEIN, KEY_GREEN = "#e53935", "#0fa3c7", "#1fae6e"  # legend glyphs, readable on the light page
MIN_ZOOM, MAX_ZOOM = 9.3, 16  # deck.gl zoom (512 px tiles): 9.5 fits the whole atlas frame in a 600 x 400 map
PARIS_LAT, PARIS_LON, PARIS_ZOOM = 48.8566, 2.3433, 10.4  # opening view: Paris intra-muros
# The camera cannot leave the atlas frame and its margin band (deck.gl MapState maxBounds).
MAX_BOUNDS = [[LO0 - .02, LA0 - .012], [LO1 + .02, LA1 + .012]]
STEPS = {0: "Forecast", 2: "+30 min", 4: "+60 min, result", 8: "+2 h"}
TABS = ["Replay last week", "Plan and approve", "28M daily replay", "Evaluation", "Live now", "Action log"]

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Archivo:wght@400;500;600;700;800&display=swap');
html, body, [class*="css"], .stMarkdown, button, input, select { font-family: 'Archivo', sans-serif; }
.stApp { background: #e9ecf0; }
header[data-testid="stHeader"] { display:none; }
.stTabs [data-baseweb="tab"] p { font-size:16px; font-weight:600; }
.block-container { padding-top: 1rem; max-width: 1400px; }
.vp-top { display:flex; align-items:center; gap:10px; justify-content:space-between; margin-bottom:-6px; }
.vp-brand { font-weight:800; font-size:21px; color:#15171c; }
.chip { display:inline-block; padding:3px 11px; border-radius:999px; border:1px solid #c9ced6; background:#fff;
        font-size:13px; font-weight:600; margin-left:6px; color:#15171c; }
.chip.warn { background:#fff4d6; color:#6b4a00; border-color:#e6c76a; }
.chip.ok { color:#1d6b35; }
@media (max-width: 1360px) { .chip.wide { display:none; } }
.lead { font-size:26px; font-weight:700; line-height:1.25; color:#15171c; margin:2px 0 4px 0; }
.sub { color:#4a505c; font-size:15px; margin-bottom:6px; }
.prov { border-left:4px solid #e0b84a; background:#fff; padding:8px 12px; font-size:13.5px; color:#2a2e36; }
.card { background:#fff; border:1px solid #d9dde3; border-radius:8px; padding:12px 14px; margin-bottom:8px; }
.stamp { display:inline-block; border:2px solid #15171c; border-radius:4px; padding:1px 8px; font-size:12px;
         font-weight:800; letter-spacing:.06em; text-transform:uppercase; margin-left:6px; }
.stamp.ok { color:#1d6b35; border-color:#1d6b35; } .stamp.bad { color:#b3261e; border-color:#b3261e; }
.tag { display:inline-block; background:#fff4d6; color:#6b4a00; border:1px dashed #c99a2e; font-size:11.5px;
       font-weight:700; padding:0 6px; text-transform:uppercase; letter-spacing:.04em; }
.sq { display:inline-block; background:#15171c; color:#fff; font-weight:700; font-size:12px; border-radius:3px;
      padding:1px 5px; margin-right:6px; }
.receipt-ok { background:#e8f5ec; border:1px solid #9fd0ae; border-radius:6px; padding:10px 12px; color:#173d23; }
.receipt-bad { background:#fdecec; border:1px solid #eaa6a6; border-radius:6px; padding:10px 12px; color:#5c1414; }
.big { font-size:34px; font-weight:800; color:#15171c; }
.late { color:#b3261e; font-weight:700; }
.att { font-size:14px; margin:3px 0; } .muted { color:#5f6673; font-size:13px; }
.clamp { display:-webkit-box; -webkit-line-clamp:3; -webkit-box-orient:vertical; overflow:hidden; font-style:italic; }
.verdict { background:#fff; border:1px solid #d9dde3; border-radius:8px; padding:12px 14px; height:100%; font-size:14px; }
.pill { display:inline-block; background:#fff4d6; color:#6b4a00; border-radius:999px; padding:1px 10px; font-weight:700; font-size:12.5px; }
</style>
""", unsafe_allow_html=True)


# ---------------------------------------------------------------- data ---------------

@st.cache_resource
def store() -> Store:
    s = Store.configured()
    if s.df("SELECT count() AS n FROM vp.risk_60 WHERE run_id = '" + FROZEN + "'").n[0] == 0:
        s.import_results()
    return s


@st.cache_resource
def tracer() -> tracing.Tracer:
    return tracing.from_env()


@st.cache_resource
def grid_and_stations():
    s = store()
    return s.matrix(), s.stations()


@st.cache_data
def backtest() -> dict:
    return json.loads((C.RESULTS / "backtest.json").read_text())


@st.cache_data
def agent_eval() -> tuple[dict, pd.DataFrame]:
    return json.loads((C.RESULTS / "agent_eval.json").read_text()), pd.read_parquet(C.RESULTS / "agent_eval.parquet")


@st.cache_data
def calibration() -> dict:
    return json.loads((C.RESULTS / "calibration.json").read_text())


@st.cache_data
def paris_outlines() -> list[dict]:
    text = (C.ROOT / "design" / "paris.js").read_text()
    return json.loads(text[text.index("["): text.rindex("]") + 1])


@st.cache_data
def origins() -> list[pd.Timestamp]:
    return store().origins("holdout", run_id=FROZEN)


@st.cache_data
def risk_at(origin: pd.Timestamp) -> pd.DataFrame:
    return store().risk_at(origin, run_id=FROZEN)


@st.cache_data
def replay_sql(origin: pd.Timestamp) -> list[dict]:
    """The SQL behind the replayed numbers at `origin`, as Store executes it."""
    return store().replay_sql(origin, FROZEN, risk_at(origin).station_id.to_numpy())


@st.cache_data
def band(origin: pd.Timestamp, ids: tuple) -> pd.DataFrame:
    rows = store().band(origin, list(ids), run_id=FROZEN)
    archive = C.RESULTS / "forecast_steps.parquet"
    if rows.empty and ids and archive.is_file() and backtest().get("run_id") == FROZEN:
        rows = pd.read_parquet(
            archive, columns=[*rows.columns, "step"],
            filters=[("origin", "==", origin), ("station_id", "in", list(ids))],
        ).sort_values(["station_id", "step"]).drop(columns="step")
    return rows


def per_origin(origin: pd.Timestamp) -> dict:
    return next(p for p in backtest()["per_origin"] if pd.Timestamp(p["origin"]) == origin)


def square(lat, lon) -> str:
    if lat is None or lon is None or pd.isna(lat) or pd.isna(lon):
        return ""
    c = int((lon - LO0) / (LO1 - LO0) * len(COLS))
    r = int((LA1 - lat) / (LA1 - LA0) * NROWS)
    return f"{COLS[min(max(c, 0), len(COLS) - 1)]}{min(max(r, 0), NROWS - 1) + 1}"


def hm(t: pd.Timestamp) -> str:
    return pd.Timestamp(t).tz_convert(C.TZ).strftime("%H:%M")


def moment(t: pd.Timestamp) -> str:
    return pd.Timestamp(t).tz_convert(C.TZ).strftime("%a %-d %b, %H:%M")


def model_label(name: str | None) -> str:
    name = name or ""
    if name.startswith("mistral"):
        return "Mistral Large 4"
    if name.startswith("openai:"):
        return f"OpenAI {name.split(':', 1)[1]} (stand-in for Mistral Large 4)"
    if name in ("stub-greedy", "greedy rule"):
        return "greedy rule, no model"
    return name


# ---------------------------------------------------------------- map ----------------

def base_layers() -> list[pdk.Layer]:
    arr = pd.DataFrame({"path": [a["p"] for a in paris_outlines()]})
    lines = []
    nc = len(COLS)
    for k in range(nc + 1):
        lo = LO0 + (LO1 - LO0) * k / nc
        lines.append([[lo, LA0], [lo, LA1]])
    for k in range(NROWS + 1):
        la = LA1 - (LA1 - LA0) * k / NROWS
        lines.append([[LO0, la], [LO1, la]])
    labels = [{"t": COLS[k], "pos": [LO0 + (LO1 - LO0) * (k + .5) / nc, LA1 + .005]} for k in range(nc)]
    labels += [{"t": str(k + 1), "pos": [LO0 - .007, LA1 - (LA1 - LA0) * (k + .5) / NROWS]} for k in range(NROWS)]
    page = [[LO0, LA0], [LO1, LA0], [LO1, LA1], [LO0, LA1]]
    band = [[LO0 - .02, LA0 - .012], [LO1 + .02, LA0 - .012], [LO1 + .02, LA1 + .012], [LO0 - .02, LA1 + .012]]
    return [
        # Dark margin band so the grid letters read; the page itself is clear over the dark streets.
        pdk.Layer("PolygonLayer", [{"poly": [band, page]}], get_polygon="poly",
                  get_fill_color=[10, 14, 20, 235], stroked=False),
        pdk.Layer("PathLayer", pd.DataFrame({"path": lines}), get_path="path", get_color=R_LINE + [28],
                  width_min_pixels=1),
        pdk.Layer("PathLayer", arr, get_path="path", get_color=R_LINE + [80], width_min_pixels=1),
        pdk.Layer("TextLayer", labels, get_position="pos", get_text="t", get_size=12, get_color=[130, 170, 200]),
    ]


def marks(df: pd.DataFrame, calm: bool) -> list[pdk.Layer]:
    """Shared marks: Vide red dot, Plein blue ring, paler for 20 to 50%, hidden below 20%."""
    pe, pf = df.p_empty_60.to_numpy(), df.p_full_60.to_numpy()
    d = df[["lat", "lon", "name"]].copy()
    d["kind"] = np.where(pe >= .5, "vide", np.where(pf >= .5, "plein", np.where(pe >= .2, "vide_pale",
                         np.where(pf >= .2, "plein_pale", "calm"))))
    out = []
    v = d[d.kind == "vide"]
    vp = d[d.kind == "vide_pale"]
    p = d[d.kind == "plein"]
    pp = d[d.kind == "plein_pale"]
    out.append(pdk.Layer("ScatterplotLayer", v, get_position="[lon, lat]", get_fill_color=[255, 40, 40, 70],
                         get_radius=1, radius_min_pixels=11))
    out.append(pdk.Layer("ScatterplotLayer", vp, get_position="[lon, lat]", get_fill_color=R_RED + [130],
                         get_radius=1, radius_min_pixels=2.5, pickable=True))
    out.append(pdk.Layer("ScatterplotLayer", v, get_position="[lon, lat]", get_fill_color=[255, 110, 110, 255],
                         get_radius=1, radius_min_pixels=3.5, pickable=True))
    for r, a in ((9, 200), (18, 90)):  # radar rings around Plein
        out.append(pdk.Layer("ScatterplotLayer", p, get_position="[lon, lat]", filled=False, stroked=True,
                             get_line_color=R_CYAN + [a], line_width_min_pixels=1, get_radius=1, radius_min_pixels=r))
    out.append(pdk.Layer("ScatterplotLayer", pp, get_position="[lon, lat]", filled=False, stroked=True,
                         get_line_color=R_CYAN + [140], line_width_min_pixels=1.2,
                         get_radius=1, radius_min_pixels=4, pickable=True))
    out.append(pdk.Layer("ScatterplotLayer", p, get_position="[lon, lat]", get_fill_color=R_CYAN + [255],
                         get_radius=1, radius_min_pixels=3, pickable=True))
    if calm:
        out.append(pdk.Layer("ScatterplotLayer", d[d.kind == "calm"], get_position="[lon, lat]",
                             get_fill_color=R_DOT + [120], get_radius=1, radius_min_pixels=1.3, pickable=True))
    return out


def diamond(lat: float, lon: float) -> pdk.Layer:
    dl, dn = .0045, .003
    poly = [[lon, lat + dn], [lon + dl, lat], [lon, lat - dn], [lon - dl, lat]]
    return pdk.Layer("PolygonLayer", [{"poly": poly}], get_polygon="poly", filled=False, stroked=True,
                     get_line_color=R_GOLD, line_width_min_pixels=2.5)


def deck(layers: list, view: pdk.ViewState | None = None, height: int = 400) -> None:
    view = view or pdk.ViewState(latitude=PARIS_LAT, longitude=PARIS_LON, zoom=PARIS_ZOOM)
    # Zoom out no further than the whole Velib' network, and never pan out of the Paris region.
    view.min_zoom, view.max_zoom, view.max_bounds = MIN_ZOOM, MAX_ZOOM, MAX_BOUNDS
    st.pydeck_chart(pdk.Deck(layers=base_layers() + layers, initial_view_state=view,
                             map_style=pdk.map_styles.CARTO_DARK_NO_LABELS,
                             tooltip={"text": "{name}"}), height=height)


def map_key(items: list[tuple[str, str]], calm_key: str | None = None) -> bool:
    v, p, g = KEY_VIDE, KEY_PLEIN, KEY_GREEN
    glyph = {"vide": f"<span style='color:{v}'>●</span>", "plein": f"<span style='color:{p}'>◎</span>",
             "pale": "<span style='color:#f19a9a'>●</span>", "alert": f"<span style='color:{v}'>◎</span>",
             "hit": "<span style='color:#9aa3b2'>◉</span>", "dot": "<span style='color:#9aa3b2'>•</span>",
             "sel": "<span style='color:#c9a400'>◇</span>", "sqr": "<span style='color:#9aa3b2'>■</span>",
             "truck": f"<span style='color:{g}'>━</span>"}
    row = " &nbsp; ".join(f"{glyph[g]} {t}" for g, t in items)
    if calm_key is None:
        st.markdown(f"<div class='muted'>{row}</div>", unsafe_allow_html=True)
        return False
    a, b = st.columns([4, 1.4])
    a.markdown(f"<div class='muted'>{row}</div>", unsafe_allow_html=True)
    return b.checkbox("Show stations below 20%", key=calm_key)


# ---------------------------------------------------------------- state --------------

ss = st.session_state
ss.setdefault("origin", DEFAULT_MOMENT)
ss.setdefault("step", 0)
ss.setdefault("plan", {})
ss.setdefault("eval_from", None)


def review_plan(origin):
    ss["origin"] = origin
    ss["tab"] = "Plan and approve"


def compare(origin):
    ss["origin"] = origin
    ss["eval_from"] = "plan"
    ss["eval_pick"] = origin
    ss["tab"] = "Evaluation"


def to_tab(name):
    ss["tab"] = name


def pick_origin():
    ss["origin"] = ss["origin_w"]
    ss["step"] = 0
    ss.pop("sel", None)


def pick_step():
    if ss.get("step_w") is not None:
        ss["step"] = ss["step_w"]


# ---------------------------------------------------------------- frame --------------

llm_fn, llm_name = agent.default_llm()
if llm_name.startswith("mistral"):
    model_chip = "<span class='chip'>Mistral Large 4</span>"
elif llm_name.startswith("openai:"):
    model_chip = f"<span class='chip warn'>⚠ OpenAI {llm_name.split(':', 1)[1]}, stand-in for Mistral</span>"
else:
    model_chip = "<span class='chip warn'>⚠ No model key: greedy rule</span>"
lf_chip = ("<span class='chip ok'>✓ Langfuse on</span>" if tracer().enabled
           else "<span class='chip warn'>⚠ Langfuse off</span>")
header_model = "Timestral-28M" if ss.get("tab") == "28M daily replay" else "Timestral-123M"
st.markdown(f"<div class='vp-top'><span class='vp-brand'>🔴🔵 Ça Roule</span><span>"
            f"<span class='chip wide'>{header_model}</span><span class='chip wide'>ClickHouse</span>"
            f"{model_chip}{lf_chip}</span></div>", unsafe_allow_html=True)

replay_t, plan_t, daily_t, eval_t, live_t, log_t = st.tabs(
    TABS, default="Replay last week", on_change="rerun", key="tab"
)


@st.cache_data(ttl=60)
def daily_replay(issued: pd.Timestamp, number: int):
    snapshot, hourly = daily_plan.replay(store(), issued, number)
    return snapshot, daily_plan.scores(store(), hourly)


def daily_review(ledger: Store, result: dict, operator: str, phrase: str, *, judge: bool = False,
                 rejection: str = "") -> None:
    action_id = result["id"]
    mode = "judge simulation" if judge else "manual"
    trace_id = result.get("trace_id")
    trace_args = {"trace_context": {"trace_id": trace_id}} if trace_id else {}
    with tracer().observe("guardrail", "dispatcher.review", input={"mode": mode, "action_id": action_id},
                          **trace_args) as obs:
        if rejection:
            status = approval.reject(ledger, action_id, operator, rejection)
        else:
            status = approval.decide(ledger, action_id, operator, phrase)
        obs.update(output={"decision": status, "simulated": judge})
    if status == "approved":
        with tracer().observe("tool", "dispatch.dry_run", input={"mode": mode, "action_id": action_id},
                              **trace_args) as obs:
            receipt = approval.execute(ledger, action_id)
            obs.update(output={"receipt": receipt, "sent_to_trucks": False})
    score = "judge_simulation" if judge else "human_decision"
    tracer().score(trace_id, score, status)
    tracer().flush()


def daily_view():
    st.subheader("Timestral-28M daily replay")
    st.caption("Historical forecasts issued at 04:00 Paris time. Alerts are evaluated over three-hour blocks.")
    dates = daily_plan.origins(store())
    if not dates:
        st.info("No daily forecasts with station metadata are available in this database.")
        return
    c1, c2 = st.columns(2)
    issued = c1.selectbox("Forecast issued", dates, format_func=lambda t: t.strftime("%d %b %Y at %H:%M"))

    def block_label(number):
        begin = issued + pd.Timedelta(hours=3 * (number - 1) + 1)
        end = begin + pd.Timedelta(hours=3)
        return f"{begin:%H:%M}–{end:%H:%M}"

    number = c2.selectbox("Three-hour block", range(1, 9), format_func=block_label)
    snap, scores = daily_replay(issued, number)
    if not scores.empty:
        st.dataframe(scores, hide_index=True)
        st.caption("Scores use stations with observations in all three hours and apply the same thresholds to the observed stocks.")
    else:
        st.info("Complete observations are unavailable for this block.")
    st.write(f"{len(snap.candidates)} legal transfers from stocks observed at the start of the replay block.")
    judge = C.JUDGE_DEMO and st.toggle("Automatic judge simulation", value=True)
    if judge:
        st.caption("Simulated approval and dry-run receipt. This mode uses a separate action log.")
    if C.JUDGE_DEMO:
        if "daily_judge_log" not in ss:
            ss["daily_judge_log"] = Store()
        ledger = ss["daily_judge_log"]
    else:
        ledger = store()
    key = f"daily:{issued.isoformat()}:{number}:{'judge' if judge else 'manual'}"
    ready = bool(snap.candidates) and tracer().enabled and llm_name.startswith("mistral")
    if not ready and snap.candidates:
        st.info("Configure Mistral and Langfuse to request a traced plan.")
    label = "Run automatic judge demo" if judge else "Generate a test plan"
    if st.button(label, type="primary", key=f"ask:{key}", disabled=not ready):
        ss["plan"].pop(key, None)
        with st.spinner("Large 4 is drafting and validating the plan…"):
            try:
                result = agent.propose(
                    ledger, tracer(), snap.origin, snap=snap,
                    context={"purpose": "28M daily replay", "issued_at": str(issued), "block": number,
                             "approval_mode": "judge simulation" if judge else "manual"},
                )
                ss["plan"][key] = result
                if judge and result["status"] == "proposed":
                    daily_review(ledger, result, "Automated judge simulation",
                                 approval.confirmation_phrase(result["id"]), judge=True)
            except Exception as error:
                st.error(f"Planning failed ({type(error).__name__}).")
                if trace_url := tracer().trace_url(getattr(error, "trace_id", None)):
                    st.link_button("Open Langfuse trace", trace_url)
    result = ss["plan"].get(key)
    if not result:
        return
    if result.get("trace_url"):
        st.link_button("Open Langfuse trace", result["trace_url"])
    if result["status"] != "proposed":
        st.warning("The validator rejected the proposal.")
        return
    action_id = result["id"]
    st.success(f"Validated test plan · {len(result['moves'])} transfers")
    st.dataframe(pd.DataFrame(result["moves"])[["from_name", "to_name", "bikes", "distance_m"]], hide_index=True)
    events = ledger.events(action_id)
    status = str(events.event.iloc[-1])
    if status == "executed_dry_run":
        st.code(json.loads(events.payload.iloc[-1])["message"], language="text")
    elif status == "rejected":
        st.info("The dispatcher rejected this plan.")
    elif status == "proposed" and not judge:
        phrase = approval.confirmation_phrase(action_id)
        st.caption("A dispatcher must approve the proposal before the dry run.")
        operator = st.text_input("Dispatcher name", key=f"daily:operator:{action_id}")
        typed = st.text_input(f"Type {phrase} to approve", key=f"daily:phrase:{action_id}")
        reason = st.text_input("Reason for rejection", key=f"daily:reject-reason:{action_id}")
        c1, c2 = st.columns(2)
        if c1.button("Approve and simulate", key=f"daily:approve:{action_id}",
                     disabled=not operator.strip() or typed.strip() != phrase):
            daily_review(ledger, result, operator, typed)
            st.rerun()
        if c2.button("Reject proposal", key=f"daily:reject:{action_id}",
                     disabled=not operator.strip() or not reason.strip()):
            daily_review(ledger, result, operator, "", rejection=reason)
            st.rerun()


# ---------------------------------------------------------------- replay -------------

def replay_view():
    os_ = origins()
    origin = ss["origin"]
    if origin not in os_:
        origin = ss["origin"] = DEFAULT_MOMENT if DEFAULT_MOMENT in os_ else os_[0]
    step = ss["step"]
    with st.container(border=True):
        c1, c2, c3 = st.columns([1.3, 4, 1.2], vertical_alignment="center")
        c1.selectbox("Forecast moment", os_, index=os_.index(origin), format_func=moment, key="origin_w",
                     on_change=pick_origin)
        c2.segmented_control("Reveal", list(STEPS), default=step, key="step_w", on_change=pick_step,
                             format_func=lambda k: f"{hm(origin + pd.Timedelta(minutes=15 * k))} {STEPS[k]}",
                             label_visibility="collapsed")
        c3.markdown(f"<div class='big' style='text-align:right'>{hm(origin + pd.Timedelta(minutes=15 * step))}"
                    "</div>", unsafe_allow_html=True)

    rt = risk_at(origin)
    el = rt[rt.eligible].sort_values(["p_empty_60", "station_id"], ascending=[False, True])
    flagged = el.head(C.ALERT_BUDGET).copy()
    b = band(origin, tuple(int(i) for i in flagged.station_id))
    first_zero = b.groupby("station_id").actual.apply(
        lambda a: next((i + 1 for i, v in enumerate(a) if v == 0), 0))
    flagged["first_zero"] = flagged.station_id.map(first_zero).fillna(0).astype(int)
    flagged["sq"] = [square(la, lo) for la, lo in zip(flagged.lat, flagged.lon)]
    po = per_origin(origin)
    t0, t60 = hm(origin), hm(origin + pd.Timedelta(minutes=60))
    hits_so_far = int((flagged.went_empty_60 & (flagged.first_zero > 0) & (flagged.first_zero <= step)).sum())
    hits = int(flagged.went_empty_60.sum())

    if step >= 4:
        st.markdown(f"<div class='lead'>{hits} of 30 flagged stations ran out of bikes by {t60}. "
                    f"{po['positives']} ran out in the scored cohort.</div>", unsafe_allow_html=True)
        h = po["hits"]
        st.markdown(f"<div class='sub'>Picking the 30 with the fewest bikes caught {h['persistence']}; same time "
                    f"last week, {h['seasonal_week']}; a random 30, {h['random']}. 30 flags cannot catch all "
                    f"{po['positives']}.</div>", unsafe_allow_html=True)
        st.button("Review the plan for this moment", type="primary", on_click=review_plan, args=(origin,))
    else:
        st.markdown(f"<div class='lead'>30 stations flagged at {t0}. {hits_so_far} of 30 so far. "
                    f"Result at {t60}.</div>", unsafe_allow_html=True)
        st.markdown(f"<div class='sub'>Forecast scores were fixed at {t0}. The replay ranks the backtest's scored "
                    f"cohort, which keeps stations with bikes at {t0} and at least one reading in the next hour."
                    "</div>", unsafe_allow_html=True)

    left, right = st.columns([3, 2.2])
    sel = ss.get("sel")
    if sel not in set(flagged.station_id):
        sel = int(flagged.station_id.iloc[0])
    with right:
        with st.container(border=True):
            st.markdown(f"**The 30 flagged at {t0}** <span class='muted'>click a row for its forecast band</span>",
                        unsafe_allow_html=True)
            f4 = b[b.station_id.isin(flagged.station_id)].groupby("station_id").nth(3).set_index("station_id")

            def outcome(r):
                if r.went_empty_60 and 0 < r.first_zero <= step:
                    return f"✓ empty by {hm(origin + pd.Timedelta(minutes=15 * r.first_zero))}"
                if step >= 4:
                    return f"✓ empty by {t60}" if r.went_empty_60 else "⊗ did not"
                return "watching"

            table = pd.DataFrame({
                "Sq.": flagged.sq, "Station": flagged.name,
                t0: flagged.bikes_now.astype(int),
                f"{t60} fcst": [f"{f4.q10.get(i, np.nan):.0f} to {f4.q90.get(i, np.nan):.0f}"
                                for i in flagged.station_id],
                "outcome": [outcome(r) for r in flagged.itertuples()],
            })
            ev = st.dataframe(table, hide_index=True, height=300, on_select="rerun", selection_mode="single-row",
                              key=f"flagtable:{origin}", width="stretch",
                              column_config={"Sq.": st.column_config.TextColumn(width=36),
                                             "Station": st.column_config.TextColumn(width=140),
                                             t0: st.column_config.NumberColumn(width=44),
                                             f"{t60} fcst": st.column_config.TextColumn(width=62),
                                             "outcome": st.column_config.TextColumn(width=120)})
            rows = ev.selection.rows if ev and ev.selection else []
            if rows:
                sel = int(flagged.station_id.iloc[rows[0]])
                ss["sel"] = sel
        srow = flagged[flagged.station_id == sel].iloc[0]
        with st.container(border=True):
            st.markdown(f"<span class='sq'>{srow.sq}</span> **{srow['name']}**", unsafe_allow_html=True)
            sb = b[b.station_id == sel].reset_index(drop=True)
            ts = [origin] + [t + pd.Timedelta(minutes=15) for t in sb.target_ts]
            q10 = [srow.bikes_now] + list(sb.q10)
            q50 = [srow.bikes_now] + list(sb.q50)
            q90 = [srow.bikes_now] + list(sb.q90)
            act = [srow.bikes_now] + [v if k < step else None for k, v in enumerate(sb.actual)]
            fig = go.Figure()
            fig.add_scatter(x=ts, y=q10, line=dict(width=0), showlegend=False, hoverinfo="skip")
            fig.add_scatter(x=ts, y=q90, fill="tonexty", fillcolor="rgba(214,57,58,.15)", line=dict(width=0),
                            name="Forecast, 10 to 90%")
            fig.add_scatter(x=ts, y=q50, line=dict(color=VIDE, dash="dash"), name="Forecast, median")
            fig.add_scatter(x=ts, y=act, line=dict(color=INK, width=2.5), mode="lines+markers", name="Real bikes")
            fig.add_hline(y=0, line_color=VIDE, annotation_text="no bikes", annotation_position="bottom right")
            fig.add_hline(y=float(srow.capacity), line_color=PLEIN,
                          annotation_text=f"full: no free dock ({int(srow.capacity)})")
            fig.add_vline(x=origin + pd.Timedelta(minutes=60), line_dash="dot", line_color="#999")
            fig.update_layout(height=240, margin=dict(l=10, r=10, t=10, b=10), plot_bgcolor="#fff",
                              legend=dict(orientation="h", y=1.15), yaxis_title="bikes")
            st.plotly_chart(fig, width="stretch")
    with left:
        with st.container(border=True):
            calm = map_key([("vide", "Vide: 50% or more"), ("plein", "Plein: 50% or more, no free docks"),
                            ("pale", "Paler: 20 to 50%"), ("alert", "Top-30 alert (any score)"),
                            ("hit", "Alert, hit zero"), ("dot", "Ran out, not flagged"), ("sel", "Selected")],
                           calm_key="calm")
            others = rt[~rt.station_id.isin(flagged.station_id)]
            layers = marks(others, calm)
            hit_now = flagged.went_empty_60 & (((flagged.first_zero > 0) & (flagged.first_zero <= step)) | (step >= 4))
            # The 30 flags as radar contacts: a red glow, three fading rings, a gold core, #1 to #5 ranked.
            layers.append(pdk.Layer("ScatterplotLayer", flagged, get_position="[lon, lat]",
                                    get_fill_color=[255, 40, 40, 80], get_radius=1, radius_min_pixels=11))
            for r, a in ((8, 255), (15, 120), (23, 50)):
                layers.append(pdk.Layer("ScatterplotLayer", flagged, get_position="[lon, lat]", filled=False,
                                        stroked=True, get_line_color=R_RED + [a], line_width_min_pixels=1.5,
                                        get_radius=1, radius_min_pixels=r))
            layers.append(pdk.Layer("ScatterplotLayer", flagged, get_position="[lon, lat]",
                                    get_fill_color=R_GOLD + [255], get_radius=1, radius_min_pixels=3.5,
                                    pickable=True))
            # Hit zero: the core turns white and grows.
            layers.append(pdk.Layer("ScatterplotLayer", flagged[hit_now], get_position="[lon, lat]",
                                    get_fill_color=[255, 255, 255], get_radius=1, radius_min_pixels=6))
            rank = flagged.head(5).assign(lbl=[f"#{k}" for k in range(1, min(5, len(flagged)) + 1)])
            layers.append(pdk.Layer("TextLayer", rank, get_position="[lon, lat]", get_text="lbl",
                                    get_color=R_GOLD + [255], get_size=13, get_pixel_offset=[0, -24],
                                    font_weight=700, background=True, get_background_color=[10, 14, 20, 225],
                                    background_padding=[4, 2]))
            if step >= 4:
                missed = rt[rt.eligible & rt.went_empty_60 & ~rt.station_id.isin(flagged.station_id)]
                layers.append(pdk.Layer("ScatterplotLayer", missed, get_position="[lon, lat]",
                                        get_fill_color=[255, 255, 255, 190], get_radius=1, radius_min_pixels=2,
                                        pickable=True))
            layers.append(diamond(float(srow.lat), float(srow.lon)))
            deck(layers, height=400)
    st.caption("The cohort keeps only eligible stations, as in videplein/backtest.py: bikes at the moment and at "
               "least one reading in the four scored 15-min slots (100 bike-positive rows set aside over the 28 "
               "moments). Times are slot ends. Peak 15-min risk, not the probability of running out within the hour.")


# ---------------------------------------------------------------- plan ---------------

def greedy_proposal(origin: pd.Timestamp, snap: agent.Snapshot, why: str) -> dict:
    """The greedy rule's plan as its own proposal: own id, no model, no trace, logged `proposed`."""
    import uuid
    cands = snap.candidates
    prop, reason = agent.validate(json.dumps({"moves": planner.greedy(cands), "confidence": "medium",
                                              "rationale": "Greedy rule (no language model): highest risk "
                                                           "first, nearest donor."}), cands)
    if prop is None:
        raise RuntimeError(f"greedy plan failed validation: {reason}")
    action_id = uuid.uuid4().hex[:8]
    prop |= {"origin": str(origin), "llm_model": "greedy rule", "forecast_model": C.MODEL_ID, "attempts": 0,
             "rejected_reasons": [], "trucks": planner.assign_trucks(prop["moves"], origin),
             "truck_assumptions": planner.truck_assumptions(), "trace_id": None, "trace_url": None,
             "fallback_reason": why}
    store().log_event(action_id, "proposed", "greedy rule", prop)
    return {"id": action_id, "status": "proposed", "traced": False, **prop}


def ask(origin: pd.Timestamp, snap: agent.Snapshot) -> None:
    key = str(origin)
    with st.status(f"Asking {model_label(llm_name)} for a plan. No cancel: an in-flight call runs until it "
                   "answers or times out (120 s).", expanded=True) as box:
        st.write(f"ClickHouse: frozen risk table at {moment(origin)} ({len(snap.risk):,} stations)")
        st.write(f"Planner: {len(snap.candidates)} legal moves")
        st.write("Model call, then the validator (one retry with the reason if it refuses)")
        try:
            res = agent.propose(store(), tracer(), origin, snap=snap)
            ss["plan"][key] = res
            box.update(label=f"Plan {res['id']}: {res['status']}", state="complete", expanded=False)
        except Exception as e:  # noqa: BLE001 - told apart below, never swallowed silently
            if isinstance(e, httpx.TimeoutException):
                kind = "timeout"
            elif isinstance(e, httpx.HTTPStatusError):
                kind = "http"
            elif isinstance(e, httpx.HTTPError):
                kind = "network"
            else:
                kind = "tracing" if not hasattr(e, "attempt") else "model"
            ss["plan"][key] = {"failure": kind, "error": f"{type(e).__name__}: {e}"[:300],
                               "attempt": getattr(e, "attempt", None),
                               "reasons": getattr(e, "rejected_reasons", []),
                               "status_code": getattr(getattr(e, "response", None), "status_code", None),
                               "trace_id": getattr(e, "trace_id", None)}
            box.update(label="The run failed", state="error", expanded=False)


def show_greedy(origin, snap, why):
    ss["plan"][str(origin)] = greedy_proposal(origin, snap, why)


def failure_view(origin, snap, f):
    provider = "OpenAI" if llm_name.startswith("openai") else "Mistral"
    st.markdown(f"<div class='card'><b>No plan</b> <span class='stamp bad'>{f['failure']}</span>",
                unsafe_allow_html=True)
    for i, r in enumerate(f["reasons"] or [], 1):
        st.markdown(f"<div class='att'><b>Attempt {i}</b>: answered; validator rejected: {r}. The model was told "
                    "why.</div>", unsafe_allow_html=True)
    n = f["attempt"]
    stage = f"Attempt {n}" if n else "During the model call"
    if f["failure"] == "timeout":
        msg = (f"{stage}: no answer from {provider} within 120 s (no HTTP status)." if n == 1 or not n
               else f"{stage}: no answer (timeout after 120 s).")
    elif f["failure"] == "http":
        msg = f"{stage}: {provider} responded HTTP {f['status_code']}."
    elif f["failure"] == "network":
        msg = f"{stage}: no response from {provider} (network error, no HTTP status)."
    elif f["failure"] == "tracing":
        msg = ("Langfuse is configured but refused this run's trace; the model was not called. "
               "Not a model failure.")
    else:
        msg = f"{stage}: the model call failed."
    st.error(msg)
    st.caption(f["error"])
    st.markdown("</div>", unsafe_allow_html=True)
    a, b = st.columns(2)
    a.button("Try again (new run)", key=f"retry:{origin}", on_click=ask_cb, args=(origin,))
    why = {"timeout": f"{provider} timed out", "http": f"{provider} returned HTTP {f['status_code']}",
           "network": f"{provider} was unreachable", "tracing": "tracing refused the run"}.get(f["failure"],
                                                                                                "the model failed")
    b.button(f"Show the greedy plan for {hm(origin)}", key=f"greedy:{origin}", on_click=show_greedy,
             args=(origin, snap, f"{why}; showing the greedy rule's plan"))


def ask_cb(origin):
    ss["ask_now"] = str(origin)


def receipt_and_whatif(res, origin, risk_df):
    ev = store().events(res["id"])
    status = store().status(res["id"])
    decided = ev[ev.event.isin(["approved", "rejected"])]
    if decided.empty:
        return status
    d = decided.iloc[-1]
    who = str(d.actor).removeprefix("human:")
    when = pd.Timestamp(d.ts).tz_localize("UTC").tz_convert(C.TZ).strftime("%H:%M") if pd.Timestamp(d.ts).tzinfo \
        is None else pd.Timestamp(d.ts).tz_convert(C.TZ).strftime("%H:%M")
    if d.event == "rejected":
        reason = json.loads(d.payload).get("reason", "")
        st.markdown(f"<div class='receipt-bad'>✗ Plan <b>{res['id']}</b> rejected by <b>{who}</b> at {when}: "
                    f"\"{reason}\". Logged as rejected; no dry run, nothing sent. A new request gets a new "
                    "proposal id.</div>", unsafe_allow_html=True)
    else:
        st.markdown(f"<div class='receipt-ok'>✓ Plan <b>{res['id']}</b> approved by <b>{who}</b> at {when}. "
                    f"Dry run: {len(res['moves'])} moves, {res['bikes_total']} bikes written to vp.action_log. "
                    "No truck received anything.</div>", unsafe_allow_html=True)
        sim = whatif(res, origin)
        touched = len({m["from_id"] for m in res["moves"]} | {m["to_id"] for m in res["moves"]})
        st.markdown(f"**What would plan {res['id']} have changed?** <span class='muted'>simulate.replay on these "
                    f"{len(res['moves'])} moves, {hm(origin)} to {hm(origin + pd.Timedelta(hours=2))}</span>",
                    unsafe_allow_html=True)
        st.markdown(f"<span class='big'>{sim['empty_min_without']:,}</span> to <span class='big'>"
                    f"{sim['empty_min_with']:,}</span> &nbsp;<span class='muted'>no-bike station-minutes at the "
                    f"{touched} stations it touches. Includes {sim['donors_emptied_min']} min at donors it "
                    "emptied.</span>", unsafe_allow_html=True)
        st.markdown(f"**Whole network, no bikes:** {sim['empty_min_all_without']:,} no action · "
                    f"{sim['empty_min_all_with']:,} this plan. No free dock: {sim['full_min_all_without']:,} · "
                    f"{sim['full_min_all_with']:,}. Other plans for this moment: Evaluation.")
        arrive = [planner_arrive(t) for t in res.get("trucks") or []]
        span = (f"; the trucks would really arrive {hm(origin + pd.Timedelta(minutes=min(a[0] for a in arrive)))}"
                f" to {hm(origin + pd.Timedelta(minutes=max(a[1] for a in arrive)))}") if arrive else ""
        st.markdown(f"<div class='prov'><b>Best case:</b> all moves simulated from "
                    f"{hm(origin + pd.Timedelta(minutes=15))}{span}. Riders unchanged: it counts minutes with zero "
                    "bikes, not trips.</div>", unsafe_allow_html=True)
    st.button("Compare with greedy across 28 moments", key=f"cmp:{res['id']}", on_click=compare, args=(origin,))
    return status


def planner_arrive(t: dict) -> tuple[int, int]:
    drops = [s for s in t["stops"] if s["action"] == "drop"]
    return (t["leave_by_min"] + min(s["eta_min"] for s in drops), t["leave_by_min"] + max(s["eta_min"] for s in drops))


@st.cache_data
def _whatif(origin: pd.Timestamp, moves_json: str) -> dict:
    grid, stations = grid_and_stations()
    sim = simulate.replay(grid, origin, json.loads(moves_json), risk.capacity(grid.until(origin), stations))
    return {k: v for k, v in sim.items() if k not in ("per_station", "actual", "after")}


def whatif(res, origin):
    return _whatif(origin, json.dumps(res["moves"], sort_keys=True, default=str))


def band_text(m):
    """The receiver's own forecast range at 60 min, without the delivery."""
    if not m or m.get("to_q50_60") is None:
        return ""
    return f"{m['to_q50_60']:.0f} ({m['to_q10_60']:.0f}–{m['to_q90_60']:.0f})"


def need_text(m):
    """Bikes needed to hold the target at the median forecast and in the low (q10) case."""
    if not m or m.get("bikes_for_median") is None:
        return ""
    lo, hi = m["bikes_for_median"], m["bikes_for_q10"]
    return f"{lo}" if lo == hi else f"{lo} median, {hi} q10"


def agents_block(res):
    """Who did what in this run: forecast agent, orchestrator, drafter, critic, then the human."""
    import html

    ag = res.get("agents")
    if not ag:
        return
    fa, orch, crit = ag.get("forecast_agent") or {}, ag.get("orchestrator") or {}, ag.get("critic")
    rows = [f"<b>Forecast agent</b> (code, {html.escape(str(fa.get('model', 'Timestral')))}): "
            f"{fa.get('candidates', '?')} legal moves",
            f"<b>Orchestrator</b>: use {orch.get('max_moves', '?')} stops. "
            f"“{html.escape(orch.get('brief', ''))}”" + (" (fallback)" if orch.get("fallback") else ""),
            f"<b>Drafter</b>: {len(res.get('moves') or [])} moves, attempt {res.get('attempts', '?')}"]
    if crit:
        verdict = {"pass": "passed the plan", "revise": "asked for a revision",
                   "unreadable": "answer unreadable"}.get(crit.get("verdict"), crit.get("verdict"))
        extra = ("; revision accepted" if crit.get("revised") else
                 f"; revision rejected: {html.escape(crit['revision_rejected'])}" if crit.get("revision_rejected") else "")
        concerns = "".join(f"<br>· {html.escape(c)}" for c in crit.get("concerns") or [])
        rows.append(f"<b>Critic</b>: {verdict}{extra}{concerns}")
    rows.append("<b>You</b>: approve or reject below. Nothing moves without it.")
    tok = res.get("tokens") or {}
    cost = f", ${res['cost_usd']:.4f}" if res.get("cost_usd") is not None else ""
    rows.append(f"<span class='muted'>{tok.get('input', 0):,} tokens in, {tok.get('output', 0):,} out{cost}</span>")
    st.markdown("<div class='att'>" + "<br>→ ".join(rows) + "</div>", unsafe_allow_html=True)


def short_ids(sql: str) -> str:
    """Display only: a long `station_id IN (...)` list becomes its first ids and a count, and
    epoch timestamps get their UTC time in a comment. The query itself is unchanged."""
    def cut(m):
        ids = m.group(1).split(", ")
        return m.group(0) if len(ids) <= 6 else f"station_id IN ({', '.join(ids[:5])}, /* ... {len(ids):,} ids in all */)"
    def when(m):
        return f"{m.group(0)} /* {pd.Timestamp(int(m.group(1)), unit='s', tz='UTC'):%Y-%m-%d %H:%M} UTC */"
    sql = re.sub(r"toDateTime\((\d+), 'UTC'\)", when, sql)
    return re.sub(r"station_id IN \(([0-9, ]+)\)", cut, sql)


def sql_block(res):
    """The SQL and the Timestral call behind this plan's numbers (forecast agent, Langfuse span)."""
    fa = (res.get("agents") or {}).get("forecast_agent") or {}
    if not (fa.get("sql") or fa.get("timestral")):
        return
    with st.expander("SQL and forecast call"):
        for q in fa.get("sql") or []:
            st.caption(q["label"])
            st.code(short_ids(re.sub(r"\n {12}", "\n", q["sql"]).strip()), language="sql", wrap_lines=True)
        tp = fa.get("timestral") or {}
        if tp:
            st.caption("Timestral call (forecast.timestral)")
            st.code(f"model     {tp['model']}\nrevision  {tp['revision']}\n"
                    f"context   {tp['context_steps']:,} steps of 15 min ({tp['context_days']} days)\n"
                    f"horizon   {tp['horizon_steps']} steps ({tp['horizon_min']} min)\n"
                    f"quantiles {', '.join(str(x) for x in tp['quantiles'])} ({tp['quantiles_source']})\n"
                    f"series    {tp['series']:,} stations, one forecast each", language="text", wrap_lines=True)
        sc = fa.get("scale") or {}
        if sc:
            st.caption("What ClickHouse holds (count() over each table)")
            st.code(f"vp.status_15m     {sc['status_15m_rows']:,} rows, {sc['stations_reporting']:,} stations\n"
                    f"vp.stations       {sc['stations']:,} rows\n"
                    f"vp.risk_60        {sc['risk_rows']:,} rows ({sc['stored_forecast_origins']:,} stored forecasts "
                    f"of all of Paris)\n"
                    f"vp.forecast_steps {sc['forecast_step_rows']:,} rows (q10, q50, q90 per station and step)",
                    language="text", wrap_lines=True)


def plan_card(res, origin, risk_df):
    pid = res["id"]
    status = store().status(pid)
    stamp = {"proposed": "<span class='stamp'>proposed</span>",
             "approved": "<span class='stamp ok'>approved</span>",
             "executed_dry_run": "<span class='stamp ok'>approved</span><span class='stamp'>dry run logged</span>",
             "rejected": "<span class='stamp bad'>rejected</span>",
             "invalid": "<span class='stamp bad'>invalid x2</span>"}.get(status, "")
    conf = f" · confidence {res['confidence']}" if res.get("confidence") else ""
    st.markdown(f"<div style='font-size:21px;font-weight:800'>Plan {pid} {stamp}</div>", unsafe_allow_html=True)
    st.markdown(f"<div class='muted'>by {model_label(res.get('llm_model'))}{conf}</div>", unsafe_allow_html=True)
    if res.get("fallback_reason"):
        st.markdown(f"<div class='prov'>{res['fallback_reason']}</div>", unsafe_allow_html=True)
    short = (res.get("llm_model") or "").split(":")[-1]
    reasons = res.get("rejected_reasons") or res.get("reasons") or []
    if res.get("llm_model") == "greedy rule":
        st.markdown("<div class='att'><b>Code only</b>: greedy rule, no model call.</div>", unsafe_allow_html=True)
    else:
        for i, r in enumerate(reasons, 1):
            st.markdown(f"<div class='att'>✗ <b>Attempt {i}</b>: {short} answered; validator rejected: {r}. "
                        "The model was told why.</div>", unsafe_allow_html=True)
        if res["status"] == "proposed":
            n = len(res["moves"])
            st.markdown(f"<div class='att'>✓ <b>Attempt {res['attempts']}</b>: {short} answered; validator: {n} of "
                        f"{n} moves legal, no receiver twice, no donor overdrawn.</div>", unsafe_allow_html=True)
        agents_block(res)
        sql_block(res)
        if res.get("trace_url"):
            st.markdown(f"<div class='muted'>One trace per run; it holds every call and every check. "
                        f"<a href='{res['trace_url']}' target='_blank'>Langfuse trace</a></div>",
                        unsafe_allow_html=True)
        elif not res.get("traced", True):
            st.markdown("<span class='tag'>Not traced: Langfuse is off</span>", unsafe_allow_html=True)
    if res["status"] == "invalid":
        st.error("Rejected twice; counted as no moves.")
        snap = agent.Snapshot.from_risk(origin, risk_df)
        a, b = st.columns(2)
        a.button("Ask again", key=f"again:{pid}", on_click=ask_cb, args=(origin,))
        b.button(f"Show the greedy plan for {hm(origin)}", key=f"greedy:{pid}", on_click=show_greedy,
                 args=(origin, snap, f"{short} plan {pid} rejected twice; showing the greedy rule's plan"))
        return
    if status != "proposed":
        receipt_and_whatif(res, origin, risk_df)
        return
    for t in res.get("trucks") or []:
        first, last = planner_arrive(t)
        start = hm(origin + pd.Timedelta(minutes=t["leave_by_min"]))
        line = (f"Truck {t['truck']}: {t['bikes']} bikes, starts {start} at its first donor, last drop "
                f"{hm(origin + pd.Timedelta(minutes=last))}")
        if t["late_min"]:
            st.markdown(f"<div class='att late'>⚠ {line}, <b>{t['late_min']} min late</b> for a deadline</div>",
                        unsafe_allow_html=True)
        else:
            st.markdown(f"<div class='att'>{line}, every drop before its deadline</div>", unsafe_allow_html=True)
    st.markdown("<div class='muted'>The clock starts at the first donor; the depot leg is not modelled.</div>",
                unsafe_allow_html=True)
    if res.get("rationale"):
        st.markdown(f"<div class='clamp' title='{res['rationale']}'>“{res['rationale']}”</div>",
                    unsafe_allow_html=True)

    if status == "proposed":
        phrase = approval.confirmation_phrase(pid)
        c1, c2 = st.columns(2)
        name = c1.text_input("Your name", key=f"decide:{pid}:name")
        typed = c2.text_input(f"Type exactly: {phrase}", key=f"decide:{pid}:phrase")
        c3, c4 = st.columns([2, 1], vertical_alignment="bottom")
        reason = c3.text_input("Or reject, with a reason", key=f"decide:{pid}:reason")
        a, b = st.columns(2)
        if a.button("Approve dry run", type="primary", key=f"approve:{pid}",
                    disabled=typed.strip() != phrase or not name.strip()):
            approval.decide(store(), pid, name, typed)
            approval.execute(store(), pid)
            tracer().score(res.get("trace_id"), "human_decision", "approved", comment=f"by {name.strip()}")
            tracer().flush()
            st.rerun()
        if b.button("Reject", key=f"reject:{pid}", disabled=not (name.strip() and reason.strip())):
            approval.reject(store(), pid, name, reason)
            tracer().score(res.get("trace_id"), "human_decision", "rejected", comment=f"by {name.strip()}")
            tracer().flush()
            st.rerun()
        st.caption("Spaces at the ends are ignored; case is not. Reject always logs rejected, whatever the reason says.")
    else:
        receipt_and_whatif(res, origin, risk_df)


def plan_view():
    origin = ss["origin"]
    key = str(origin)
    risk_df = risk_at(origin)
    snap = agent.Snapshot.from_risk(origin, risk_df, sql=replay_sql(origin))
    if ss.pop("ask_now", None) == key and tracer().enabled and snap.candidates:
        ask(origin, snap)
    res = ss["plan"].get(key)
    ok = isinstance(res, dict) and "id" in res
    status = store().status(res["id"]) if ok else None
    head = f"Plan for {moment(origin)}"
    if ok and status in ("approved", "executed_dry_run"):
        d = store().events(res["id"])
        who = str(d[d.event == "approved"].actor.iloc[-1]).removeprefix("human:")
        w = whatif(res, origin)
        touched = len({m["from_id"] for m in res["moves"]} | {m["to_id"] for m in res["moves"]})
        head = (f"Dry run of plan {res['id']} logged by {who}. Simulated no-bike minutes at the {touched} stations "
                f"it touches: {w['empty_min_without']:,} to {w['empty_min_with']:,}.")
    elif ok and status == "rejected":
        d = store().events(res["id"])
        who = str(d[d.event == "rejected"].actor.iloc[-1]).removeprefix("human:")
        head = f"Plan {res['id']} rejected by {who}. Nothing was sent; a new request gets a new id."
    elif ok and res["status"] == "invalid":
        head = f"Plan {res['id']} was rejected twice by the validator; counted as no moves."
    elif ok and res.get("llm_model") == "greedy rule":
        head = (f"{len(res['moves'])} moves, {res['bikes_total']} bikes, {len(res.get('trucks') or [])} trucks, "
                "greedy rule. Waiting for a person to decide.")
    elif ok and res["status"] == "proposed":
        head = f"Plan {res['id']}: {len(res['moves'])} moves, {res['bikes_total']} bikes, waiting for a dispatcher."
    elif isinstance(res, dict) and "failure" in res:
        prov = "OpenAI" if llm_name.startswith("openai") else "Mistral"
        head = {"timeout": f"No plan: {prov} did not answer within 120 s.",
                "http": f"No plan: {prov} responded HTTP {res.get('status_code')}.",
                "network": f"No plan: {prov} could not be reached.",
                "tracing": "No plan: Langfuse refused the trace, so the model was not called."}.get(
                    res["failure"], "No plan: the model call failed.")
    elif not tracer().enabled:
        head = "Planning is off: Langfuse is not configured."
    elif not snap.candidates:
        head = f"0 legal moves at {moment(origin)}: nothing to plan."
    st.markdown(f"<div class='lead'>{head}</div>", unsafe_allow_html=True)
    st.markdown(f"<div class='sub'>{moment(origin)} (replay of the held-out week). Code found "
                f"<b>{len(snap.candidates)} legal moves</b> (a donor with spare bikes within 1.5 km); the model may "
                f"only pick from them. Budget: {C.TRUCKS} trucks, {C.STOPS_PER_TRUCK} moves each.</div>",
                unsafe_allow_html=True)
    left, right = st.columns([3, 2.4])
    with right:
        with st.container(border=True):
            if not tracer().enabled:
                st.warning("Langfuse is off: planning is disabled so every plan has a trace.")
                st.button(f"Ask {model_label(llm_name)}", disabled=True, key="ask_off")
                st.button("See the recorded evaluation", on_click=to_tab, args=("Evaluation",))
            elif not snap.candidates:
                st.markdown("### 0 legal moves")
                st.info("No donor with spare bikes is within 1.5 km of a flagged station, so there is nothing to "
                        "choose. The model was not called and nothing was logged.")
            elif res is None:
                st.markdown(f"No plan yet for {moment(origin)}. Each Ask is a new run with a new proposal id.")
                st.button(f"Ask {'gpt-4.1 stand-in' if llm_name.startswith('openai') else model_label(llm_name)}",
                          type="primary", on_click=ask_cb, args=(origin,), key="ask")
            elif "failure" in res:
                failure_view(origin, snap, res)
            else:
                plan_card(res, origin, risk_df)
                if res["status"] == "proposed" and store().status(res["id"]) != "proposed":
                    st.button("Ask again (new proposal id)", on_click=ask_cb, args=(origin,), key=f"new:{res['id']}")
    with left:
        with st.container(border=True):
            map_key([("truck", "Truck move, green donor to red station"), ("vide", f"Vide forecast at {hm(origin)}")])
            layers = marks(risk_df, False)
            view = None
            if ok and res["status"] == "proposed":
                mv = agent.moves_frame(res["moves"], risk_df)
                order = {}
                for t in res.get("trucks") or []:
                    for s in t["stops"]:
                        if s["action"] == "drop":
                            order[s["move_id"]] = (t["truck"], len([x for x in order.values() if x[0] == t["truck"]]) + 1)
                mv["truck"] = [order.get(m, (1, 0))[0] for m in mv.move_id]
                mv["seq"] = [str(order.get(m, (1, 0))[1]) for m in mv.move_id]
                layers.append(pdk.Layer("ArcLayer", mv, get_source_position="[from_lon, from_lat]",
                                        get_target_position="[to_lon, to_lat]", get_source_color=R_GREEN + [230],
                                        get_target_color=R_RED + [255], get_width=3, width_min_pixels=3,
                                        get_height=0.15))
                layers.append(pdk.Layer("ScatterplotLayer", mv, get_position="[from_lon, from_lat]",
                                        get_fill_color=R_GREEN + [255], stroked=True,
                                        get_line_color=R_GREEN + [110], line_width_min_pixels=3,
                                        get_radius=1, radius_min_pixels=4))
                layers.append(pdk.Layer("ScatterplotLayer", mv[mv.truck == 1], get_position="[to_lon, to_lat]",
                                        get_fill_color=R_GOLD, get_radius=1, radius_min_pixels=9))
                layers.append(pdk.Layer("ScatterplotLayer", mv[mv.truck != 1], get_position="[to_lon, to_lat]",
                                        get_fill_color=[10, 14, 20], stroked=True, get_line_color=R_GOLD,
                                        line_width_min_pixels=2, get_radius=1, radius_min_pixels=9))
                mv["col"] = [[10, 14, 20] if t == 1 else R_GOLD for t in mv.truck]
                layers.append(pdk.Layer("TextLayer", mv, get_position="[to_lon, to_lat]", get_text="seq",
                                        get_size=12, get_color="col"))
                lat = pd.concat([mv.from_lat, mv.to_lat]).astype(float)
                lon = pd.concat([mv.from_lon, mv.to_lon]).astype(float)
                span = max(lat.max() - lat.min(), (lon.max() - lon.min()) * .66) + .027
                zoom = float(np.clip(np.log2(0.6 / span) + 8.2, 10.5, 14))
                view = pdk.ViewState(latitude=float(lat.mean()), longitude=float(lon.mean()), zoom=zoom)
            deck(layers, view, height=460)
        if ok and res["status"] == "proposed" and res.get("trucks"):
            a = res.get("truck_assumptions") or {}
            st.markdown(f"**Truck routes** <span class='muted'>{len(res['trucks'])} trucks · "
                        f"{a.get('speed_kmh', 15):g} km/h, roads {a.get('road_factor', 1.3):g} × straight line, "
                        f"{a.get('stop_minutes', 5)} min a stop</span>", unsafe_allow_html=True)
            st.markdown(f"<div class='muted'><b>in 60 min</b>: Timestral's forecast of bikes at the receiver "
                        f"without the delivery, median (q10–q90). <b>needs</b>: bikes to keep {C.TARGET_BIKES} "
                        "there at the median, and if it drains as fast as the q10 case.</div>",
                        unsafe_allow_html=True)
            sqs = risk_df.set_index("station_id")
            for t in res["trucks"]:
                late = f"{t['late_min']} min late" if t["late_min"] else "on time"
                st.markdown(f"Truck {t['truck']}: leave by {hm(pd.Timestamp(t['leave_by']))} · {t['bikes']} bikes "
                            f"· {t['road_km']} km · {late}")
                pick = {s["move_id"]: s for s in t["stops"] if s["action"] == "pickup"}
                mv = {m["move_id"]: m for m in res.get("moves") or []}
                rows = []
                for k, s in enumerate([s for s in t["stops"] if s["action"] == "drop"], 1):
                    p = pick.get(s["move_id"], {})
                    fsq = square(sqs.lat.get(p.get("station_id")), sqs.lon.get(p.get("station_id"))) if p else ""
                    tsq = square(sqs.lat.get(s["station_id"]), sqs.lon.get(s["station_id"]))
                    rows.append({"#": k, "from (donor)": f"{fsq} {p.get('name', '')}", "to": f"{tsq} {s['name']}",
                                 "bikes": s["bikes"],
                                 "in 60 min": band_text(mv.get(s["move_id"])),
                                 "needs": need_text(mv.get(s["move_id"])),
                                 "arrive": hm(origin + pd.Timedelta(minutes=t["leave_by_min"] + s["eta_min"])),
                                 "due": ("not within 2 h" if s["deadline_min"] >= 120
                                         else hm(origin + pd.Timedelta(minutes=s["deadline_min"])))})
                st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


# ---------------------------------------------------------------- evaluation ---------

@st.cache_data
def hit_intervals() -> dict:
    """Per-method 95% interval of top-30 precision: 10,000 resamples of the 28 moments, seed 20261205."""
    po = backtest()["per_origin"]
    rng = np.random.default_rng(C.EVAL_SEED)
    idx = rng.integers(0, len(po), size=(C.EVAL_BOOTSTRAP, len(po)))
    out = {}
    for m in ("timestral", "persistence", "seasonal_week", "random"):
        h = np.array([p["hits"][m] for p in po], dtype=float)
        s = h[idx].sum(axis=1) / (len(po) * 30)
        out[m] = (float(np.percentile(s, 2.5)), float(np.percentile(s, 97.5)))
    return out


def eval_view():
    bt = backtest()
    ae, df = agent_eval()
    ab = bt["alert_budget"]["methods"]
    boot = bt["added_after_protocol"]["bootstrap"]
    gap = boot["precision_at_30_timestral_minus_persistence"]
    ratio = boot["mae60_ratio_timestral_over_persistence"]
    pl = ae["paired"]["llm_minus_greedy"]
    zb, nd = pl["zero_bike_min"], pl["no_dock_min"]
    llm = ae["per_arm"]["llm"]
    st.markdown(f"<div class='lead'>{ab['timestral']['hits']} of 840 Timestral alerts hit "
                f"({ab['timestral']['precision']:.0%} vs {ab['persistence']['precision']:.0%} for "
                "\"fewest bikes now\").</div>", unsafe_allow_html=True)
    st.markdown(f"<div class='sub'>Held-out week, 28 moments x 30 alerts, {bt['stations']:,} stations, protocol frozen "
                f"first (PROTOCOL.md, sha256 {bt['protocol_sha256'][:8]}). One other held-out moment (1 Dec 08:00) "
                "ran once as a smoke test before the rules; nothing changed after it.</div>", unsafe_allow_html=True)
    os_ = origins()
    pick = ss.get("eval_pick") or ss["origin"]
    if pick not in os_:
        pick = os_[0]
    a, b, c = st.columns([1, 1.15, 1])
    a.markdown(f"<div class='verdict'><b>Forecast: pass line met</b><br>Top-30 hit rate gap "
               f"<b>+{gap['point'] * 100:.1f} points</b>, 95% CI {gap['ci95'][0] * 100:.1f} to "
               f"{gap['ci95'][1] * 100:.1f}. 60-min error ratio <b>{ratio['point']:.3f}</b>, CI "
               f"{ratio['ci95'][0]:.3f} to {ratio['ci95'][1]:.3f} vs \"bikes stay the same\". Only Vide is scored; "
               "Plein is not in the backtest.</div>", unsafe_allow_html=True)
    b.markdown(f"<div class='verdict'><span class='pill'>Agent: mixed, worse on empty stations</span><br>Against "
               f"greedy, Mistral Large 4 was worse on no-bike minutes, <b>{zb['mean_per_origin']:+.1f}</b> "
               f"station-minutes per moment (95% CI {zb['ci95'][0]} to {zb['ci95'][1]}), and better on no-free-dock "
               f"minutes, <b>{nd['mean_per_origin']:+.1f}</b> (95% CI {nd['ci95'][0]} to {nd['ci95'][1]}). "
               f"{llm['counted_as_none']} of 28 plans stayed invalid after one retry and counted as no moves.</div>",
               unsafe_allow_html=True)
    rows = df[df.origin == pick].set_index("arm")
    h = per_origin(pick)["hits"]
    inv = " (Large 4 invalid after retry, counted as no moves)" if rows.loc["llm", "status"] == "invalid" else ""
    src = " · opened from the plan receipt" if ss.get("eval_from") == "plan" else ""
    c.markdown(f"<div class='verdict'><b>{moment(pick)}</b><span class='muted'>{src}</span><br>Alerts hit: "
               f"Timestral {h['timestral']}, fewest bikes {h['persistence']}, random {h['random']} of 30.<br>"
               f"Network no-bike minutes: no action {rows.loc['none', 'zero_bike_min']:,} / greedy "
               f"{rows.loc['greedy', 'zero_bike_min']:,} / Large 4 agents {rows.loc['llm', 'zero_bike_min']:,}{inv}.</div>",
               unsafe_allow_html=True)

    st.write("")
    g1, g2 = st.columns(2)
    names = {"timestral": "Timestral peak risk", "persistence": "fewest bikes now",
             "seasonal_week": "emptiest last week", "random": "random"}
    ci = hit_intervals()
    ms = list(names)[::-1]
    fig = go.Figure(go.Bar(
        y=[names[m] for m in ms], x=[ab[m]["precision"] for m in ms], orientation="h",
        marker_color=[VIDE if m == "timestral" else "#9aa3b2" for m in ms],
        text=[f"{ab[m]['hits']} · {ab[m]['precision']:.0%}" for m in ms], textposition="inside", insidetextanchor="start", textfont=dict(color="#fff"),
        error_x=dict(type="data", symmetric=False, array=[ci[m][1] - ab[m]["precision"] for m in ms],
                     arrayminus=[ab[m]["precision"] - ci[m][0] for m in ms], thickness=1.6, width=6, color=INK)))
    fig.update_layout(title="Top-30 alerts that ran out within the hour", height=300, xaxis_range=[0, .75],
                      margin=dict(l=10, r=10, t=40, b=10), plot_bgcolor="#fff", xaxis_tickformat=".0%")
    g1.plotly_chart(fig, width="stretch")
    g1.caption(f"{ab['timestral']['recall']:.0%} of {bt['alert_budget']['positives']:,} run-outs caught. Whiskers: "
               "95% interval, 10,000 resamples of the 28 moments, seed 20261205.")
    mae = bt["mae_by_horizon_min"]
    fig = go.Figure()
    for n, lab, dash, col in (("timestral", "Timestral-123M", "solid", VIDE), ("persistence", "bikes stay the same",
                              "dash", INK), ("seasonal_week", "same time last week", "dot", "#9aa3b2")):
        fig.add_scatter(x=mae["minutes"], y=mae[n], name=lab, line=dict(color=col, dash=dash))
    fig.add_annotation(x=60, y=mae["timestral"][3], text=f"{mae['timestral'][3]:.2f} vs {mae['persistence'][3]:.2f} "
                       "bikes", showarrow=True, ay=-40)
    fig.update_layout(title="Forecast error by horizon (mean abs. error, bikes)", height=300,
                      margin=dict(l=10, r=10, t=40, b=10), plot_bgcolor="#fff", xaxis_title="minutes ahead",
                      legend=dict(orientation="h", y=-0.25))
    g2.plotly_chart(fig, width="stretch")

    g3, g4 = st.columns(2)
    cal = calibration()["test"]
    fig = go.Figure()
    fig.add_scatter(x=[0, 1], y=[0, 1], line=dict(color="#bbb", dash="dot"), showlegend=False)
    for kind, col, filled in (("raw", VIDE, True), ("isotonic", "#777", False)):
        bins = [x for x in cal[kind]["bins"] if x["n"] >= 30]
        fig.add_scatter(x=[x["mean_pred"] for x in bins], y=[x["observed"] for x in bins], mode="markers+lines",
                        name="raw peak score" if kind == "raw" else "calibrated (isotonic)",
                        marker=dict(color=col if filled else "#fff", line=dict(color=col, width=2), size=9),
                        line=dict(color=col, width=1))
    fig.add_annotation(x=.2457, y=.3848, text="said 25%, 38% ran out", showarrow=True, ax=40, ay=-30)
    fig.update_layout(title=f"Raw scores understated run-out risk (mean {cal['raw']['mean_pred']:.1%} vs "
                      f"{cal['positive_rate']:.1%} observed)", height=320, margin=dict(l=10, r=10, t=40, b=10),
                      plot_bgcolor="#fff", xaxis_title="Peak 15-min score (raw) or calibrated probability",
                      yaxis_title="Observed run-out within the hour", legend=dict(orientation="h", y=-0.3))
    g3.plotly_chart(fig, width="stretch")
    g3.caption(f"ECE {cal['raw']['ece']:.4f} to {cal['isotonic']['ece']:.4f}; q10 to q90 coverage "
               f"{bt['coverage_q10_q90']:.0%}.")
    pairs = [("greedy_minus_none", "greedy minus none"), ("llm_minus_none", "Large 4 minus none"),
             ("llm_minus_greedy", "Large 4 minus greedy")]
    from plotly.subplots import make_subplots
    fig = make_subplots(rows=1, cols=2, subplot_titles=("No-bike minutes", "No-free-dock minutes"),
                        shared_yaxes=True)
    for col, metric in ((1, "zero_bike_min"), (2, "no_dock_min")):
        p = [ae["paired"][k][metric] for k, _ in pairs]
        fig.add_scatter(x=[q["mean_per_origin"] for q in p], y=[lab for _, lab in pairs], mode="markers+text",
                        text=[f"{q['mean_per_origin']:+.1f} ({q['ci95'][0]:+.1f} to {q['ci95'][1]:+.1f})" for q in p],
                        textposition="top center", marker=dict(color=INK, size=8), showlegend=False,
                        error_x=dict(type="data", symmetric=False,
                                     array=[q["ci95"][1] - q["mean_per_origin"] for q in p],
                                     arrayminus=[q["mean_per_origin"] - q["ci95"][0] for q in p],
                                     thickness=1.6, width=6, color=INK), row=1, col=col)
        fig.add_vline(x=0, line_color="#999", row=1, col=col)
    fig.update_layout(title="Paired differences per moment, station-minutes (95% CI)", height=320,
                      margin=dict(l=10, r=10, t=60, b=10), plot_bgcolor="#fff")
    g4.plotly_chart(fig, width="stretch")
    pa = ae["per_arm"]
    g4.caption(f"Network station-minutes with no bikes: none {pa['none']['zero_bike_min']:,} / greedy "
               f"{pa['greedy']['zero_bike_min']:,} / Large 4 agents {pa['llm']['zero_bike_min']:,}. "
               f"{llm['counted_as_none']} invalid plans counted as no moves; the retry fixed "
               f"{llm['fixed_by_retry']} of {llm['retries']}. {ae['replay_caveat']}")

    st.markdown("#### Per-moment inspector (recorded Large 4 cases, read-only)")
    lab = {o: moment(o) + (" · Large 4 invalid" if df[(df.origin == o) & (df.arm == "llm")].status.iloc[0] == "invalid"
                           else "") for o in os_}
    chosen = st.selectbox("Moment", os_, index=os_.index(pick), format_func=lambda o: lab[o], key="eval_sel")
    if chosen != pick:
        ss["eval_pick"] = chosen
        st.rerun()
    r = rows.loc["llm"]
    reasons = json.loads(r.rejected_reasons) if isinstance(r.rejected_reasons, str) else []
    if r.status == "invalid" and isinstance(r.reason, str) and r.reason not in reasons:
        reasons = reasons + [r.reason]
    for i, x in enumerate(reasons, 1):
        st.markdown(f"<div class='att'>✗ <b>Attempt {i}</b>: Large 4 answered; validator rejected: {x}.</div>",
                    unsafe_allow_html=True)
    if r.status == "proposed":
        st.markdown(f"<div class='att'>✓ <b>Attempt {r.attempts}</b>: {r.moves} moves, {r.bikes} bikes, confidence "
                    f"{r.confidence}. Touched stations {r.touched_zero_bike_min_without} to "
                    f"{r.touched_zero_bike_min_with} no-bike minutes.</div>", unsafe_allow_html=True)
        st.markdown(f"<div class='clamp'>“{r.rationale}”</div>", unsafe_allow_html=True)
        st.dataframe(pd.DataFrame(json.loads(r.moves_json))[["bikes", "from_name", "to_name", "distance_m"]],
                     hide_index=True, width="stretch")
    else:
        st.error("Rejected twice; counted as no moves.")
    if isinstance(r.trace_url, str) and r.trace_url:
        st.markdown(f"[Langfuse trace]({r.trace_url}) (sign-in needed)")
    st.caption("Recorded evaluation answers have no Approve or Reject and never enter the action log.")


# ---------------------------------------------------------------- live ---------------

LIVE_SCRIPT = """
import json, sys
from videplein import live
try:
    rt = live.forecast_now()
except live.FeedUnavailable as e:
    json.dump({"unavailable": e.attempts}, open(sys.argv[1] + ".json", "w"))
    sys.exit(0)
rt.to_parquet(sys.argv[1] + ".parquet")
json.dump({"live": rt.attrs["live"]}, open(sys.argv[1] + ".json", "w"))
"""


@st.cache_data(ttl=600, show_spinner=False)
def live_forecast(slot: str) -> pd.DataFrame:
    """live.forecast_now in a child process: it opens its own chDB, and chDB allows one per process.
    `slot` (the 15-min slot) is the cache key."""
    import subprocess
    import sys
    import tempfile

    base = Path(tempfile.mkdtemp(prefix="vp-live-")) / slot.replace(":", "").replace(" ", "_")
    run = subprocess.run([sys.executable, "-c", LIVE_SCRIPT, str(base)], cwd=C.ROOT, capture_output=True,
                         text=True, timeout=600)
    meta_path = Path(str(base) + ".json")
    if run.returncode != 0 or not meta_path.exists():
        raise RuntimeError(f"live forecast failed: {run.stderr[-600:]}")
    meta = json.loads(meta_path.read_text())
    if "unavailable" in meta:
        raise live.FeedUnavailable([tuple(a) for a in meta["unavailable"]])
    rt = pd.read_parquet(str(base) + ".parquet")
    rt.attrs["live"] = meta["live"]
    return rt


def live_refresh():
    live_forecast.clear()
    ss["live_go"] = True
    ss["live_example"] = False


def live_view():
    now = pd.Timestamp.now(tz=C.TZ)
    if ss.get("live_example"):
        live_example(now)
        return
    if not ss.get("live_go"):
        st.markdown("<div class='lead'>No current live forecast in this session.</div>", unsafe_allow_html=True)
        st.markdown("<div class='sub'>Refresh runs Timestral on CPU over the current Paris feed (about 40 s). "
                    "Old data is never shown under a Live label.</div>", unsafe_allow_html=True)
        live_buttons()
        return
    try:
        with st.status("Forecasting 1,290 stations on CPU, about 40 s", expanded=False) as box:
            st.write("Feed: Velib' GBFS, then Paris open data")
            st.write("ClickHouse: 14 days of history")
            st.write("Timestral-123M: 2 h ahead")
            rt = live_forecast(str(now.floor("15min")))
            box.update(label="Live forecast ready", state="complete")
    except live.FeedUnavailable as e:
        st.error("**Feed unavailable.** " + "; ".join(f"{s}: {o}" for s, o in e.attempts))
        live_buttons(try_again=True)
        return
    meta = rt.attrs.get("live", {})
    origin = pd.Timestamp(meta.get("origin") or rt.origin.iloc[0])
    end = origin + pd.Timedelta(minutes=60)
    if now > end:
        st.markdown(f"<div class='lead'>The last forecast expired at {hm(end)}. No current flags.</div>",
                    unsafe_allow_html=True)
        live_buttons()
        return
    live_body(rt, meta, now, label="")


def live_buttons(try_again=False):
    a, b, c = st.columns(3)
    a.button("Try again" if try_again else "Refresh the live forecast", type="primary", on_click=live_refresh)
    b.button("Watch last week's replay", on_click=to_tab, args=("Replay last week",))
    c.button("Show the recorded example (05:04)", on_click=lambda: ss.update(live_example=True))


@st.cache_data
def recorded_live() -> tuple[dict, pd.DataFrame]:
    text = (C.ROOT / "design" / "data.js").read_text()
    data = json.loads(text[text.index("{"): text.rindex("}") + 1])
    blk = data["live"]
    pts = pd.DataFrame(blk["points"])
    return blk["meta"], pts


def live_example(now):
    meta, pts = recorded_live()
    st.markdown("<span class='tag'>recorded example, 5 Dec 05:04, not live</span>", unsafe_allow_html=True)
    cols = {"id": "station_id", "n": "name", "la": "lat", "lo": "lon", "b": "bikes_now", "d": "docks_now",
            "cap": "capacity", "pe": "p_empty_60", "pf": "p_full_60", "q10": "q10_60", "q90": "q90_60"}
    rt = pts.rename(columns={k: v for k, v in cols.items() if k in pts.columns})
    if not {"bikes_now", "p_empty_60"} <= set(rt.columns):
        st.json(meta)
        st.button("Back", on_click=lambda: ss.update(live_example=False))
        return
    live_body(rt, meta, now, label="recorded")
    st.button("Back to live", on_click=lambda: ss.update(live_example=False))


def live_body(rt, meta, now, label):
    origin = pd.Timestamp(meta["origin"])
    end = origin + pd.Timedelta(minutes=60)
    new_v = rt[(rt.bikes_now > 0) & (rt.p_empty_60 >= .5)].sort_values("p_empty_60", ascending=False)
    new_p = rt[(rt.docks_now > 0) & (rt.p_full_60 >= .5)].sort_values("p_full_60", ascending=False)
    empty = int((rt.bikes_now == 0).sum())
    cap = rt.capacity if "capacity" in rt else rt.bikes_now + rt.docks_now
    full = int(((rt.docks_now == 0) & (rt.bikes_now >= cap)).sum())
    fault = int(((rt.docks_now == 0) & (rt.bikes_now < cap)).sum())
    l, r = st.columns([3, 2])
    with l:
        st.markdown(f"<div class='lead'>New flags at the 50% peak-slot cutoff, {hm(origin)} to {hm(end)}</div>",
                    unsafe_allow_html=True)
        st.markdown(f"<span class='big' style='color:{VIDE}'>{len(new_v)}</span> stations likely to run out of bikes"
                    f" &nbsp; <span class='big' style='color:{PLEIN}'>{len(new_p)}</span> likely to run out of free "
                    "docks", unsafe_allow_html=True)
        if not len(new_v) and not len(new_p):
            st.markdown(f"**No new flags at the 50% peak-slot cutoff before {hm(end)}.**")
        st.markdown(f"<div class='sub'>At snapshot {hm(pd.Timestamp(meta['as_of']))}, not counted above: {empty} "
                    f"empty, {full} full, {fault} other no-dock (dock fault?).</div>", unsafe_allow_html=True)
    with r:
        as_of = pd.Timestamp(meta["as_of"])
        age = int((now - as_of).total_seconds() // 60)
        left = int((end - now).total_seconds() // 60)
        win = f"<b>{left} min left</b>" if left > 0 else f"<b>expired {-left} min ago</b>"
        st.markdown(f"<div class='prov'><b>Feed snapshot {hm(as_of)}, {age} min old</b> ({meta['source']}). "
                    f"Forecast window {hm(origin)} to {hm(end)}, {win}. {meta['forecast_stations']:,} stations "
                    f"forecast; a {meta['gap_slots'] / 4:g} h gap counted as unknown.</div>", unsafe_allow_html=True)
    m, t = st.columns([3, 2])
    with m:
        layers = marks(rt[(rt.bikes_now > 0) & (rt.docks_now > 0)], False)
        layers.append(pdk.Layer("ScatterplotLayer", rt[(rt.bikes_now == 0) | (rt.docks_now == 0)],
                                get_position="[lon, lat]", get_fill_color=[200, 210, 220, 170], get_radius=1,
                                radius_min_pixels=2))
        map_key([("vide", "Vide 50%+"), ("plein", "Plein 50%+"), ("sqr", "Empty or no dock at snapshot (not a forecast)")])
        deck(layers, height=380)
    with t:
        tv = new_v.head(4) if len(new_v) else rt[rt.bikes_now > 0].sort_values("p_empty_60", ascending=False).head(4)
        st.markdown("**Vide** (most likely to run out of bikes)")
        st.dataframe(pd.DataFrame({"Sq.": [square(a, b) for a, b in zip(tv.lat, tv.lon)], "Station": tv.name,
                                   "bikes now": tv.bikes_now.astype(int),
                                   "Peak 15-min risk": (tv.p_empty_60 * 100).round().astype(int).astype(str) + "%"}),
                     hide_index=True, width="stretch")
        tp = new_p.head(4) if len(new_p) else rt[rt.docks_now > 0].sort_values("p_full_60", ascending=False).head(4)
        st.markdown("**Plein** (most likely to run out of free docks)")
        st.dataframe(pd.DataFrame({"Sq.": [square(a, b) for a, b in zip(tp.lat, tp.lon)], "Station": tp.name,
                                   "docks now": tp.docks_now.astype(int),
                                   "Peak 15-min risk": (tp.p_full_60 * 100).round().astype(int).astype(str) + "%"}),
                     hide_index=True, width="stretch")
    live_buttons()


# ---------------------------------------------------------------- log ----------------

def log_view():
    ev = store().events()
    st.markdown("<div class='lead'>Action log</div>", unsafe_allow_html=True)
    if ev.empty:
        st.info("No events yet. Rows appear when a plan is proposed on the Plan tab and when someone approves or "
                "rejects it.")
        return
    names = {"executed_dry_run": "dry run"}
    pick = st.segmented_control("Event", ["proposed", "invalid", "approved", "rejected", "dry run"],
                                selection_mode="multi", key="log_filter")
    rows = []
    first = {}
    for e in ev.itertuples():
        p = json.loads(e.payload)
        if e.event == "proposed":
            first[e.id] = p
        prop = first.get(e.id, {})
        if e.event == "proposed":
            det = f"{len(p.get('moves', []))} moves, {p.get('bikes_total')} bikes"
            if p.get("attempts", 1) > 1 and p.get("rejected_reasons"):
                det += f", after 1 retry ({p['rejected_reasons'][0]})"
            trace = p.get("trace_url") or ("no model call" if e.actor == "greedy rule" else "")
        elif e.event == "invalid":
            det = f"{p.get('attempts')} attempts: " + "; then ".join(p.get("reasons", []))
            trace = tracer().trace_url(p.get("trace_id")) or ""
        elif e.event == "approved":
            det, trace = p.get("typed", ""), "no model call"
        elif e.event == "rejected":
            det, trace = p.get("reason") or p.get("typed", ""), "no model call"
        else:
            det, trace = f"{len(prop.get('moves', []))} moves recorded, no truck sent", "no model call"
        o = prop.get("origin")
        ts = pd.Timestamp(e.ts)
        ts = (ts.tz_localize("UTC") if ts.tzinfo is None else ts).tz_convert(C.TZ)
        rows.append({"Moment": moment(pd.Timestamp(o)) if o else "", "Time": ts.strftime("%d %b %H:%M:%S"),
                     "Plan": e.id, "Event": names.get(e.event, e.event), "Actor": e.actor, "Detail": det,
                     "Trace": trace})
    out = pd.DataFrame(rows)
    if pick:
        out = out[out.Event.isin(pick)]
    st.dataframe(out.iloc[::-1], hide_index=True, width="stretch",
                 column_config={"Trace": st.column_config.LinkColumn("Trace", display_text=r"https://.*/traces/(.{8}).*")})


if replay_t.open:
    with replay_t:
        replay_view()
if plan_t.open:
    with plan_t:
        plan_view()
if daily_t.open:
    with daily_t:
        daily_view()
if eval_t.open:
    with eval_t:
        eval_view()
if live_t.open:
    with live_t:
        live_view()
if log_t.open:
    with log_t:
        log_view()
