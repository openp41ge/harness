import { test } from "node:test";
import assert from "node:assert/strict";
import { expirySays } from "../src/expiry.js";

test("a token's expiry is said in days, then hours", () => {
  const now = 1_000_000;
  assert.equal(expirySays(now + 30 * 86400, now), "In 30 days");
  assert.equal(expirySays(now + 86400 + 5, now), "Tomorrow");
  assert.equal(expirySays(now + 3 * 3600, now), "In 3 hours");
  assert.equal(expirySays(now + 3600, now), "In 1 hour");
  assert.equal(expirySays(now + 60, now), "Within the hour");
  assert.equal(expirySays(now, now), "Expired");
});
