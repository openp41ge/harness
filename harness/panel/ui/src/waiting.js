// What a live run is waiting on, shown under its chat while it works (runs.js).

/**
 * What a live run is waiting on, from its last event, so it's plain that something's working
 * (the user's choice, 2026-12-27): the model, a review, or a tool.
 */
export function waitingOn(events) {
  const last = events.at(-1);
  if (!last || last.type === "started") return "Starting the agent";
  const tool = (id) => events.find((e) => e.type === "tool_call" && e.id === id)?.tool ?? "the tool";
  switch (last.type) {
    case "user": return "The agent is thinking";
    case "model": return last.tool_calls.length ? "Reviewing the tool call" : "Reviewing the reply";
    case "tool_call": return last.decision === "allow" ? `Running ${last.tool}` : "Stopping";
    case "tool_result":
    case "connections_review": return `Reviewing what ${tool(last.id)} returned`;
    case "result_review":
    case "refused": {
      // Another of the same step's calls to review, or the model's turn again.
      const step = events.findLastIndex((e) => e.type === "model");
      const asked = step < 0 ? 0 : events[step].tool_calls.length;
      const done = events.slice(step + 1).filter((e) => e.type === "tool_call" || e.type === "refused").length;
      return done < asked ? "Reviewing the next tool call" : "The agent is thinking";
    }
    default: return "Finishing";
  }
}
