#!/usr/bin/env node
// Feature pipeline: spec -> building -> ready -> shipped.
// The rules live here, not in prompts, so a step can't be skipped by accident.
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { cpSync, existsSync, mkdirSync, readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const FEATURES = join(ROOT, 'features');

class Stop extends Error {}
const stop = (msg) => { throw new Stop(msg); };
const sha = (text) => createHash('sha256').update(text).digest('hex').slice(0, 16);
const read = (path) => readFileSync(path, 'utf8').replace(/\r\n/g, '\n');

function git(args, { allowFail = false } = {}) {
  const r = spawnSync('git', args, { cwd: ROOT, encoding: 'utf8', maxBuffer: 1 << 28 });
  if (r.error) stop(`Could not run git: ${r.error.message}`);
  if (r.status !== 0 && !allowFail) stop(`git ${args.join(' ')} failed:\n${r.stderr || r.stdout}`);
  return { ok: r.status === 0, out: r.stdout.trimEnd() };
}

const config = () => JSON.parse(read(join(ROOT, 'factory', 'config.json')));
const withTrailer = (message) => (config().commitTrailer ? `${message}\n\n${config().commitTrailer}` : message);
const currentBranch = () => git(['symbolic-ref', '--short', 'HEAD'], { allowFail: true }).out;
const branchExists = (b) => git(['show-ref', '--verify', '--quiet', `refs/heads/${b}`], { allowFail: true }).ok;

function requireRepo() {
  const prefix = git(['rev-parse', '--show-prefix'], { allowFail: true });
  if (!prefix.ok || prefix.out !== '') {
    stop(`${ROOT} is not the root of its own git repository. Run "git init -b main" there first, so commits can't land in a parent repo.`);
  }
  if (!git(['rev-parse', '--verify', 'HEAD'], { allowFail: true }).ok) stop('The repository has no commits yet. Run /factory-setup first.');
}

function requireClean() {
  const dirty = git(['status', '--porcelain', '--', '.', ':(exclude)features']).out;
  if (dirty) stop(`Commit or remove these changes first:\n${dirty}`);
}

// Hash of all committed code except features/, so recording state doesn't invalidate results.
function fingerprint() {
  return sha(git(['ls-tree', '-r', 'HEAD']).out.split('\n').filter((l) => !l.split('\t')[1]?.startsWith('features/')).join('\n'));
}

function feature(arg) {
  const n = /^F?0*(\d+)$/i.exec(arg ?? '')?.[1];
  if (!n) stop('Give a feature number, for example 1 or F001.');
  const id = `F${n.padStart(3, '0')}`;
  const dir = existsSync(FEATURES) && readdirSync(FEATURES).find((d) => d.startsWith(`${id}-`));
  if (!dir) stop(`No feature ${id}. Run "status" to see the list.`);
  return { id, dir, path: join(FEATURES, dir), branch: `feature/${dir}` };
}

const loadState = (f) => JSON.parse(read(join(f.path, 'state.json')));
const saveState = (f, s) => writeFileSync(join(f.path, 'state.json'), JSON.stringify(s, null, 2) + '\n');
const spec = (f) => read(join(f.path, 'spec.md'));

function commitFolder(f, message) {
  const path = `features/${f.dir}`;
  git(['add', '--', path]);
  if (!git(['diff', '--cached', '--quiet', '--', path], { allowFail: true }).ok) git(['commit', '-m', withTrailer(message), '--', path]);
}

function criteria(f) {
  return spec(f).split('\n').flatMap((line) => {
    const m = new RegExp(`^\\s*[-*]\\s.*?(${f.id}-AC(\\d+))\\b`).exec(line);
    return m ? [{ id: m[1], n: m[2], manual: /\(manual\)/i.test(line) }] : [];
  });
}

function validateSpec(f) {
  if (spec(f).includes('[FILL IN')) stop(`features/${f.dir}/spec.md still has [FILL IN] sections.`);
  if (!criteria(f).length) stop(`The spec has no acceptance criteria (lines like "- **${f.id}-AC1** ...").`);
}

function requireOnBranch(f) {
  if (currentBranch() !== f.branch) stop(`Switch to ${f.branch} first.`);
}

function runGates() {
  const { gates } = config();
  if (!gates.length) stop('No gates in factory/config.json. Run /factory-setup first.');
  let passed = true;
  for (const g of gates) {
    console.log(`\n== ${g.name}: ${g.command}`);
    // CI=1 stops test runners from entering watch mode.
    const r = spawnSync(g.command, { cwd: ROOT, shell: true, stdio: ['ignore', 'inherit', 'inherit'], env: { ...process.env, CI: '1' } });
    const ok = r.status === 0;
    console.log(`== ${g.name}: ${ok ? 'PASS' : 'FAIL'}`);
    passed &&= ok;
  }
  return passed;
}

function assertReady(f) {
  requireOnBranch(f);
  requireClean();
  validateSpec(f);
  const s = loadState(f);
  const fp = fingerprint();
  const problems = [];
  if (sha(spec(f)) !== s.approvedSpec) problems.push('spec.md changed after approval. Get the user to agree, then run "approve".');
  if (!s.check?.passed || s.check.fingerprint !== fp) problems.push('No passing "check" for the current commit.');
  for (const c of criteria(f).filter((c) => !c.manual)) {
    const found = git(['grep', '-liE', `${f.id}[-_]AC0*${c.n}([^0-9]|$)`, '--', '.', ':(exclude)features', ':(exclude)factory'], { allowFail: true });
    if (!found.ok) problems.push(`No test mentions ${c.id}.`);
  }
  const reviewPath = join(f.path, 'review.md');
  const review = existsSync(reviewPath) ? read(reviewPath) : '';
  if (!/^Verdict: PASS\s*$/m.test(review)) problems.push('review.md has no "Verdict: PASS".');
  else if (!new RegExp(`^Fingerprint: ${fp}\\s*$`, 'm').test(review)) problems.push('The review is for older code. Review again.');
  if (problems.length) stop(`${f.id} is not ready:\n- ${problems.join('\n- ')}`);
  return s;
}

const commands = {
  new(...words) {
    requireRepo();
    const title = words.join(' ').trim();
    if (!title) stop('Usage: new <title>');
    const base = config().baseBranch;
    if (currentBranch() !== base) stop(`Create features from ${base}, so numbers stay unique.`);
    mkdirSync(FEATURES, { recursive: true });
    const last = Math.max(0, ...readdirSync(FEATURES).map((d) => Number(/^F(\d+)-/.exec(d)?.[1] ?? 0)));
    const id = `F${String(last + 1).padStart(3, '0')}`;
    const slug = title.toLowerCase().replace(/[^a-z0-9]+/g, '-').slice(0, 40).replace(/^-|-$/g, '') || 'feature';
    const f = { path: join(FEATURES, `${id}-${slug}`) };
    mkdirSync(f.path);
    const template = read(join(ROOT, 'factory', 'spec-template.md'));
    writeFileSync(join(f.path, 'spec.md'), template.replaceAll('{{ID}}', () => id).replaceAll('{{TITLE}}', () => title));
    saveState(f, { title, status: 'spec' });
    console.log(`Created features/${id}-${slug}/spec.md`);
  },

  start(arg) {
    requireRepo();
    const f = feature(arg);
    const base = config().baseBranch;
    if (branchExists(f.branch)) stop(`${f.id} is already started. Continue on ${f.branch}.`);
    if (currentBranch() !== base) stop(`Start features from ${base}.`);
    const s = loadState(f);
    if (s.status !== 'spec') stop(`${f.id} is already ${s.status}.`);
    requireClean();
    validateSpec(f);
    if (!config().gates.length) stop('No gates in factory/config.json. Run /factory-setup first.');
    commitFolder(f, `${f.id}: add spec`);
    git(['checkout', '-b', f.branch]);
    saveState(f, { ...s, status: 'building', approvedSpec: sha(spec(f)) });
    commitFolder(f, `${f.id}: start building`);
    console.log(`${f.id} started on ${f.branch}`);
  },

  approve(arg) {
    requireRepo();
    const f = feature(arg);
    requireOnBranch(f);
    validateSpec(f);
    saveState(f, { ...loadState(f), status: 'building', approvedSpec: sha(spec(f)) });
    commitFolder(f, `${f.id}: approve revised spec`);
    console.log(`Recorded the revised spec for ${f.id}`);
  },

  check(arg) {
    if (!arg) { if (!runGates()) stop('Gates failed.'); return; }
    requireRepo();
    const f = feature(arg);
    requireOnBranch(f);
    requireClean();
    const fp = fingerprint();
    const passed = runGates();
    saveState(f, { ...loadState(f), check: { passed, fingerprint: fp, at: new Date().toISOString() } });
    if (!passed) stop('Gates failed.');
    console.log(`\nAll gates passed. Fingerprint: ${fp}`);
  },

  ready(arg) {
    requireRepo();
    const f = feature(arg);
    const s = assertReady(f);
    saveState(f, { ...s, status: 'ready' });
    commitFolder(f, `${f.id}: ready to ship`);
    console.log(`${f.id} is ready. The user can ship it with /factory-ship ${f.id}`);
  },

  ship(arg) {
    requireRepo();
    const f = feature(arg);
    const base = config().baseBranch;
    const s = assertReady(f);
    if (s.status !== 'ready') stop(`${f.id} is ${s.status}. Run "ready" first.`);
    commitFolder(f, `${f.id}: update records`);
    const dirty = git(['status', '--porcelain', '--untracked-files=no']).out;
    if (dirty) stop(`Commit these changes first:\n${dirty}`);
    git(['checkout', base]);
    // Everything tracked was clean above, so a hard reset only discards the attempted merge.
    const undo = (why) => { git(['reset', '--hard', 'HEAD']); git(['checkout', f.branch]); stop(`${why} ${base} is unchanged. Merge ${base} into ${f.branch}, fix it, then check and review again.`); };
    if (!git(['merge', '--no-ff', '--no-commit', f.branch], { allowFail: true }).ok) undo('The merge has conflicts.');
    if (!runGates()) undo('Gates fail on the merged code.');
    if (!git(['diff', '--quiet'], { allowFail: true }).ok) undo('A gate modified tracked files.');
    saveState(f, { ...loadState(f), status: 'shipped', shippedAt: new Date().toISOString() });
    git(['add', '--', `features/${f.dir}`]);
    git(['commit', '-m', withTrailer(`${f.id}: ${s.title}`)]);
    console.log(`\nShipped ${f.id} to ${base} (local only, nothing pushed).`);
  },

  status() {
    requireRepo();
    const dirs = existsSync(FEATURES) ? readdirSync(FEATURES).filter((d) => /^F\d+-/.test(d)).sort() : [];
    if (!dirs.length) return console.log('No features yet. Start with /factory-spec <idea>');
    for (const dir of dirs) {
      const f = { path: join(FEATURES, dir), branch: `feature/${dir}` };
      let s = loadState(f);
      if (s.status !== 'shipped' && currentBranch() !== f.branch && branchExists(f.branch)) {
        s = JSON.parse(git(['show', `${f.branch}:features/${dir}/state.json`]).out);
      }
      console.log(`${dir.split('-')[0]}  ${s.status.padEnd(9)} ${s.title}`);
    }
  },

  install(target) {
    if (!target) stop('Usage: install <path to project>');
    const dest = resolve(target);
    if (!existsSync(dest) || !statSync(dest).isDirectory()) stop(`${dest} is not a folder.`);
    if (dest === ROOT) stop('That is this folder.');
    const files = ['factory/factory.mjs', 'factory/spec-template.md', '.claude/agents/factory-reviewer.md',
      ...['setup', 'spec', 'build', 'ship'].map((n) => `.claude/skills/factory-${n}/SKILL.md`)];
    const copy = (path, write) => {
      const to = join(dest, path);
      if (existsSync(to)) return console.log(`kept existing  ${path}`);
      mkdirSync(dirname(to), { recursive: true });
      write(to);
      console.log(`added          ${path}`);
    };
    for (const p of files) copy(p, (to) => cpSync(join(ROOT, p), to));
    // Fresh project files: this folder's own settings must not leak into another project.
    copy('factory/config.json', (to) => writeFileSync(to, JSON.stringify({ baseBranch: 'main', gates: [] }, null, 2) + '\n'));
    copy('factory/PROJECT.md', (to) => writeFileSync(to, '# Project\n\nNot set up yet. Run `/factory-setup`.\n'));
    if (!existsSync(join(dest, '.git'))) console.log('\nThis folder is not its own git repository yet. /factory-setup will offer to create one.');
    console.log(`\nOpen ${dest} in a new Claude Code session and run /factory-setup`);
  },
};

const [name, ...args] = process.argv.slice(2);
try {
  if (!Object.hasOwn(commands, name ?? '')) stop(`Commands: ${Object.keys(commands).join(', ')}`);
  commands[name](...args);
} catch (e) {
  if (!(e instanceof Stop)) throw e;
  console.error(e.message);
  process.exitCode = 1;
}
