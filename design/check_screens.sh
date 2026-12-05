#!/bin/bash
# Screen assertions for the wireframe (round 3). Drives the real page with agent-browser.
# usage: bash design/check_screens.sh        exit 0 when every assertion passes
# The app build reuses the same assertions against Streamlit (see SPEC.md, "Screen checks").
set -u
cd "$(dirname "$0")"
URL="file://$PWD/wireframe.html"
ab() { timeout 40 agent-browser "$@"; }
ab open "$URL" >/dev/null && ab set viewport 1280 800 >/dev/null && ab wait 800 >/dev/null
for i in 1 2 3; do [ "$(ab eval 'typeof S')" = '"object"' ] && break; ab open "$URL" >/dev/null; ab wait 800 >/dev/null; done

run() { # name, js returning "" on pass or a failure message
  local out; out=$(printf '%s' "(() => { try { $2 } catch (e) { return 'threw: ' + e.message; } })()" | ab eval --stdin)
  if [ "$out" = '""' ]; then echo "ok    $1"; else echo "FAIL  $1: $out"; FAILS=$((FAILS + 1)); fi
}
FAILS=0
run "default tab is Replay at Mon 30 Nov 07:00" '
  if (S.tab !== "replay") return "tab " + S.tab;
  if (ORIGINS[S.oi] !== MON) return "moment " + ORIGINS[S.oi]; return "";'

run "reveal opens Plan for the same moment" '
  S.oi = ORIGINS.indexOf(RETRIED); S.step = 4; go("replay"); document.querySelector("#toplan").click();
  if (S.tab !== "plan") return "tab " + S.tab;
  if (S.planOrigin !== RETRIED) return "planOrigin " + S.planOrigin; return "";'

run "approve the retried plan: header, receipt and log share one id, 27 bikes" '
  S.decisions = {}; S.llm = "openai"; S.planOrigin = RETRIED; S.plan = "proposed"; go("plan");
  const id = pid(RETRIED, "llm"), h = document.querySelector("#plan .sheet header h2").textContent;
  if (!h.includes(id)) return "header " + h;
  const set = (sel, v) => { const el = document.querySelector(sel); el.value = v; el.dispatchEvent(new Event("input")); };
  set("#who", "Test"); set("#phrase", "approve " + id);
  if (document.querySelector("#approve").disabled) return "approve stayed disabled";
  document.querySelector("#approve").click();
  const rc = document.querySelector("#plan .call.okc").textContent;
  if (!rc.includes(id) || !rc.includes("27 bikes")) return "receipt " + rc;
  go("log"); const rows = [...document.querySelectorAll("#logtable tr[data-pid=\"" + id + "\"]")].map(r => r.dataset.ev);
  for (const ev of ["proposed", "approved", "executed_dry_run"]) if (!rows.includes(ev)) return "log lacks " + ev + " for " + id;
  if (document.querySelectorAll("#logtable tr[data-ev=approved]").length !== 1) return "approvals in log: " + document.querySelectorAll("#logtable tr[data-ev=approved]").length;
  return "";'

run "a wrong phrase never approves; reject logs rejected with the reason" '
  S.decisions = {}; S.planOrigin = MON; S.plan = "proposed"; go("plan");
  const id = pid(MON, "llm"), set = (sel, v) => { const el = document.querySelector(sel); el.value = v; el.dispatchEvent(new Event("input")); };
  set("#who", "Test"); set("#phrase", "approve " + pid(RETRIED, "llm"));
  if (!document.querySelector("#approve").disabled) return "approve enabled by another plan id";
  set("#why", "approve " + id); document.querySelector("#reject").click();
  if (S.decisions[id].event !== "rejected") return "event " + S.decisions[id].event;
  go("log"); const evs = [...document.querySelectorAll("#logtable tr[data-pid=\"" + id + "\"]")].map(r => r.dataset.ev);
  if (!evs.includes("rejected")) return "no rejected row"; if (evs.includes("approved")) return "approved row present";
  return "";'

run "rejected twice: greedy fallback stays on the same moment" '
  S.decisions = {}; setPlanState("failed"); go("plan");
  document.querySelector("[data-plan=greedy]").click();
  if (S.planOrigin !== FAILED || S.llm !== "none") return S.planOrigin + " " + S.llm; S.llm = "openai"; return "";'

run "no-moves state: one candidate count, 0" '
  S.plan = "nomoves"; go("plan"); const t = document.querySelector("#plan").textContent;
  if (!t.includes("found 0 legal moves") || !t.includes("Code found 0 legal moves")) return "counts differ";
  if (/found [1-9]\d* legal moves/.test(t)) return "nonzero count shown"; return "";'

run "fixtures are not approvable (Mistral preview, provider error)" '
  S.plan = "proposed"; S.llm = "mistral"; go("plan"); const a = !!document.querySelector("#approve");
  S.llm = "openai"; S.plan = "provider"; go("plan"); const b = !!document.querySelector("#approve"), tl = document.querySelector("#plan a.link");
  S.plan = "proposed"; if (a || b) return "approve shown"; if (tl) return "provider error shows a trace link"; return "";'

run "Evaluation verdict box fully in the first viewport at 1280x800" '
  go("eval"); const r = document.querySelector("#agentverdict").getBoundingClientRect();
  return r.bottom <= window.innerHeight ? "" : "bottom " + Math.round(r.bottom) + " > " + window.innerHeight;'

ab set viewport 1440 900 >/dev/null; ab wait 300 >/dev/null
run "Evaluation verdict box fully in the first viewport at 1440x900" '
  go("eval"); const r = document.querySelector("#agentverdict").getBoundingClientRect();
  return r.bottom <= window.innerHeight ? "" : "bottom " + Math.round(r.bottom) + " > " + window.innerHeight;'

run "Live: real clock past the window shows the expired state" '
  S.live = "ok"; S.clock = "real"; go("live"); const t = document.querySelector("#live").textContent;
  S.clock = "example"; return t.includes("expired") ? "" : "no expired text";'

ab close >/dev/null 2>&1
echo "$FAILS failed"
exit $((FAILS > 0))
