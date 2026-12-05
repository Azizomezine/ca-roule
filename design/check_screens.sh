#!/bin/bash
# Screen checks for the wireframe (round 4). Drives the real page with agent-browser.
# usage: bash design/check_screens.sh [dir]   dir holds wireframe.html (default: design/)
# Exit 0 only when every assertion passes. Displayed numbers are compared with
# design/display_refs.py, which recomputes them from results/ and never reads data.js.
# Mutation proof: bash design/check_mutation.sh (a broken data.js copy must fail this check).
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
DIR="$(cd "${1:-$HERE}" && pwd)"
REFS=$(cd "$HERE/.." && uv run --quiet python design/display_refs.py) || { echo "display_refs failed"; exit 1; }
URL="file://$DIR/wireframe.html"
ab() { timeout 40 agent-browser "$@"; }
ab open "$URL" >/dev/null && ab set viewport 1280 800 >/dev/null && ab wait 800 >/dev/null
for i in 1 2 3; do [ "$(ab eval 'typeof S')" = '"object"' ] && break; ab open "$URL" >/dev/null; ab wait 800 >/dev/null; done

FAILS=0
run() { # name, js body returning "" on pass or a failure message
  local out; out=$(printf '%s' "(() => { try { const REFS = $REFS; $2 } catch (e) { return 'threw: ' + e.message; } })()" | ab eval --stdin)
  if [ "$out" = '""' ]; then echo "ok    $1"; else echo "FAIL  $1: $out"; FAILS=$((FAILS + 1)); fi
}
PRE='const set = (sel, v) => { const el = document.querySelector(sel); el.value = v; el.dispatchEvent(new Event("input")); };
  const askNow = () => newProposal(S.planOrigin, S.llm === "none" ? "greedy" : "llm");
  const reset = () => Object.assign(S, { proposals: [], cur: {}, decisions: {}, inputs: {}, seq: 0, plan: "ready", llm: "openai", trace: "on", planOrigin: MON });
  const shown = tab => document.querySelector("#" + tab).textContent.replace(/\s+/g, " ");
  const missing = (tab, list) => list.filter(t => !shown(tab).includes(t));'

run "default tab is Replay at Mon 30 Nov 07:00" '
  if (S.tab !== "replay") return "tab " + S.tab; if (ORIGINS[S.oi] !== MON) return "moment " + ORIGINS[S.oi]; return "";'

run "displayed Replay numbers match results/ (22 of 30, 61)" "$PRE"'
  S.oi = ORIGINS.indexOf(MON); S.step = 4; go("replay"); const m = missing("replay", REFS.replay); return m.length ? "missing: " + m.join(" | ") : "";'

run "displayed Evaluation numbers match results/ (hits, ratio, CIs, +47.1, -20.9)" "$PRE"'
  S.evalCase = ORIGINS.indexOf(MON); go("eval"); const m = missing("eval", REFS.eval); return m.length ? "missing: " + m.join(" | ") : "";'

run "reveal opens Plan for the same moment, with no proposal yet" "$PRE"'
  reset(); S.oi = ORIGINS.indexOf(RETRIED); S.step = 4; go("replay"); document.querySelector("#toplan").click();
  if (S.tab !== "plan" || S.planOrigin !== RETRIED) return S.tab + " " + S.planOrigin;
  return planView() === "empty" ? "" : "view " + planView();'

run "review controls write no proposals, decisions or log rows" "$PRE"'
  reset(); go("plan"); for (const b of document.querySelectorAll("#wf button[data-k]")) b.click();
  for (const b of document.querySelectorAll("#wf button[data-k]")) b.click();
  S.llm = "openai"; S.plan = "ready"; S.trace = "on";
  return S.proposals.length + Object.keys(S.decisions).length + logRows().length === 0 ? "" : "rows written";'

