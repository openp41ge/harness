// Checking a tool server's image against its manifest, as an openp41ge harness will use it: started
// sealed (as the harness's launcher starts it), its healthcheck answered, exactly its declared tools
// offered over MCP, each described with a valid input schema, wrong arguments refused, its record
// tool taking events (a repeat too), and the project's own example calls answered as expected.
//
// What it can't prove: that a read tool changes nothing, or that a tool only returns data and never
// acts as an agent. Those are behaviour, which the harness's policy reviewer and each tool's kind
// cover when it runs.
//
// Each check is { check, status: 'pass' | 'fail' | 'warn' | 'skip', message }.

import { execFile } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { chmodSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { promisify } from 'node:util';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StreamableHTTPClientTransport } from '@modelcontextprotocol/sdk/client/streamableHttp.js';
import Ajv2020 from 'ajv/dist/2020.js';
import { schemas } from './manifests.js';

const run = promisify(execFile);
// What the harness's manager does: the port a tool server serves on, how much of a result it passes
// to the model, and how long it waits for a record tool.
export const TOOL_PORT = 8000;
// What a harness reviews of a result before the agent reads it (four pieces of 12,000): more stops the run.
export const MAX_RESULT = 48_000;
export const RECORD_TIMEOUT_MS = 30_000;

const ajv = new Ajv2020({ allErrors: true, strict: false });
const validSpec = ajv.compile(schemas.toolServer);

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const textOf = (result) => (result?.content ?? []).filter((c) => c.type === 'text').map((c) => c.text).join('\n');

/** Starts the image sealed, as the harness does: its port published on this computer only. */
async function start(spec, image, secrets, docker) {
  const name = `harness-compat-${randomBytes(4).toString('hex')}`;
  const folder = mkdtempSync(join(tmpdir(), 'harness-compat-'));
  const args = ['run', '-d', '--rm', '--name', name,
    // (Its own name as localhost, so a server that only answers requests to its own name, as the
    // harness's own demo does, answers this check's, sent to localhost.)
    '--hostname', 'localhost',
    '--read-only', '--tmpfs', '/tmp:size=64m,mode=1777', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges:true',
    '--user', '65534:65534', '--pids-limit', '128', '--init', '--memory', '1g',
    '-p', `127.0.0.1::${TOOL_PORT}`];
  const env = { ...(spec.env ?? {}), HARNESS_SET: 'compat', HARNESS_MODEL: 'compat-test', HARNESS_TOOL_PORT: String(TOOL_PORT) };
  for (const [k, v] of Object.entries(env)) args.push('-e', `${k}=${v}`);
  const missing = [];
  for (const credential of spec.credentials ?? []) {
    let path = secrets[credential];
    if (!path) {
      // (An empty file in its place, as the harness would fail to start it without one.)
      path = join(folder, credential);
      writeFileSync(path, '');
      chmodSync(path, 0o444);
      missing.push(credential);
    }
    args.push('-v', `${path}:/run/secrets/${credential}:ro`);
  }
  args.push(image, ...(spec.command ?? []));
  await run(docker, args);
  const { stdout } = await run(docker, ['port', name, String(TOOL_PORT)]);
  const port = stdout.trim().split('\n')[0].split(':').pop();
  return { url: `http://localhost:${port}`, missing, stop: async () => { await run(docker, ['rm', '-f', name]).catch(() => {}); rmSync(folder, { recursive: true, force: true }); } };
}

async function healthy(base, path, seconds) {
  const until = Date.now() + seconds * 1000;
  for (;;) {
    try {
      const answer = await fetch(new URL(path, base), { signal: AbortSignal.timeout(5000) });
      if (answer.ok) return true;
    } catch { /* not yet */ }
    if (Date.now() >= until) return false;
    await sleep(1000);
  }
}

// Arguments that break a tool's input schema, if it says what's required: none of them.
const wrongArguments = (schema) => (Array.isArray(schema?.required) && schema.required.length ? {} : null);

// A JSON Schema, checked as one: compiled without its $schema, which may name an older draft.
function schemaProblem(schema) {
  if (!schema || typeof schema !== 'object') return 'it has no input schema';
  const { $schema, ...rest } = schema;
  try { new Ajv2020({ strict: false }).compile(rest); return null; } catch (error) { return error.message; }
}

/**
 * Checks a tool server. `spec` is its manifest's spec; give `image` to start it (Docker needed), or
 * `url` for one already running (where its healthcheck and /mcp are). `secrets` maps a credential's
 * name to a file to mount for it; `examples` are the project's own calls:
 * [{ tool, arguments, expect: { error, contains, matches } }].
 */
