// The panel's plain-language schedules (src/cron.js). Run with: node --test test/
import { strict as assert } from "node:assert";
import { test } from "node:test";
import { describeCron, describeSeconds } from "../src/cron.js";

const said = {
  "0 */6 * * *": "Every day at 00:00, 06:00, 12:00 and 18:00",
  "0 4 * * *": "Every day at 04:00",
  "30 7 * * 1-5": "On weekdays at 07:30",
  "0 9 * * 0,6": "At weekends at 09:00",
  "0 9 * * sat,sun": "At weekends at 09:00",
  "0 8 * * 1": "On Mondays at 08:00",
  "0 8 * * 1,4": "On Mondays and Thursdays at 08:00",
  "0 8 * * 7": "On Sundays at 08:00",
  "0 0 1 * *": "On the 1st of every month at 00:00",
  "0 0 1,15 * *": "On the 1st and 15th of every month at 00:00",
  "0 0 1 1 *": "On the 1st in January at 00:00",
  "0 12 * 6-8 *": "Every day in June, July and August at 12:00",
  "0 6 1 * 1": "On the 1st, or on Mondays at 06:00",
  "*/15 * * * *": "Every 15 minutes",
  "* * * * *": "Every minute",
  "*/5 * * * 1-5": "Every 5 minutes, on weekdays",
  "*/10 9 * * *": "Every 10 minutes from 09:00 to 09:59",
  "0 * * * *": "Every hour, on the hour",
  "15 * * * *": "Every hour at 15 minutes past",
  "0,30 9,17 * * *": "Every day at 09:00, 09:30, 17:00 and 17:30",
  "5 */2 * * *": "Every 2 hours, at 05 minutes past",
};

for (const [cron, text] of Object.entries(said)) {
  test(`says ${cron} as "${text}"`, () => assert.equal(describeCron(cron), text));
}

test("gives nothing for what it can't say for sure", () => {
  for (const cron of ["0 4 * *", "0 25 * * *", "0 4 L * *", "0 4 * * 1#2", "0-30/7 1-23/2 * * *", "x y z a b"]) {
    assert.equal(describeCron(cron), null, cron);
  }
});

test("says lengths of time", () => {
  assert.equal(describeSeconds(7200), "2 hours");
  assert.equal(describeSeconds(5400), "90 minutes");
  assert.equal(describeSeconds(86400), "1 day");
  assert.equal(describeSeconds(3600), "1 hour");
});