run "approve the retried plan: header, receipt, what-if and log share one id, 27 bikes" "$PRE"'
  reset(); S.planOrigin = RETRIED; go("plan"); const p = askNow(); render();
  if (!document.querySelector("#plan .sheet header h2").textContent.includes(p.id)) return "header";
  set("#who", "Test"); set("#phrase", "  approve " + p.id + " ");
  if (document.querySelector("#approve").disabled) return "trimmed phrase did not enable Approve";
  document.querySelector("#approve").click();
  const rc = document.querySelector("#plan .call.okc").textContent, wi = document.querySelector("#whatif").textContent;
  if (!rc.includes(p.id) || !rc.includes("27 bikes")) return "receipt " + rc; if (!wi.includes(p.id)) return "what-if id";
  go("log"); const evs = [...document.querySelectorAll("#logtable tr[data-pid=\"" + p.id + "\"]")].map(r => r.dataset.ev);
  for (const ev of ["proposed", "approved", "executed_dry_run"]) if (!evs.includes(ev)) return "log lacks " + ev;
  return document.querySelectorAll("#logtable tr[data-ev=approved]").length === 1 ? "" : "more than one approval";'

run "phrase is case-sensitive; Reject logs rejected with the reason, never approval" "$PRE"'
  reset(); go("plan"); const p = askNow(); render(); set("#who", "Test"); set("#phrase", "APPROVE " + p.id);
  if (!document.querySelector("#approve").disabled) return "uppercase phrase enabled Approve";
  set("#why", "approve " + p.id); document.querySelector("#reject").click();
  if (S.decisions[p.id].event !== "rejected") return "event " + S.decisions[p.id].event;
  go("log"); const evs = [...document.querySelectorAll("#logtable tr[data-pid=\"" + p.id + "\"]")].map(r => r.dataset.ev);
  return evs.includes("rejected") && !evs.includes("approved") ? "" : "log " + evs;'

run "Ask again makes a new id; inputs do not carry to another proposal or moment" "$PRE"'
  reset(); S.planOrigin = FAILED; go("plan"); const a = askNow(); render();
  document.querySelector("[data-plan=ask]").click(); const b = newProposal(FAILED, "llm"); render();
  if (a.id === b.id) return "same id " + a.id;
  S.planOrigin = MON; const c = askNow(); render(); set("#who", "Test"); set("#why", "busy");
  S.planOrigin = RETRIED; askNow(); render();
  if (document.querySelector("#why").value || !document.querySelector("#reject").disabled) return "reason carried over";
  return "";'

run "Friday fallback: greedy is its own proposal, says the model was rejected twice, stays on Friday" "$PRE"'
  reset(); S.planOrigin = FAILED; go("plan"); const a = askNow(); render();
  document.querySelector("[data-plan=greedy]").click(); const g = S.proposals[S.proposals.length - 1];
  if (g.kind !== "greedy" || g.id === a.id || S.planOrigin !== FAILED) return "fallback " + g.kind;
  const t = shown("plan"); if (t.includes("No model key")) return "says No model key";
  if (!t.includes("rejected twice; showing the greedy rule")) return "no fallback reason";
  return t.includes("25 min late") ? "" : "late truck not shown";'

run "no-moves: one count, 0; fixtures have no Approve; failures have no trace link" "$PRE"'
  reset(); S.plan = "nomoves"; go("plan"); const t = shown("plan");
  if (!t.includes("found 0 legal moves") || /found [1-9]\d* legal moves/.test(t)) return "counts";
  for (const v of ["timeout", "http", "tracing"]) { S.plan = v; go("plan"); if (document.querySelector("#approve") || document.querySelector("#plan a.link")) return v; }
  S.plan = "ready"; S.llm = "mistral"; go("plan"); const pv = !!document.querySelector("#approve"); S.llm = "openai";
  return pv ? "preview approvable" : "";'

run "D5: Langfuse off disables Ask with the planning-off message; no proposal can start" "$PRE"'
  reset(); S.trace = "off"; go("plan"); const t = shown("plan"), btn = [...document.querySelectorAll("#plan button")].find(b => b.textContent.startsWith("Ask"));
  S.trace = "on"; if (!t.includes("Langfuse is off: planning is disabled so every plan has a trace")) return "no D5 message";
  if (!btn || !btn.disabled) return "Ask enabled"; return document.querySelector("#approve") ? "approve shown" : "";'

