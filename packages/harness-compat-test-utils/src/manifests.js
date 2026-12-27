// Checking a project's manifests as an openp41ge harness's config API will: their shape, against
// the JSON Schemas in schemas/v1, then what a schema can't say (the harness's harness/config.py,
// which this mirrors: the shared cases in cases/manifests.yaml are run against both, so they agree).
//
// A problem is { set, manifest, rule, message }: `rule` is a stable id (see RULES), `manifest` says
// which one ("Agent nightly"), and `message` says what to change.

import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import Ajv2020 from 'ajv/dist/2020.js';
import { parseAllDocuments } from 'yaml';

const HERE = dirname(fileURLToPath(import.meta.url));
const SCHEMAS = join(HERE, '..', 'schemas', 'v1');
const read = (name) => JSON.parse(readFileSync(join(SCHEMAS, name), 'utf8'));

export const API_VERSION = 'harness.openp41ge.dev/v1';
export const schemas = {
  manifest: read('manifest.schema.json'),
  set: read('set.schema.json'),
  toolServer: read('toolserver.schema.json'),
  agent: read('agent.schema.json'),
  policy: read('policy.schema.json'),
};
/** The harness's own policies (openp41ge/...), by id, and whether every agent has it (base). */
export const policies = read('policies.json').policies;

/** Every rule a problem can name. */
export const RULES = {
  yaml: 'The file must be valid YAML.',
  schema: 'A manifest must match the schema for its kind.',
  'set-missing': 'A set is applied whole: its Set manifest must be among its manifests.',
  duplicate: 'A kind and name appear once in a set.',
  'credential-not-held': "A tool server uses only its set's credentials.",
  'pull-secret-not-held': "A pull secret is one of the set's credentials.",
  'image-digest': 'An image pulled from a registry is named by its digest.',
  'timezone': 'A set\'s timezone is an IANA time zone.',
  'tool-server-unknown': "An agent names only its own set's tool servers.",
  'policy-unknown': "An agent names only policies the harness has: in the openp41ge namespace, the harness's own; in its set's namespace, the set's own Policy manifests (a deployment's own namespaces aren't known here).",
  'set-named-openp41ge': "No set is named openp41ge: a set's name is its policies' namespace, and openp41ge is the harness's.",
  'record-to': 'record_to names a tool of kind record among the agent\'s tool servers.',
  'report-to': 'report_to, if given, names a tool of kind report among the agent\'s tool servers.',
  'tool-ref': "keep.tool_results and latest_only name the agent's own tools, as server.tool.",
  cron: 'A schedule is five cron fields.',
  'trigger-twice': 'An agent gives triggers or schedule, not both.',
  'catch-up-window': "A schedule's catch_up_window is at most 7 days.",
  'egress-port': "An egress host's port is 1 to 65535.",
};

const ajv = new Ajv2020({ allErrors: true, strict: false });
for (const name of ['set', 'toolServer', 'agent', 'policy']) ajv.addSchema(schemas[name]);
const validate = ajv.compile(schemas.manifest);

const DIGEST = /^[a-z0-9][a-z0-9._/:-]*@sha256:[0-9a-f]{64}$/;

/** Whether a cron expression is five fields a harness takes. */
export function validCron(expression) {
  const fields = String(expression).trim().split(/\s+/);
  if (fields.length !== 5) return false;
  const NAMES = [null, null, null, 'jan feb mar apr may jun jul aug sep oct nov dec'.split(' '), 'sun mon tue wed thu fri sat'.split(' ')];
  const RANGES = [[0, 59], [0, 23], [1, 31], [1, 12], [0, 7]];
  return fields.every((field, i) => field.split(',').every((part) => {
    const [range, step, ...rest] = part.split('/');
    if (rest.length || (step !== undefined && !/^\d+$/.test(step)) || step === '0') return false;
    if (range === '*') return true;
    const ends = range.split('-');
    if (ends.length > 2) return false;
    const value = (text) => {
      const named = NAMES[i]?.indexOf(text.toLowerCase());
      if (named !== undefined && named >= 0) return named + (i === 3 ? 1 : 0);
      return /^\d+$/.test(text) ? Number(text) : NaN;
    };
    const [low, high] = ends.map(value);
    const [min, max] = RANGES[i];
    if (ends.some((e) => Number.isNaN(value(e)))) return false;
    if (low < min || low > max || (high !== undefined && (high < min || high > max || high < low))) return false;
    return true;
  }));
}

/** A catch-up window (90m, 2h, 1d) in seconds. */
export function windowSeconds(value) {
  const match = /^([1-9][0-9]*)([mhd])$/.exec(String(value));
  return match ? Number(match[1]) * { m: 60, h: 3600, d: 86400 }[match[2]] : NaN;
}

function validZone(name) {
  if (typeof name !== 'string' || !(name.includes('/') || name === 'UTC')) return false;
  try { new Intl.DateTimeFormat('en', { timeZone: name }); return true; } catch { return false; }
}

const label = (m) => `${m?.kind ?? 'Manifest'} ${m?.metadata?.name ?? '?'}`;
const listOf = (v) => (Array.isArray(v) ? v : []);

/**
 * The manifests in a YAML text (several between --- lines), each as a plain object. A text that
 * isn't YAML gives a problem instead.
 */
export function parse(text) {
  const documents = parseAllDocuments(text);
  const problems = documents.flatMap((d) => d.errors.map((e) => ({ set: null, manifest: null, rule: 'yaml', message: e.message })));
  if (problems.length) return { manifests: [], problems };
  return { manifests: documents.map((d) => d.toJS()).filter((m) => m != null), problems: [] };
}