export async function checkToolServer(spec, { image, url, secrets = {}, examples = [], docker = 'docker' } = {}) {
  const checks = [];
  const say = (check, status, message) => checks.push({ check, status, message });
  if (!validSpec(spec)) {
    for (const e of validSpec.errors) say('manifest', 'fail', `spec${e.instancePath} ${e.message}`);
    return { ok: false, checks };
  }
  let server = null;
  let client = null;
  try {
    if (url) server = { url: url.replace(/\/$/, ''), missing: [], stop: async () => {} };
    else server = await start(spec, image ?? spec.image, secrets, docker);
    for (const c of server.missing) say('credentials', 'warn', `No file given for ${c}: it was started with an empty one (--secret ${c}=<file>).`);

    // Its healthcheck, as the manager waits for it.
    const { path, timeout_seconds: seconds = 60 } = spec.healthcheck;
    if (!(await healthy(server.url, path, seconds))) {
      say('healthcheck', 'fail', `GET ${path} didn't answer 2xx within ${seconds} seconds.`);
      return { ok: false, checks };
    }
    say('healthcheck', 'pass', `GET ${path} answered.`);

    client = new Client({ name: 'harness-compat-test-utils', version: '1' });
    await client.connect(new StreamableHTTPClientTransport(new URL(`${server.url}/mcp`)));
    const { tools } = await client.listTools();
    const declared = Object.keys(spec.tools);
    const offered = tools.map((t) => t.name);
    const missing = declared.filter((n) => !offered.includes(n));
    const extra = offered.filter((n) => !declared.includes(n));
    if (missing.length) say('tools', 'fail', `It doesn't offer ${missing.join(', ')}, which its manifest declares.`);
    if (extra.length) say('tools', 'fail', `It offers ${extra.join(', ')}, which its manifest doesn't declare (the harness never offers them, so its image and manifest have drifted).`);
    if (!missing.length && !extra.length) say('tools', 'pass', `It offers exactly its ${declared.length} declared tools.`);

    for (const tool of tools.filter((t) => declared.includes(t.name))) {
      const kind = spec.tools[tool.name];
      if (!tool.description?.trim()) say(`${tool.name}: description`, 'fail', 'It has no description: the model reads it to know what the tool does.');
      const problem = schemaProblem(tool.inputSchema);
      say(`${tool.name}: input schema`, problem ? 'fail' : 'pass', problem ?? 'Valid JSON Schema.');
      if (kind === 'record') continue;
      // Wrong arguments are refused, before anything's done with them.
      const wrong = wrongArguments(tool.inputSchema);
      if (!wrong) { say(`${tool.name}: wrong arguments`, 'skip', 'It requires no arguments, so there are none to leave out.'); continue; }
      let refused;
      try { refused = (await client.callTool({ name: tool.name, arguments: wrong })).isError === true; } catch { refused = true; }
      say(`${tool.name}: wrong arguments`, refused ? 'pass' : 'fail', refused ? 'Called without its required arguments, it refused.' : 'Called without its required arguments, it ran.');
    }

    // Its record tools: each event taken, a repeat (same run and seq) too, as the manager sends one
    // when it isn't sure the first arrived. (Whether it keeps the repeat once is the business's
    // store's to show: this can only see that it took it.)
    for (const name of declared.filter((n) => spec.tools[n] === 'record' && offered.includes(n))) {
      const tool = tools.find((t) => t.name === name);
      const runId = `compat-${randomBytes(4).toString('hex')}`;
      const event = (seq) => ({ run: runId, set: 'compat', agent: 'compat', seq, event: { type: seq ? 'ended' : 'started', at: new Date().toISOString() } });
      const { $schema, ...schema } = tool.inputSchema ?? {};
      let fits = false;
      try { fits = new Ajv2020({ strict: false }).compile(schema)(event(0)); } catch { /* reported above */ }
      if (!fits) { say(`${name}: record`, 'fail', 'Its input schema doesn\'t take the manager\'s event: { run, set, agent, seq, event }.'); continue; }
      const failures = [];
      for (const [what, seq] of [['the first event', 0], ['the same event again', 0], ['the next event', 1]]) {
        const began = Date.now();
        try {
          const result = await client.callTool({ name, arguments: event(seq) }, undefined, { timeout: RECORD_TIMEOUT_MS });
          if (result.isError) failures.push(`${what}: refused (${textOf(result).slice(0, 200)})`);
          else if (Date.now() - began > RECORD_TIMEOUT_MS) failures.push(`${what}: took over ${RECORD_TIMEOUT_MS / 1000} seconds`);
        } catch (error) { failures.push(`${what}: ${error.message}`); }
      }
      say(`${name}: record`, failures.length ? 'fail' : 'pass', failures.length ? failures.join('; ') : 'It took an event, the same event again, and the next.');
    }

    // The project's own calls.
    for (const [i, example] of examples.entries()) {
      const what = `example ${i + 1} (${example.tool})`;
      if (!declared.includes(example.tool)) { say(what, 'fail', `${example.tool} isn't one of its declared tools.`); continue; }
      let result;
      try { result = await client.callTool({ name: example.tool, arguments: example.arguments ?? {} }); } catch (error) { result = { isError: true, content: [{ type: 'text', text: error.message }] }; }
      const text = textOf(result);
      const expect = example.expect ?? {};
      const wrong = [];
      if (typeof expect.error === 'boolean' && expect.error !== (result.isError === true)) wrong.push(expect.error ? 'it should have been an error' : `it was an error: ${text.slice(0, 200)}`);
      for (const piece of [expect.contains ?? []].flat()) if (!text.includes(piece)) wrong.push(`it doesn't contain ${JSON.stringify(piece)}`);
      if (expect.matches && !new RegExp(expect.matches).test(text)) wrong.push(`it doesn't match /${expect.matches}/`);
      say(what, wrong.length ? 'fail' : 'pass', wrong.length ? wrong.join('; ') : 'As expected.');
      if (text.length > MAX_RESULT) say(what, 'warn', `Its result is ${text.length} characters: a harness reviews ${MAX_RESULT} before the agent reads it, and a longer result stops the run.`);
    }
  } catch (error) {
    say('run', 'fail', error.message);
  } finally {
    await client?.close().catch(() => {});
    await server?.stop();
  }
  return { ok: !checks.some((c) => c.status === 'fail'), checks };
}
