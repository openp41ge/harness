#!/usr/bin/env node
// harness-compat: checks manifests and tool servers against what an openp41ge harness accepts.
//
//   harness-compat manifests <file or folder>... [--json]
//   harness-compat tool-server <manifests file> [--name <tool server>] [--image <image> | --url <url>]
//                  [--secret <credential>=<file>]... [--examples <file>] [--json]
//
// Exits 0 when everything passes, 1 when anything fails, 2 when it's used wrongly.

import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { parse as parseYaml } from 'yaml';
import { checkTexts, parse } from '../src/manifests.js';
import { checkToolServer } from '../src/toolserver.js';

const USAGE = `Usage:
  harness-compat manifests <file or folder>... [--json]
  harness-compat tool-server <manifests file> [--name <tool server>] [--image <image> | --url <url>]
                 [--secret <credential>=<file>]... [--examples <file>] [--json]`;

function fail(message) {
  console.error(`${message}\n\n${USAGE}`);
  process.exit(2);
}

function options(args) {
  const found = { files: [], secret: {}, json: false };
  for (let i = 0; i < args.length; i++) {
    const a = args[i];
    if (a === '--json') found.json = true;
    else if (['--name', '--image', '--url', '--examples'].includes(a)) { if (!args[i + 1]) fail(`${a} needs a value.`); found[a.slice(2)] = args[++i]; }
    else if (a === '--secret') {
      const [name, ...file] = (args[++i] ?? '').split('=');
      if (!name || !file.length) fail('--secret is <credential>=<file>.');
      found.secret[name] = file.join('=');
    } else if (a.startsWith('--')) fail(`Unknown option ${a}.`);
    else found.files.push(a);
  }
  return found;
}

// A folder's YAML files, all the way down.
function yamlFiles(path) {
  if (!statSync(path).isDirectory()) return [path];
  return readdirSync(path).sort().flatMap((n) => (n.startsWith('.') ? [] : statSync(join(path, n)).isDirectory() ? yamlFiles(join(path, n)) : /\.ya?ml$/.test(n) ? [join(path, n)] : []));
}

const [command, ...rest] = process.argv.slice(2);
const opts = options(rest);

if (command === 'manifests') {
  if (!opts.files.length) fail('Give the manifests to check.');
  const files = opts.files.flatMap(yamlFiles);
  const { sets, problems } = checkTexts(files.map((f) => readFileSync(f, 'utf8')));
  if (opts.json) console.log(JSON.stringify({ ok: !problems.length, sets, problems }, null, 2));
  else {
    for (const p of problems) console.log(`✗ ${[p.set, p.manifest].filter(Boolean).join(' / ') || 'manifests'}: ${p.message} [${p.rule}]`);
    console.log(problems.length ? `\n${problems.length} problem${problems.length === 1 ? '' : 's'}: a harness would refuse this.` : `✓ ${sets.length} set${sets.length === 1 ? '' : 's'} (${sets.join(', ')}): a harness would accept ${sets.length === 1 ? 'it' : 'them'}.`);
  }
  process.exit(problems.length ? 1 : 0);
} else if (command === 'tool-server') {
  if (opts.files.length !== 1) fail('Give the one manifests file holding the tool server.');
  const { manifests, problems } = parse(readFileSync(opts.files[0], 'utf8'));
  if (problems.length) fail(problems[0].message);
  const servers = manifests.filter((m) => m?.kind === 'ToolServer' && (!opts.name || m.metadata?.name === opts.name));
  if (servers.length !== 1) fail(servers.length ? 'There are several tool servers there: give --name.' : `There's no ToolServer${opts.name ? ` ${opts.name}` : ''} there.`);
  const examples = opts.examples ? parseYaml(readFileSync(opts.examples, 'utf8'))?.examples ?? [] : [];
  const { ok, checks } = await checkToolServer(servers[0].spec ?? {}, { image: opts.image, url: opts.url, secrets: opts.secret, examples });
  if (opts.json) console.log(JSON.stringify({ ok, checks }, null, 2));
  else {
    const marks = { pass: '✓', fail: '✗', warn: '!', skip: '-' };
    for (const c of checks) console.log(`${marks[c.status]} ${c.check}: ${c.message}`);
    console.log(ok ? `\n✓ ${servers[0].metadata.name}: a harness can run it.` : `\n✗ ${servers[0].metadata.name}: fix what's marked ✗.`);
  }
  process.exit(ok ? 0 : 1);
} else {
  fail(command ? `Unknown command ${command}.` : 'Give a command.');
}
