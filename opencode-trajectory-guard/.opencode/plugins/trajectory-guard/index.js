import fs from "fs";

const REGOLO_BASE = process.env.REGOLO_BASE_URL || "https://api.regolo.ai";
const DECISION_MODEL = process.env.TRAJECTORY_DECISION_MODEL || "clef-flash";
const ORCHESTRATOR_MODEL = process.env.TRAJECTORY_ORCHESTRATOR_MODEL || "deepseek-v4.1-flash";
const THRESHOLD = Number(process.env.TRAJECTORY_THRESHOLD || "0.65");
const CHECK_EVERY = Number(process.env.TRAJECTORY_CHECK_EVERY || "2");
const MAX_INTERVENTIONS = Number(process.env.TRAJECTORY_MAX_INTERVENTIONS || "3");
const ONLY_AGENT = process.env.TRAJECTORY_AGENT || ""; // Optional: e.g. "guarded" to scope to one agent
const LOG_PATH = process.env.TRAJECTORY_GUARD_LOG || "";

const sessions = new Map();

function getState(sessionID) {
  if (!sessions.has(sessionID)) {
    sessions.set(sessionID, {
      goal: "",
      actions: [],
      editedFiles: [],
      editsMade: 0,
      postEditFailures: 0,
      stepsSinceCheck: 0,
      interventions: 0,
      lastGuidance: "",
      totalToolCalls: 0,
    });
  }
  return sessions.get(sessionID);
}

function logEvent(entry) {
  if (!LOG_PATH) return;
  try {
    fs.appendFileSync(LOG_PATH, JSON.stringify({ ts: Date.now(), ...entry }) + "\n");
  } catch {}
}

function clip(str, max = 450) {
  const s = typeof str === "string" ? str : JSON.stringify(str ?? "");
  return s.length > max ? s.slice(0, max) + "...[truncated]" : s;
}

async function callClefFlash(apiKey, statePayload) {
  const t0 = performance.now();
  const res = await fetch(`${REGOLO_BASE}/v1/systemone`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${apiKey}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      model: DECISION_MODEL,
      state: statePayload,
      questions: {
        trajectory: {
          type: "choice",
          instructions:
            "Classify the coding operator's current trajectory relative to the original goal. " +
            "Initial exploration (1 to 3 reads or running pytest once before editing) is ON_TRACK. " +
            "Stalling for 4+ tool calls with 0 edits, failing tests after edits, editing unrelated files, or repeating failed steps is OFF_TRACK.",
          criteria: {
            on_track: "Early exploration (<=3 tool calls) or clean edits/tests directly advancing the stated goal.",
            drifting: "Edited the wrong file, broke an invariant/constraint, or still fails tests after editing.",
            looping: "Stalled in repetitive reads/commands (4+ tool calls with 0 edits) or repeating failed attempts without changing strategy.",
            scope_creep: "Modifies unrelated modules, tests, or public signatures outside the stated goal.",
          },
        },
        needs_orchestrator: {
          type: "noul",
          instructions:
            "Should a senior orchestrator intervene right now with corrective instructions? Answer YES if trajectory is drifting, looping (including 4+ tool calls with 0 edits), or scope_creep. Answer NO if trajectory is on_track.",
        },
      },
    }),
    signal: AbortSignal.timeout(8000),
  });
  const latency_ms = Math.round((performance.now() - t0) * 10) / 10;
  if (!res.ok) {
    throw new Error(`clef-flash HTTP ${res.status}: ${await res.text()}`);
  }
  const body = await res.json();
  return {
    trajectory: body.answers?.trajectory?.choice || "on_track",
    confidence: Number(body.answers?.trajectory?.confidence || 0),
    probabilities: body.answers?.trajectory?.probabilities || {},
    needs_orchestrator: Number(body.answers?.needs_orchestrator?.noul || 0),
    input_tokens: Number(body.usage?.input_tokens || 0),
    latency_ms,
  };
}

async function callOrchestrator(apiKey, goal, diagnosis, statePayload) {
  const t0 = performance.now();
  const res = await fetch(`${REGOLO_BASE}/v1/chat/completions`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${apiKey}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      model: ORCHESTRATOR_MODEL,
      temperature: 0.1,
      max_tokens: 320,
      messages: [
        {
          role: "system",
          content:
            "You are a senior software architect orchestrating a fast coding operator. " +
            "The decision gate detected that the operator is off-trajectory. " +
            "Provide 3 to 5 crisp, concrete bullet points telling the operator: " +
            "(1) what wrong assumption or edit to stop/revert, " +
            "(2) the exact root cause, edge cases, and invariant to satisfy, and " +
            "(3) which file to fix and how to verify. No preamble.",
        },
        {
          role: "user",
          content:
            `ORIGINAL GOAL:\n${goal}\n\n` +
            `DECISION GATE DIAGNOSIS: ${diagnosis}\n` +
            `EDITED FILES: ${statePayload.edited_files.join(", ") || "none"}\n` +
            `POST-EDIT FAILURES: ${statePayload.post_edit_failures}\n\n` +
            `RECENT OPERATOR ACTIONS:\n${statePayload.recent_actions.map((a, i) => `${i + 1}. ${a}`).join("\n")}`,
        },
      ],
    }),
    signal: AbortSignal.timeout(25000),
  });
  const latency_ms = Math.round((performance.now() - t0) * 10) / 10;
  if (!res.ok) {
    throw new Error(`orchestrator HTTP ${res.status}: ${await res.text()}`);
  }
  const body = await res.json();
  const text = body.choices?.[0]?.message?.content?.trim() || "";
  return {
    text,
    prompt_tokens: Number(body.usage?.prompt_tokens || 0),
    completion_tokens: Number(body.usage?.completion_tokens || 0),
    latency_ms,
  };
}

