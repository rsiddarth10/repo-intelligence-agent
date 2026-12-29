import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const SPEC = '# F001\n\n- **F001-AC1** adds numbers\n- **F001-AC2** looks nice (manual)\n';

function project(t) {
  const dir = mkdtempSync(join(tmpdir(), 'factory test-'));
  t.after(() => rmSync(dir, { recursive: true, force: true, maxRetries: 5 }));
  mkdirSync(join(dir, 'factory'));
  for (const f of ['factory.mjs', 'spec-template.md']) cpSync(join(HERE, f), join(dir, 'factory', f));
  const p = {
    dir,
    write: (path, text) => writeFileSync(join(dir, path), text),
    read: (path) => readFileSync(join(dir, path), 'utf8'),
    git: (...a) => { const r = spawnSync('git', a, { cwd: dir, encoding: 'utf8' }); assert.equal(r.status, 0, r.stderr); return r.stdout.trim(); },
    run: (...a) => { const r = spawnSync('node', ['factory/factory.mjs', ...a], { cwd: dir, encoding: 'utf8' }); return { ok: r.status === 0, out: r.stdout + r.stderr }; },
    ok: (...a) => { const r = p.run(...a); assert.ok(r.ok, r.out); return r.out; },
    fails: (re, ...a) => { const r = p.run(...a); assert.ok(!r.ok, 'expected failure'); assert.match(r.out, re); },
    commit: (m) => { p.git('add', '-A'); p.git('commit', '-qm', m); },
  };
  p.write('factory/config.json', JSON.stringify({ baseBranch: 'main', gates: [{ name: 'test', command: 'node gate.js' }] }));
  p.write('gate.js', "process.exit(require('fs').existsSync('broken') ? 1 : 0)");
  p.git('init', '-q', '-b', 'main');
  p.git('config', 'user.name', 'Test');
  p.git('config', 'user.email', 'test@example.com');
  p.commit('init');
  return p;
}

const F = 'features/F001-add-numbers';
function started(t) {
  const p = project(t);
  p.ok('new', 'Add numbers');
  p.write(`${F}/spec.md`, SPEC);
  p.ok('start', '1');
  return p;
}
function review(p, verdict = 'PASS') {
  const fp = /Fingerprint: (\w+)/.exec(p.ok('check', '1'))[1];
  p.write(`${F}/review.md`, `Verdict: ${verdict}\nFingerprint: ${fp}\n`);
}
function readied(t) {
  const p = started(t);
  p.write('add.test.js', '// F001-AC1');
  p.commit('add');
  review(p);
  p.ok('ready', 'F001');
  return p;
}

test('a feature goes from spec to shipped', (t) => {
  const p = readied(t);
  p.git('checkout', '-q', 'main');
  assert.match(p.ok('status'), /F001\s+ready/);
  p.git('checkout', '-q', 'feature/F001-add-numbers');
  p.ok('ship', '1');
  assert.equal(p.git('branch', '--show-current'), 'main');
  assert.ok(existsSync(join(p.dir, 'add.test.js')));
  assert.match(p.ok('status'), /F001\s+shipped/);
  assert.equal(p.git('status', '--porcelain'), '');
});

test('an unfinished spec cannot start', (t) => {
  const p = project(t);
  p.ok('new', 'Add numbers');
  p.fails(/FILL IN/, 'start', '1');
});

test('ready needs a check, a test per criterion and a passing review', (t) => {
  const p = started(t);
  p.fails(/No passing "check"[\s\S]*No test mentions F001-AC1\.[\s\S]*Verdict/, 'ready', '1');
  p.write('add.test.js', '// F001-AC10');
  p.commit('wrong id');
  review(p, 'FAIL');
  p.fails(/No test mentions F001-AC1\.[\s\S]*Verdict/, 'ready', '1');
});

test('code changed after review, or a changed spec, is refused', (t) => {
  const p = readied(t);
  p.write('late.js', '1');
  p.commit('late change');
  p.fails(/older code/, 'ship', '1');
  review(p);
  p.write(`${F}/spec.md`, SPEC.replace('adds', 'subtracts'));
  p.fails(/changed after approval/, 'ready', '1');
  p.ok('approve', '1');
  p.ok('ready', '1');
});

test('a merge that breaks the gates leaves main untouched', (t) => {
  const p = readied(t);
  p.git('checkout', '-q', 'main');
  p.write('broken', '');
  p.commit('break main');
  const before = p.git('rev-parse', 'main');
  p.git('checkout', '-q', 'feature/F001-add-numbers');
  p.fails(/Gates fail on the merged code/, 'ship', '1');
  assert.equal(p.git('rev-parse', 'main'), before);
  assert.equal(p.git('branch', '--show-current'), 'feature/F001-add-numbers');
  assert.equal(p.git('status', '--porcelain'), '');
});

test('a conflicting merge leaves main untouched', (t) => {
  const p = readied(t);
  p.git('checkout', '-q', 'main');
  p.write('add.test.js', '// other');
  p.commit('conflict');
  p.git('checkout', '-q', 'feature/F001-add-numbers');
  p.fails(/conflicts/, 'ship', '1');
  assert.equal(p.git('status', '--porcelain'), '');
});

test('it refuses to run inside a parent repository', (t) => {
  const p = project(t);
  mkdirSync(join(p.dir, 'child'));
  cpSync(join(p.dir, 'factory'), join(p.dir, 'child', 'factory'), { recursive: true });
  const r = spawnSync('node', ['child/factory/factory.mjs', 'new', 'x'], { cwd: p.dir, encoding: 'utf8' });
  assert.equal(r.status, 1);
  assert.match(r.stderr, /not the root of its own git repository/);
});

test('install adds the factory and keeps existing files', (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'factory install-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  mkdirSync(join(dir, 'factory'));
  writeFileSync(join(dir, 'factory', 'PROJECT.md'), 'mine');
  const r = spawnSync('node', [join(HERE, 'factory.mjs'), 'install', dir], { encoding: 'utf8' });
  assert.equal(r.status, 0, r.stderr);
  assert.equal(readFileSync(join(dir, 'factory', 'PROJECT.md'), 'utf8'), 'mine');
  assert.ok(existsSync(join(dir, '.claude', 'skills', 'factory-build', 'SKILL.md')));
});
