// The shared cases (cases/manifests.yaml), which the harness's own checks run too: this package
// must agree with them, case by case.
import { strict as assert } from 'node:assert';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { parse } from 'yaml';
import { RULES, checkTexts, validCron } from '../src/index.js';

const { cases } = parse(readFileSync(new URL('../cases/manifests.yaml', import.meta.url), 'utf8'));

for (const c of cases) {
  test(`${c.valid ? 'accepts' : 'refuses'} ${c.name}`, () => {
    const { problems } = checkTexts([c.manifests]);
    if (c.valid) assert.deepEqual(problems, []);
    else {
      assert.ok(c.rule in RULES, `${c.rule} is a rule`);
      assert.ok(problems.some((p) => p.rule === c.rule), `expected ${c.rule}, got ${JSON.stringify(problems)}`);
    }
  });
}

test('every rule has a case', () => {
  const covered = new Set(cases.map((c) => c.rule));
  assert.deepEqual(Object.keys(RULES).filter((r) => !covered.has(r)), []);
});

test('cron fields', () => {
  for (const ok of ['0 4 * * *', '*/5 * * * *', '0 9-17/2 1,15 jan-jun mon-fri', '0 0 * * 7']) assert.ok(validCron(ok), ok);
  for (const bad of ['0 4 * *', '60 * * * *', '* 24 * * *', '* * 0 * *', '*/0 * * * *', '5-1 * * * *', '@daily', 'x * * * *']) assert.ok(!validCron(bad), bad);
});

test('several sets are each checked as their own apply', () => {
  const two = cases.find((c) => c.name === 'a whole set').manifests;
  const other = 'apiVersion: harness.openp41ge.dev/v1\nkind: Set\nmetadata: {name: other}\n';
  const { sets, problems } = checkTexts([two, other]);
  assert.deepEqual(sets.sort(), ['other', 'shop']);
  assert.deepEqual(problems, []);
});

test("a deployment's own policy namespace isn't the package's to know", () => {
  const text = readFileSync(new URL('../../../demo/manifests.yaml', import.meta.url), 'utf8').replace('[openp41ge/reconnaissance]', '[acme/no-customer-data]');
  assert.deepEqual(checkTexts([text]).problems, []);
});