/** Which set a manifest belongs to. */
const setOf = (m) => (m?.kind === 'Set' ? m?.metadata?.name : m?.metadata?.set) ?? null;

/**
 * Checks manifests as the config API checks each set's apply. Manifests of several sets may be
 * given at once: each set is checked as its own apply. Returns { sets, problems }.
 */
export function checkManifests(manifests) {
  const problems = [];
  const sets = new Map();
  for (const m of manifests) {
    if (!validate(m)) {
      for (const e of validate.errors) problems.push({ set: setOf(m), manifest: label(m), rule: 'schema', message: `${e.instancePath || '/'} ${e.message}` });
      continue;
    }
    const name = setOf(m);
    if (!sets.has(name)) sets.set(name, []);
    sets.get(name).push(m);
  }
  for (const [name, group] of sets) problems.push(...checkSet(name, group));
  return { sets: [...sets.keys()], problems };
}

function checkSet(name, group) {
  const problems = [];
  const say = (m, rule, message) => problems.push({ set: name, manifest: m ? label(m) : null, rule, message });
  const seen = new Set();
  for (const m of group) {
    const key = `${m.kind} ${m.metadata.name}`;
    if (seen.has(key)) say(m, 'duplicate', `${key} is there twice.`);
    seen.add(key);
  }
  const set = group.find((m) => m.kind === 'Set');
  if (!set) { say(null, 'set-missing', `Give the Set ${name} too: an apply holds all of the set.`); return problems; }
  const spec = set.spec ?? {};
  const credentials = listOf(spec.credentials);
  if (spec.timezone != null && !validZone(spec.timezone)) say(set, 'timezone', `${spec.timezone} isn't a time zone, such as Europe/London.`);
  const servers = new Map(group.filter((m) => m.kind === 'ToolServer').map((m) => [m.metadata.name, m.spec]));
  for (const m of group.filter((x) => x.kind === 'ToolServer')) {
    const s = m.spec;
    for (const c of listOf(s.credentials)) if (!credentials.includes(c)) say(m, 'credential-not-held', `It names credential ${c}, which ${name} doesn't hold.`);
    if (s.pull_secret && !credentials.includes(s.pull_secret)) say(m, 'pull-secret-not-held', `pull_secret names ${s.pull_secret}, which ${name} doesn't hold.`);
    if ((s.pull_secret || s.image.includes('@')) && !DIGEST.test(s.image)) say(m, 'image-digest', 'An image pulled from a registry is named by its digest, as name@sha256:<64 hex digits>.');
    for (const host of Array.isArray(s.egress) ? s.egress : []) {
      const port = String(host).includes(':') ? Number(String(host).split(':').pop()) : 443;
      if (!(port > 0 && port < 65536)) say(m, 'egress-port', `${host}: a port is 1 to 65535.`);
    }
  }
  const ids = new Set(policies.map((p) => p.id));
  const own = new Set(group.filter((x) => x.kind === 'Policy').map((x) => `${name}/${x.metadata.name}`));
  if (name === 'openp41ge') say(set, 'set-named-openp41ge', 'A set can\'t be named openp41ge: its policies would be in the harness\'s own namespace.');
  for (const m of group.filter((x) => x.kind === 'Agent')) {
    const s = m.spec;
    const tools = listOf(s.tools);
    for (const t of tools) if (!servers.has(t)) say(m, 'tool-server-unknown', `${name} has no tool server ${t}.`);
    for (const p of listOf(s.policies)) {
      if (String(p).startsWith('openp41ge/') && !ids.has(p)) say(m, 'policy-unknown', `There's no policy ${p}.`);
      // The set's own: one of its Policy manifests, named <set>/<name> (the user's choice, 2026-12-27).
      if (String(p).startsWith(`${name}/`) && !own.has(p)) say(m, 'policy-unknown', `${name} has no Policy ${String(p).slice(name.length + 1)}: give its Policy manifest in the apply.`);
    }
    const ref = (r) => {
      const [server, tool] = String(r).split('.');
      return tools.includes(server) && servers.has(server) && Object.hasOwn(servers.get(server).tools, tool ?? '') ? servers.get(server).tools[tool] : null;
    };
    if (ref(s.record_to) !== 'record') say(m, 'record-to', `record_to names ${s.record_to}, which isn't a tool of kind record among its tool servers.`);
    if (s.report_to != null && ref(s.report_to) !== 'report') say(m, 'report-to', `report_to names ${s.report_to}, which isn't a tool of kind report among its tool servers.`);
    for (const r of [...listOf(s.latest_only), ...listOf(s.keep?.tool_results)]) if (ref(r) === null) say(m, 'tool-ref', `${r} isn't one of its tools (server.tool).`);
    if (s.triggers && s.schedule) say(m, 'trigger-twice', 'Give triggers or schedule, not both.');
    for (const schedule of [s.schedule, ...listOf(s.triggers).map((t) => t.schedule)].filter(Boolean)) {
      if (!validCron(schedule.cron)) say(m, 'cron', `${schedule.cron} isn't five cron fields.`);
      if (schedule.catch_up_window && windowSeconds(schedule.catch_up_window) > 7 * 86400) say(m, 'catch-up-window', `catch_up_window ${schedule.catch_up_window} is over 7 days.`);
    }
  }
  return problems;
}

/** Checks YAML texts, as files' contents: { sets, problems }. */
export function checkTexts(texts) {
  const all = texts.map(parse);
  const yamlProblems = all.flatMap((r) => r.problems);
  const result = checkManifests(all.flatMap((r) => r.manifests));
  return { sets: result.sets, problems: [...yamlProblems, ...result.problems] };
}