run "D6: a second example of the same recorded case shows no trace link; example label stays on receipt and log" "$PRE"'
  reset(); S.planOrigin = FAILED; go("plan"); const a = askNow(); render(); const l1 = document.querySelectorAll("#plan a.link").length;
  const b = askNow(); render(); const l2 = document.querySelectorAll("#plan a.link").length;
  if (l1 !== 1 || l2 !== 0) return "links " + l1 + " then " + l2;
  if (!shown("plan").includes("trace link appears after a real run")) return "no placeholder";
  S.planOrigin = MON; const p = askNow(); render(); set("#who", "T"); set("#phrase", "approve " + p.id); document.querySelector("#approve").click();
  if (!shown("plan").includes("example of a fresh run")) return "receipt lost the example label";
  go("log"); const rows = [...document.querySelectorAll("#logtable tr[data-pid=\"" + p.id + "\"]")];
  return rows.length === 3 && rows.every(r => r.textContent.includes("example")) ? "" : "log rows not all tagged example";'

run "Friday greedy receipt: only no action vs this plan, never a gpt-4.1 plan number" "$PRE"'
  reset(); S.planOrigin = FAILED; go("plan"); askNow(); render(); document.querySelector("[data-plan=greedy]").click();
  const g = S.proposals[S.proposals.length - 1]; set("#who", "T"); set("#phrase", "approve " + g.id); document.querySelector("#approve").click();
  const w = document.querySelector("#whatif").textContent.replace(/\s+/g, " ");
  if (/gpt-4\.1 plan|greedy plan/.test(w)) return "three-way comparator on the receipt";
  return w.includes("no action · " + AG[FAILED].greedy.zero_bike_min.toLocaleString("en-GB") + " this plan") ? "" : "two-way line missing";'

run "retry timeout shows attempt 1 with its reason, then attempt 2: no answer" "$PRE"'
  reset(); S.plan = "retrytimeout"; go("plan"); const t = shown("plan"); S.plan = "ready";
  if (!t.includes(AG[RETRIED].llm.rejected[0])) return "no attempt 1 reason"; if (!t.includes("no answer (timeout after 120 s)")) return "no attempt 2 line";
  return /not called/.test(t) ? "says not called" : "";'

run "replay controls stay visible while scrolling" '
  S.oi = ORIGINS.indexOf(MON); S.step = 4; go("replay"); window.scrollTo(0, 700); const r = document.querySelector("#replay .rtop").getBoundingClientRect(); window.scrollTo(0, 0);
  return r.top >= 0 && r.top < 90 ? "" : "control bar top " + Math.round(r.top);'

run "approved receipt: big number, network line and timing assumption above y=800" "$PRE"'
  reset(); go("plan"); const p = askNow(); render(); set("#who", "Test"); set("#phrase", "approve " + p.id); document.querySelector("#approve").click();
  window.scrollTo(0, 0); const r = document.querySelector("#whatif").getBoundingClientRect(); const m = missing("plan", REFS.plan);
  if (m.length) return "missing: " + m.join(" | "); return r.bottom <= innerHeight ? "" : "what-if bottom " + Math.round(r.bottom);'

run "Evaluation from a receipt: moment summary and verdict above y=800" "$PRE"'
  S.evalCase = ORIGINS.indexOf(FAILED); S.evalFrom = "plan"; go("eval"); window.scrollTo(0, 0);
  const a = document.querySelector("#momentbox").getBoundingClientRect(), b = document.querySelector("#agentverdict").getBoundingClientRect();
  if (!document.querySelector("#momentbox").textContent.includes("Fri 4 Dec")) return "summary not for Friday";
  return Math.max(a.bottom, b.bottom) <= innerHeight ? "" : "bottom " + Math.round(Math.max(a.bottom, b.bottom));'

ab set viewport 1440 900 >/dev/null; ab wait 300 >/dev/null
run "Evaluation verdict and summary above the fold at 1440x900" '
  go("eval"); window.scrollTo(0, 0); const b = Math.max(document.querySelector("#momentbox").getBoundingClientRect().bottom, document.querySelector("#agentverdict").getBoundingClientRect().bottom);
  return b <= innerHeight ? "" : "bottom " + Math.round(b);'

run "Live: real clock shows expired; Try again stays on the real clock" '
  S.live = "ok"; S.clock = "real"; go("live"); if (!document.querySelector("#live").textContent.includes("expired")) return "no expired";
  S.live = "down"; go("live"); document.querySelector("#retry").click(); return S.clock === "real" ? "" : "retry switched to the example";'

ab close >/dev/null 2>&1
echo "$FAILS failed"
exit $((FAILS > 0))
