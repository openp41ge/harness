import { test } from "node:test";
import assert from "node:assert/strict";
import { waitingOn } from "../src/waiting.js";

const model = (calls) => ({ type: "model", tool_calls: calls.map((name) => ({ name })) });

test("a live run says what it's waiting on", () => {
  assert.equal(waitingOn([]), "Starting the agent");
  assert.equal(waitingOn([{ type: "started" }, { type: "user" }]), "The agent is thinking");
  assert.equal(waitingOn([model(["a"])]), "Reviewing the tool call");
  assert.equal(waitingOn([model([])]), "Reviewing the reply");
  const call = { type: "tool_call", id: "c1", tool: "demo.inbox", decision: "allow" };
  assert.equal(waitingOn([model(["a"]), call]), "Running demo.inbox");
  assert.equal(waitingOn([model(["a"]), call, { type: "tool_result", id: "c1" }]), "Reviewing what demo.inbox returned");
  assert.equal(waitingOn([model(["a"]), call, { type: "tool_result", id: "c1" }, { type: "result_review", id: "c1" }]), "The agent is thinking");
  // Two calls in one step: the second is reviewed before the model's asked again.
  assert.equal(waitingOn([model(["a", "b"]), call, { type: "tool_result", id: "c1" }, { type: "result_review", id: "c1" }]), "Reviewing the next tool call");
  assert.equal(waitingOn([{ type: "reply" }]), "Finishing");
});