export default {
  id: "trajectory-guard",
  async setup(ctx) {
    logEvent({ event: "plugin_loaded", version: ctx?.app?.version || "unknown" });

    await ctx.session.hook("prompt", (event) => {
      const st = getState(event.sessionID);
      if (!st.goal && event?.prompt?.text) {
        st.goal = clip(event.prompt.text, 1500);
        logEvent({ event: "goal_captured", sessionID: event.sessionID, goal_len: st.goal.length });
      }
    });

    await ctx.tool.hook("execute.after", (event) => {
      const sessionID = event.sessionID || event.context?.sessionID;
      if (!sessionID) return;
      const st = getState(sessionID);
      st.totalToolCalls += 1;
      st.stepsSinceCheck += 1;

      if (event.tool === "edit" || event.tool === "write") {
        st.editsMade += 1;
        const p = event.input?.path || event.input?.filePath || "";
        if (p && !st.editedFiles.includes(p)) st.editedFiles.push(p);
      }

      const inputStr = clip(event.input, 200);
      const outStr =
        event.status === "error"
          ? `ERROR: ${clip(event.error?.message || event.error, 300)}`
          : clip(event.result?.content || event.result, 300);
      const isFailure =
        event.status === "error" ||
        /\b(FAILED|FAIL|Traceback|AssertionError|Exit code: [1-9])\b/.test(outStr);

      if (isFailure && st.editsMade > 0) {
        st.postEditFailures += 1;
        st.stepsSinceCheck = CHECK_EVERY;
      }

      st.actions.push(`[${event.tool}] in=${inputStr} -> ${outStr}`);
      if (st.actions.length > 6) st.actions.shift();
    });

    await ctx.session.hook("context", async (event) => {
      if (ONLY_AGENT && event.agent !== ONLY_AGENT) return;
      const apiKey = process.env.REGOLO_API_KEY;
      if (!apiKey) return;
      const st = getState(event.sessionID);
      if (!st.goal || st.actions.length === 0) return;

      const injectGuidance = (guidance) => {
        if (!guidance) return;
        const block =
          "\n\n[ORCHESTRATOR STEERING — FOLLOW IMMEDIATELY]\n" +
          guidance +
          "\n[END ORCHESTRATOR STEERING]";
        if (Array.isArray(event.system) && event.system.length > 0) {
          const first = event.system[0];
          if (typeof first === "object" && first && typeof first.text === "string") {
            first.text += block;
          } else {
            event.system.push({ type: "text", text: block });
          }
        }
      };

      if (st.stepsSinceCheck < CHECK_EVERY || st.interventions >= MAX_INTERVENTIONS) {
        if (st.lastGuidance) injectGuidance(st.lastGuidance);
        return;
      }

      st.stepsSinceCheck = 0;
      const statePayload = {
        goal: st.goal,
        total_tool_calls: st.totalToolCalls,
        edits_made: st.editsMade,
        edited_files: st.editedFiles,
        post_edit_failures: st.postEditFailures,
        recent_actions: st.actions,
      };

      try {
        const decision = await callClefFlash(apiKey, statePayload);
        logEvent({
          event: "clef_decision",
          sessionID: event.sessionID,
          tool_calls: st.totalToolCalls,
          edits_made: st.editsMade,
          ...decision,
        });

        const offTrack =
          decision.trajectory !== "on_track" && decision.needs_orchestrator >= THRESHOLD;
        if (offTrack) {
          st.interventions += 1;
          const orch = await callOrchestrator(
            apiKey,
            st.goal,
            `${decision.trajectory} (needs_orchestrator=${decision.needs_orchestrator.toFixed(2)})`,
            statePayload,
          );
          st.lastGuidance = orch.text;
          logEvent({
            event: "orchestrator_steer",
            sessionID: event.sessionID,
            intervention: st.interventions,
            trajectory: decision.trajectory,
            prompt_tokens: orch.prompt_tokens,
            completion_tokens: orch.completion_tokens,
            latency_ms: orch.latency_ms,
            guidance_preview: clip(orch.text, 240),
          });
          injectGuidance(orch.text);
        } else {
          st.lastGuidance = "";
        }
      } catch (err) {
        logEvent({ event: "guard_error", sessionID: event.sessionID, error: String(err) });
      }
    });
  },
};
