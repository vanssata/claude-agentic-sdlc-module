#!/usr/bin/env node
// RiskRails installer (Claude Code, Codex and Antigravity). Node 18+, stdlib only.
//   npx riskrails [--target auto|claude|codex|both|antigravity] [--plan pro|team-pro|team-max|max|ultra|balanced-max]
//                 [--fable auto|yes|no] [--codex-plan free|go|plus|pro-100|pro-200|pro-500|business|balanced-max] [--dry-run]
//                 [--context default|economy] [--statusline-context yes|no]
//                 [--statusline riskrails|own] [--home DIR] [--codex-home DIR] [--yes] [--version]
//   npx riskrails --uninstall [--target T] [--home DIR] [--codex-home DIR] [--dry-run] [--yes]
// --target defaults to auto: discover marked instances, otherwise check PATH.
// --plan   Claude only: pro, team-pro (Team Standard seat), team-max (Team Premium seat), max
//          or ultra (max's settings, larger budgets; max20, max-20x and max_20x are aliases
//          of ultra, here and in an earlier install's record). Defaults to auto-detect from
//          ~/.claude.json (organizationType, organizationRateLimitTier, the seat tiers for a
//          Team org). On a terminal the detected plan is proposed and Enter confirms it (a plan
//          recorded by an earlier install is the proposal); without one, or with --yes, the
//          detection is used and printed on stderr. --plan skips the question.
//          balanced-max is never detected, only chosen: a Max account where only the session
//          runs Opus 5.5 (200k window). It also selects the Codex balanced-max profile unless
//          --codex-plan is given.
// --fable  Claude only. auto = yes on max, ultra and team-max, no on pro and team-pro.
// --codex-plan  Codex only: free, go, plus, pro-100, pro-200, pro-500, business or balanced-max.
//          Defaults to auto-detect from the ChatGPT login in ~/.codex/auth.json
//          (chatgpt_plan_type); a pro login does not say which Pro it is, so pro-200 is proposed
//          (an earlier install's pro-100 or pro-500 is kept); assumes pro-200 when it cannot tell.
//          `pro` alone, the name before the split, is refused: the human names the tier.
// --context  default leaves each runtime its own context window and compaction, and
//          context-guard only warns. economy writes the plan's autoCompactWindow (800 000 on
//          Max, 300 000 on Pro) and the guard also holds a prompt back past 120% of it.
//          Without economy, an autoCompactWindow equal to the plan's is removed; any other
//          value is the user's and stays. Recorded in riskrails/profile.json as `context`.
// --statusline-context  yes (default) shows the model, effort and context use in the
//          statusline: the first line in Claude Code (`--context`), `model-with-reasoning`
//          and `context-used` in Codex's [tui] status_line. no leaves that line out (Claude:
//          removes `--context`; Codex: adds nothing and removes nothing); not recorded.
// --statusline  Claude only. riskrails (default) writes the plugin's statusline on every
//          install and update: the model, effort and context line and the prompt line
//          (user@host:cwd | branch | 5h/7d limits | cost), over a statusline command of your
//          own (the old command is printed and kept in riskrails/statusline.json). own keeps
//          your command behind the quota check, as before 3.2, and brings a replaced one
//          back. The choice is recorded in riskrails/statusline.json; a later install
//          without --statusline keeps it.
// --all-instances  discover marked Claude, Codex and Gemini homes under HOME.
// --antigravity-home DIR  Gemini root containing config/plugins. Uses agy.
// Repeat home flags to select a set. Use --uninstall with a home to remove just that instance.
// --home / --codex-home  the runtime homes (default ~/.claude and ~/.codex; the environment
//          variables CLAUDE_DIR and CODEX_DIR mean the same). Naming exactly one of them under
//          --target auto installs that runtime alone.
// --dry-run prints everything that would be written, per runtime, and writes nothing.
// --uninstall  moves what the installer wrote out of each home into backups/<stamp>/ and edits the
//          shared files: our hook entries, the statusline, the settings keys the recorded plan
//          renders (only where still equal) and the managed block. Nothing is deleted. Codex
//          config.toml, the plugin and every project's .ai/ stay. Only --target, --home,
//          --codex-home, --dry-run and --yes go with it (exit 2 otherwise); without a terminal it
//          needs --yes or --dry-run. A second run finds nothing to do.
// A run's backups go to backups/<YYYY-MM-DD>/ in each home; when that exists already, to
// backups/<YYYY-MM-DD>T<HHMMSS>/, then the same with -2, -3: a backup never overwrites another.
// On a terminal each choice no flag names is an arrow-key menu, in this order: runtime (only
//          without --target, --home and --codex-home), plan, fable (max, ultra, team-max),
//          context, statusline, codex plan. The proposal above is highlighted and Enter
//          confirms it (an undetected plan proposes pro); ↑/↓ or k/j, Home/End and 1-9 move;
//          Esc, q or Ctrl-C stop with nothing written (exit 130). RISKRAILS_MENU=off or 0, or
//          TERM=dumb: the typed plan question instead. --yes or no terminal: no question.
//
// This is the port of the install.sh that shipped up to 2.0.2: the same tree, the same
// messages, the same backups (backups/<date>/<path> under the runtime's home). JSON merges
// run here; the profile, the Codex agents, config.toml and the managed block are rendered
// by the Python scripts the package ships, each run as `python3 -I`. Idempotent: re-running
// updates in place and never duplicates a hook entry or a managed block.
'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawnSync } = require('child_process');
const uninstall = require('./uninstall');
const wizard = require('./wizard');
const modelUpdate = require('./model-update');

const SRC = path.resolve(__dirname, '..');
const out = (s) => fs.writeSync(1, s + '\n');
const err = (s) => fs.writeSync(2, s + '\n');

function die(msg, code) { err(msg); process.exit(code); }

// ------------------------------------------------------------------ arguments
const env = process.env;
let CLAUDE_DIR_GIVEN = !!env.CLAUDE_DIR, CODEX_DIR_GIVEN = !!env.CODEX_DIR;
let CLAUDE_DIR = env.CLAUDE_DIR || env.CLAUDE_CONFIG_DIR || path.join(os.homedir(), '.claude');
let CODEX_DIR = env.CODEX_DIR || env.CODEX_HOME || path.join(os.homedir(), '.codex');
const HOME = env.HOME || os.homedir();
// One alias map for a plan given or read: Max 20x is Ultra. It mirrors ALIASES in
// scripts/resolve-profile.py and PLAN_ALIASES in skills/ai-task/rr_state/profile.py. Codex `pro`
// has no alias on purpose (the human picks pro-100, pro-200 or pro-500).
const PLAN_ALIASES = { max20: 'ultra', 'max-20x': 'ultra', max_20x: 'ultra' };
const CODEX_PRO_SPLIT = "the recorded plan 'pro' was split into pro-100, pro-200 and pro-500: pick yours";

let PLAN = '', FABLE = 'auto', DRY = false, TARGET = 'auto', PLAN_GIVEN = false;
let CODEX_PLAN = '', CODEX_PLAN_GIVEN = false, YES = false;
let CONTEXT = 'default', STATUSLINE_CONTEXT = 'yes', STATUSLINE = 'riskrails', STATUSLINE_GIVEN = false;
// A flag that names a choice skips its menu on a terminal (bin/menu.js).
let TARGET_GIVEN = false, FABLE_GIVEN = false, CONTEXT_GIVEN = false, UNINSTALL = false;
const requested = [], forwarded = [];
let allInstances = false;
const UNINSTALL_FLAGS = ['--antigravity-home', '--all-instances', '--uninstall', '--target', '--home', '--codex-home', '--dry-run', '--yes', '-y'];

function version() {
  try { return JSON.parse(fs.readFileSync(path.join(SRC, 'package.json'), 'utf8')).version || 'unknown'; }
  catch (e) { return 'unknown'; }
}

function usage() {
  const text = fs.readFileSync(__filename, 'utf8').split('\n');
  const end = text.findIndex((l, i) => i > 0 && !l.startsWith('//'));
  out(text.slice(1, end).map((l) => l.replace(/^\/\/ ?/, '')).join('\n'));
}

{
  const argv = process.argv.slice(2);
  for (let i = 0; i < argv.length; i++) {
    const start = i;
    let a = argv[i], val = null;
    const eq = a.indexOf('=');
    if (a.startsWith('--') && eq > 0) { val = a.slice(eq + 1); a = a.slice(0, eq); }
    const take = () => {
      if (val === '') die('riskrails: missing value for ' + a, 2);
      if (val !== null) return val;
      const v = argv[++i];
      if (v === undefined || v === '') die('riskrails: missing value for ' + a, 2);
      return v;
    };
    switch (a) {
      case '--target': TARGET = take(); TARGET_GIVEN = true; break;
      case '--plan': PLAN = take(); PLAN_GIVEN = true; break;
      case '--fable': FABLE = take(); FABLE_GIVEN = true; break;
      case '--codex-plan': CODEX_PLAN = take(); CODEX_PLAN_GIVEN = true; break;
      case '--context': CONTEXT = take(); CONTEXT_GIVEN = true; break;
      case '--statusline-context': STATUSLINE_CONTEXT = take(); break;
      case '--statusline': STATUSLINE = take(); STATUSLINE_GIVEN = true; break;
      case '--all-instances': allInstances = true; break;
      case '--antigravity-home': requested.push(['antigravity', path.resolve(take())]); break;
      case '--home': CLAUDE_DIR = path.resolve(take()); requested.push(['claude', CLAUDE_DIR]); CLAUDE_DIR_GIVEN = true; break;
      case '--codex-home': CODEX_DIR = path.resolve(take()); requested.push(['codex', CODEX_DIR]); CODEX_DIR_GIVEN = true; break;
      case '--dry-run': DRY = true; break;
      case '--yes': case '-y': YES = true; break;
      case '--uninstall': UNINSTALL = true; break;
      case '--version': case '-v': out(version()); process.exit(0); break;
      case '-h': case '--help': usage(); process.exit(0); break;
      default: die('unknown option: ' + argv[i], 2);
    }
    if (!['--target', '--all-instances', '--home', '--codex-home', '--antigravity-home'].includes(a))
      forwarded.push(...argv.slice(start, i + 1));
  }
  const stray = UNINSTALL ? argv.filter((a) => a.startsWith('-')).map((a) => a.split('=')[0]).find((a) => !UNINSTALL_FLAGS.includes(a)) : '';
  if (stray) die(`riskrails: ${stray} does not go with --uninstall; expected only ${UNINSTALL_FLAGS.filter((f) => f !== '-y').join(', ')} (see --help)`, 2);
  if (UNINSTALL && !DRY && !YES && process.stdin.isTTY !== true) {
    die('riskrails: --uninstall needs a terminal to confirm and this is not one; pass --yes to uninstall anyway, or --dry-run to print the plan', 2);
  }
}
if (!['auto', 'claude', 'codex', 'both', 'antigravity'].includes(TARGET)) {
  die(`--target must be auto|claude|codex|both (got '${TARGET}')`, 2);
}
if (!['default', 'economy'].includes(CONTEXT)) die(`--context must be default|economy (got '${CONTEXT}')`, 2);
if (!['yes', 'no'].includes(STATUSLINE_CONTEXT)) {
  die(`--statusline-context must be yes|no (got '${STATUSLINE_CONTEXT}')`, 2);
}
if (!['riskrails', 'own'].includes(STATUSLINE)) die(`--statusline must be riskrails|own (got '${STATUSLINE}')`, 2);
const major = Number(process.versions.node.split('.')[0]);
if (major < 18) die('riskrails needs Node 18 or newer (this is ' + process.versions.node + ')', 1);

function onPath(cmd) {
  for (const dir of (env.PATH || '').split(':')) {
    if (!dir) continue;
    const p = path.join(dir, cmd);
    try { fs.accessSync(p, fs.constants.X_OK); if (fs.statSync(p).isFile()) return true; } catch (e) { /* next */ }
  }
  return false;
}
if (!onPath('python3')) die('python3 is required', 1);
{
  const pv = spawnSync('python3', ['-c', "import sys; print('%d.%d' % sys.version_info[:2])"],
    { env, encoding: 'utf8', timeout: 10000, stdio: ['ignore', 'pipe', 'pipe'] });
  const lines = (pv.stdout || '').split('\n').map((l) => l.trim()).filter(Boolean);
  const found = (lines.length ? lines[lines.length - 1] : '').match(/^(\d+)\.(\d+)$/) || [];
  if (!found.length || Number(found[1]) < 3 || (Number(found[1]) === 3 && Number(found[2]) < 11)) {
    let why = '';
    if (!found.length) {
      const errLine = ((pv.stderr || '').split('\n').map((l) => l.trim()).find(Boolean)) || '';
      const parts = [];
      if (pv.error) parts.push(`error ${pv.error.code || pv.error.message}`);
      if (pv.status !== null && pv.status !== undefined && pv.status !== 0) parts.push(`exit status ${pv.status}`);
      if (pv.signal) parts.push(`signal ${pv.signal}`);
      if (errLine) parts.push(`stderr: ${errLine}`);
      why = parts.length ? ` - ${parts.join(', ')}` : ' - no version on stdout';
    }
    die(`python3 3.11 or newer is required (found ${found.length ? found[0] : 'unknown'}${why})`, 1);
  }
}

// ------------------------------------------------------------------ helpers
const exists = (p) => fs.existsSync(p);                       // follows symlinks, as [ -e ]
const isDir = (p) => { try { return fs.statSync(p).isDirectory(); } catch (e) { return false; } };
const isFile = (p) => { try { return fs.statSync(p).isFile(); } catch (e) { return false; } };
const isLink = (p) => { try { return fs.lstatSync(p).isSymbolicLink(); } catch (e) { return false; } };
const read = (p) => fs.readFileSync(p, 'utf8');
const readJSON = (p) => JSON.parse(read(p));
const pretty = (v) => JSON.stringify(v, null, 2);
const mkdirp = (p) => fs.mkdirSync(p, { recursive: true });
const rmrf = (p) => fs.rmSync(p, { recursive: true, force: true });
const isObj = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);
const clone = (v) => JSON.parse(JSON.stringify(v));

// The order `ls` and a glob print in, the same on every machine: bytewise.
function lsSort(names) { return names.sort((a, b) => (a < b ? -1 : a > b ? 1 : 0)); }
const ls = (dir) => lsSort(fs.readdirSync(dir).filter((n) => !n.startsWith('.')));
// `<dir>/*<suffix>` as bash expands it: sorted, dot files excluded.
const glob = (dir, suffix) => (isDir(dir) ? ls(dir).filter((n) => n.endsWith(suffix)).map((n) => path.join(dir, n)) : []);

function sameFile(a, b) {                                      // cmp -s
  try { return fs.readFileSync(a).equals(fs.readFileSync(b)); } catch (e) { return false; }
}

const skipped = (name, skip) => (Array.isArray(skip) ? skip.includes(name) : name === skip);

// diff -rq [-x <name>...]: the same names, kinds and file contents, symlinks followed.
function sameTree(a, b, exclude) {
  let sa, sb;
  try { sa = fs.statSync(a); sb = fs.statSync(b); } catch (e) { return false; }
  if (sa.isDirectory() !== sb.isDirectory()) return false;
  if (!sa.isDirectory()) return sameFile(a, b);
  const names = (d) => fs.readdirSync(d).filter((n) => !skipped(n, exclude)).sort();
  const na = names(a), nb = names(b);
  if (na.length !== nb.length || na.some((n, i) => n !== nb[i])) return false;
  return na.every((n) => sameTree(path.join(a, n), path.join(b, n), exclude));
}

// cp -r: directories, files and symlinks as they are (a link keeps its own target).
function copyTree(src, dst, skip) {
  const st = fs.lstatSync(src);
  if (st.isSymbolicLink()) { fs.symlinkSync(fs.readlinkSync(src), dst); return; }
  if (!st.isDirectory()) { fs.copyFileSync(src, dst); return; }
  fs.mkdirSync(dst, { mode: st.mode & 0o7777 });
  for (const n of fs.readdirSync(src)) {
    if (skipped(n, skip)) continue;
    copyTree(path.join(src, n), path.join(dst, n), skip);
  }
}

function countFiles(dir) {                                     // find <dir> -type f | wc -l
  let n = 0;
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    if (e.isDirectory()) n += countFiles(path.join(dir, e.name));
    else if (e.isFile()) n += 1;
  }
  return n;
}

function chmodX(p) { fs.chmodSync(p, fs.statSync(p).mode | 0o111); }

// jq's `*`: objects merge key by key, recursively; anything else is replaced.
function deepMerge(a, b) {
  if (!isObj(a) || !isObj(b)) return clone(b);
  const r = clone(a);
  for (const [k, v] of Object.entries(b)) r[k] = isObj(r[k]) && isObj(v) ? deepMerge(r[k], v) : clone(v);
  return r;
}

// jq -S: keys sorted at every level, for a comparison that ignores key order.
function sortedJSON(v) {
  if (Array.isArray(v)) return '[' + v.map(sortedJSON).join(',') + ']';
  if (isObj(v)) return '{' + Object.keys(v).sort().map((k) => JSON.stringify(k) + ':' + sortedJSON(v[k])).join(',') + '}';
  return JSON.stringify(v);
}

// Python's json.dump(..., indent=2): ensure_ascii escapes every non-ASCII character.
const asciiJSON = (v) => pretty(v).replace(/[\u0080-￿]/g, (c) => '\\u' + c.charCodeAt(0).toString(16).padStart(4, '0'));

const spaced = (n) => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ' ');   // "{:,}" with spaces

function python(args, opts = {}) {
  const r = spawnSync('python3', ['-I', ...args], {
    env: opts.env || env, encoding: 'utf8',
    stdio: ['ignore', opts.capture === false ? 'inherit' : 'pipe', 'inherit'],
  });
  if (r.error) throw r.error;
  if (r.status !== 0 && !opts.allowFail) {
    if (r.stdout) fs.writeSync(1, r.stdout);
    if (ACTIVE_TARGET) throw new Error(`python3 ${path.basename(args[0])} failed (exit ${r.status})`);
    die(`riskrails: python3 ${path.basename(args[0])} failed (exit ${r.status})`, r.status || 1);
  }
  return r.stdout || '';
}

const pad2 = (n) => String(n).padStart(2, '0');
// RISKRAILS_NOW names the run's clock (a local time, 2026-03-04T05:06:07): the backup stamp is the one place it matters.
const now = env.RISKRAILS_NOW ? new Date(env.RISKRAILS_NOW) : new Date();
const BACKUP_DATE = `${now.getFullYear()}-${pad2(now.getMonth() + 1)}-${pad2(now.getDate())}`;

// <date> when backups/<date> is free in the home, else <date>T<HHMMSS>, else that with -2, -3: pure, `taken` asks the disk.
function backupStamp(at, taken) {
  const day = `${at.getFullYear()}-${pad2(at.getMonth() + 1)}-${pad2(at.getDate())}`;
  if (!taken(day)) return day;
  const time = `${day}T${pad2(at.getHours())}${pad2(at.getMinutes())}${pad2(at.getSeconds())}`;
  let name = time;
  for (let n = 2; taken(name); n++) name = `${time}-${n}`;
  return name;
}
const STAMPS = new Map();
function stampOf(root, preview = DRY) {
  if (STAMPS.has(root)) return STAMPS.get(root);
  const base = path.join(root, 'backups');
  if (preview) return backupStamp(now, (n) => fs.existsSync(path.join(base, n)));
  mkdirp(base);
  const stamp = backupStamp(now, (n) => {
    try { fs.mkdirSync(path.join(base, n)); return false; }
    catch (e) { if (e.code === 'EEXIST') return true; throw e; }
  });
  STAMPS.set(root, stamp);
  return stamp;
}

// flock belongs to the open file description shared with the Python child.
// Node keeps its descriptor until exit, including on an interrupted install.
function lockHome(root) {
  const fd = fs.openSync(root, 'r');
  const lock = spawnSync('python3', ['-I', '-c', 'import fcntl; fcntl.flock(3, fcntl.LOCK_EX | fcntl.LOCK_NB)'],
    { stdio: ['ignore', 'ignore', 'pipe', fd], env });
  if (lock.status !== 0) die(`riskrails: cannot lock ${root} for update; check for another installer and retry`, 1);
}
const utcStamp = () => new Date().toISOString().replace(/\.\d{3}Z$/, 'Z');

const JOURNALS = {};
let ACTIVE_TARGET = '', ACTIVE_PATH = '', LAST_WRITE = '';
function journal(root, file, content, completed = false) {
  const rel = path.relative(root, file);
  if (rel.startsWith('..' + path.sep) || path.isAbsolute(rel)) throw new Error(`managed path outside home: ${file}`);
  const dir = path.join(root, 'backups', stampOf(root));
  const manifest = path.join(dir, 'manifest.json');
  if (!JOURNALS[root]) {
    const data = { writes: {} };
    if (!isFile(path.join(root, 'riskrails/profile.json'))) {
      // Only a live, unpublished install can claim its journal. Uninstall moves
      // this marker with riskrails/, so an old backup cannot claim a later home.
      const pending = path.join(root, 'riskrails', '.pending-' + stampOf(root));
      mkdirp(path.dirname(pending));
      fs.writeFileSync(pending, ACTIVE_TARGET, { flag: 'wx' });
      data.runtime = ACTIVE_TARGET;
      data.managed = ownershipPlans[ACTIVE_TARGET].managed;
    }
    JOURNALS[root] = data;
  }
  const data = JOURNALS[root];
  if (!completed) data.writes[rel] = { existed: data.writes[rel]?.existed ?? exists(file), sha256: modelUpdate.digest(content), completed: false };
  else data.writes[rel].completed = true;
  mkdirp(dir);
  fs.writeFileSync(manifest + '.tmp', pretty(data) + '\n');
  fs.renameSync(manifest + '.tmp', manifest);
}

function writeManaged(root, file, content) {
  ACTIVE_PATH = path.relative(root, file);
  const bytes = Buffer.isBuffer(content) ? content : Buffer.from(content);
  const inputs = ownershipPlans[ACTIVE_TARGET]?.inputs;
  if (inputs?.has(file)) {
    const actual = isFile(file) ? modelUpdate.digest(read(file)) : null;
    if (actual !== inputs.get(file)) throw new Error(`${file} changed after preflight; run again`);
  }
  if (isFile(file) && fs.readFileSync(file).equals(bytes)) return;
  journal(root, file, bytes);
  if (exists(file)) backupFile(file, root);
  mkdirp(path.dirname(file));
  const destination = isLink(file) ? fs.realpathSync(file) : file;
  const tmp = destination + `.riskrails-${process.pid}.tmp`;
  const mode = isFile(file) ? fs.statSync(file).mode & 0o777 : 0o644;
  fs.writeFileSync(tmp, bytes, { mode });
  if (inputs?.has(file) && inputs.get(file) !== (isFile(file) ? modelUpdate.digest(read(file)) : null)) {
    fs.unlinkSync(tmp);
    throw new Error(`${file} changed after preflight; run again`);
  }
  fs.renameSync(tmp, destination);
  if (!fs.readFileSync(file).equals(bytes)) throw new Error(`readback failed: ${file}`);
  journal(root, file, bytes, true);
  if (inputs?.has(file)) inputs.set(file, modelUpdate.digest(bytes));
  LAST_WRITE = ACTIVE_PATH;
}

// A line from the terminal, as `read -r -p`: the prompt on stderr.
function ask(prompt) {
  fs.writeSync(2, prompt);
  const buf = Buffer.alloc(1);
  const bytes = [];
  for (;;) {
    let n;
    try { n = fs.readSync(0, buf, 0, 1, null); } catch (e) { if (e.code === 'EAGAIN') continue; break; }
    if (n === 0 || buf[0] === 10) break;
    bytes.push(buf[0]);
  }
  return Buffer.from(bytes).toString('utf8');
}
const interactive = () => !YES && process.stdin.isTTY === true;

// A choice on a terminal, as an arrow-key menu: bin/menu.js runs as a child that owns the
// terminal (raw mode, the menu on stderr) and writes the picked value to stdout. null means
// no menu — not a terminal, RISKRAILS_MENU=off|0, TERM=dumb, or the child could not take the
// terminal (exit 3) — and the caller asks as before. An abort exits 130 here, before anything
// is written: every menu runs in claudeRender/codexRender, ahead of the apply steps.
const menuOff = () => !interactive() || ['off', '0'].includes(env.RISKRAILS_MENU) || env.TERM === 'dumb';
function choose(title, items, initial, why) {
  if (menuOff() || initial < 0) return null;
  const spec = JSON.stringify({ title, why: why || '', items, initial });
  const r = spawnSync(process.execPath, [path.join(__dirname, 'menu.js')],
    { stdio: ['inherit', 'pipe', 'inherit'], env: { ...env, RISKRAILS_MENU_SPEC: spec }, encoding: 'utf8' });
  if (r.status === 0 && items.some((it) => it.value === r.stdout)) return r.stdout;
  if (r.status === 130 || r.signal) {
    if (r.signal) err(`riskrails: the menu was stopped by ${r.signal}; run \`stty sane\` if the terminal misbehaves`);
    die('riskrails: aborted — nothing was written', 130);
  }
  return null;
}
const pick = (values, notes) => values.map((v, i) => ({ value: v, label: v, note: notes[i] || '' }));

// --context on a terminal, asked once: by the Claude branch, else before the Codex plan.
let CONTEXT_ASKED = false;
function askContext() {
  if (CONTEXT_GIVEN || CONTEXT_ASKED) return;
  CONTEXT_ASKED = true;
  const c = choose('context', pick(['default', 'economy'], ["each runtime's own context window and compaction",
    "the plan's autoCompactWindow; context-guard also holds a prompt back past 120% of it"]), 0);
  if (c) CONTEXT = c;
}
// --statusline on a terminal: the mode riskrails/statusline.json records is the proposal, read as
// statuslineGate reads it. Only a different pick counts as given, so Enter keeps today's run.
function askStatusline() {
  if (STATUSLINE_GIVEN) return;
  let mode = '';
  try {
    const r = readJSON(path.join(CLAUDE_DIR, 'riskrails', 'statusline.json'));
    if (isObj(r) && ['riskrails', 'own'].includes(r.mode)) mode = r.mode;
  } catch (e) { /* none yet */ }
  const MODES = ['riskrails', 'own'];
  const v = choose('statusline', pick(MODES, ["the plugin's statusline over your own command (kept, --statusline own brings it back)",
    'your own statusline command, behind the quota check']), MODES.indexOf(mode || 'riskrails'),
  mode ? 'recorded by the previous install' : '');
  if (v && v !== (mode || 'riskrails')) { STATUSLINE = v; STATUSLINE_GIVEN = true; }
}

// ------------------------------------------------------------------ runtime detection
const instances = require('./instances');
const googleHome = env.GEMINI_HOME || (env.ANTIGRAVITY_HOME &&
  (path.basename(env.ANTIGRAVITY_HOME) === 'antigravity-cli' ? path.dirname(env.ANTIGRAVITY_HOME) : env.ANTIGRAVITY_HOME));
function runInstances(entries) {
  if (!entries.length) die('No matching instances found', 1);
  try {
    process.exit(instances.run(entries, { source: SRC, remove: UNINSTALL, dry: DRY, yes: YES, ask, args: forwarded }));
  } catch (e) { die(e.message, 2); }
}
if (allInstances && requested.length) die('Use --all-instances or explicit homes, not both', 2);
if (requested.some(([rt]) => TARGET !== 'auto' && TARGET !== rt && !(TARGET === 'both' && rt !== 'antigravity')))
  die('Home does not match --target', 2);
if (requested.length > 1) {
  try { instances.unique(requested); } catch (e) { die(e.message, 2); }
}
if (requested.some(([rt]) => rt === 'antigravity') || new Set(requested.map(([rt]) => rt)).size < requested.length)
  runInstances(requested);
if (requested.length && TARGET === 'auto') TARGET = requested.length === 2 ? 'both' : requested[0][0];
if (TARGET === 'antigravity' && !allInstances)
  runInstances([['antigravity', path.resolve(googleHome || path.join(HOME, '.gemini'))]]);
const autoDiscover = TARGET === 'auto' && !requested.length && !CLAUDE_DIR_GIVEN && !CODEX_DIR_GIVEN &&
  !UNINSTALL && !PLAN_GIVEN && !FABLE_GIVEN && !CODEX_PLAN_GIVEN;
if (allInstances || autoDiscover) {
  const active = { claude: env.CLAUDE_DIR || env.CLAUDE_CONFIG_DIR, codex: env.CODEX_DIR || env.CODEX_HOME,
    antigravity: googleHome };
  const entries = instances.discover(HOME, active, TARGET);
  if (allInstances || entries.some(([rt, dir]) => rt === 'antigravity' || dir !== path.join(HOME, '.' + rt))) {
    if (autoDiscover) {
      for (const rt of ['claude', 'codex']) {
        if (onPath(rt)) entries.push([rt, path.join(HOME, '.' + rt)]);
      }
    }
    runInstances(entries);
  }
}
let DO_CLAUDE = false, DO_CODEX = false;
const skippedRuntime = (rt, dir) => err(`${rt}: ${dir} found but no ${rt} on PATH — skipped (--target ${rt} for it alone, --target both for both)`);
if (TARGET === 'claude') DO_CLAUDE = true;
else if (TARGET === 'codex') DO_CODEX = true;
else if (TARGET === 'both') { DO_CLAUDE = true; DO_CODEX = true; }
else if (CLAUDE_DIR_GIVEN && !CODEX_DIR_GIVEN) DO_CLAUDE = true;
else if (CODEX_DIR_GIVEN && !CLAUDE_DIR_GIVEN) DO_CODEX = true;
else {
  // The executable is the runtime; a directory alone is not. A plan flag still names it.
  if (onPath('claude') || PLAN_GIVEN || FABLE_GIVEN) DO_CLAUDE = true;
  else if (isDir(CLAUDE_DIR)) skippedRuntime('claude', CLAUDE_DIR);
  if (onPath('codex') || CODEX_PLAN_GIVEN) DO_CODEX = true;
  else if (isDir(CODEX_DIR)) skippedRuntime('codex', CODEX_DIR);
}
if (!DO_CLAUDE && !DO_CODEX) {
  err(`No supported runtime found.

Looked for a \`claude\` or \`codex\` executable on PATH and found neither (an
existing ~/.claude or ~/.codex directory alone does not count). Install Claude
Code or Codex first, or name the runtime yourself:

  npx riskrails --target claude      # Claude Code only
  npx riskrails --target codex       # Codex only
  npx riskrails --target both        # both, whether or not they are detected`);
  process.exit(1);
}
// ------------------------------------------------------------------ wizard
// With the menu on, one screen per choice and a review before any write (spec ui-first-approvals
// R15-R17). It sets every choice and its *_GIVEN flag, so the single menus below never ask.
// A dry run, --yes, no terminal, RISKRAILS_MENU=off|0 and TERM=dumb keep today's prompts.
let WIZARD_COMMAND = '';
const STEP_KEY = { 'codex plan': 'codexPlan' };
function wizardPick(spec) {
  const menu = { title: spec.title, why: '', initial: spec.initial, step: { n: spec.step, names: spec.trail },
    items: spec.items.map(({ value, label, note }) => ({ value, label, desc: note })), back: spec.step > 1, color: true };
  if (spec.multi) { menu.multi = true; menu.checked = spec.items.filter((it) => it.checked).map((it) => it.value); }
  const r = spawnSync(process.execPath, [path.join(__dirname, 'menu.js')],
    { stdio: ['inherit', 'pipe', 'inherit'], env: { ...env, RISKRAILS_MENU_SPEC: JSON.stringify(menu) }, encoding: 'utf8' });
  if (r.status === 0) return { value: spec.multi ? r.stdout.split(',').filter(Boolean) : r.stdout };
  if (r.status === 4) return { back: true };
  if (r.status === 130 || r.signal) {
    if (r.signal) err(`riskrails: the menu was stopped by ${r.signal}; run \`stty sane\` if the terminal misbehaves`);
    die('riskrails: aborted — nothing was written', 130);
  }
  return die(`riskrails: the wizard menu could not take the terminal (exit ${r.status}); expected a terminal, run with --yes or RISKRAILS_MENU=off instead`, 1);
}
const shellWord = (w) => (/^[\w@%+=:,./-]+$/.test(w) ? w : `'${w.replace(/'/g, "'\\''")}'`);
// The flag command the picks stand for, with the homes this run was given; its --dry-run is the review.
function wizardCommand(choices) {
  const argv = [...wizard.flags(choices).argv];
  if (choices.target !== 'codex' && (CLAUDE_DIR_GIVEN || env.CLAUDE_CONFIG_DIR)) argv.push('--home', CLAUDE_DIR);
  if (choices.target !== 'claude' && (CODEX_DIR_GIVEN || env.CODEX_HOME)) argv.push('--codex-home', CODEX_DIR);
  return argv;
}
function wizardReview(argv) {
  const r = spawnSync(process.execPath, [__filename, ...argv.slice(2), '--dry-run'], { env, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] });
  if (r.status !== 0) die(`riskrails: the review could not be built: the dry run exited ${r.status}\n${r.stderr}expected a dry run that prints the plan; fix the cause above, or install with the flags of --help`, 1);
  return r.stdout;
}
function runWizard() {
  const seen = {};
  const live = (rt) => { seen[rt] = seen[rt] || detectPlan(rt); return seen[rt]; };
  const picks = { claude: DO_CLAUDE, codex: DO_CODEX, context: CONTEXT_GIVEN ? CONTEXT : '' };
  try {
    const recorded = readJSON(path.join(CLAUDE_DIR, 'riskrails', 'profile.json')).fable;
    if (typeof recorded === 'boolean') picks.fable = recorded ? 'yes' : 'no';
  } catch (e) { /* none yet */ }
  if (FABLE_GIVEN && FABLE !== 'auto') picks.fable = FABLE;
  if (FABLE_GIVEN && FABLE === 'auto') picks.fable = 'yes';
  try {
    const rec = readJSON(path.join(CLAUDE_DIR, 'riskrails', 'statusline.json'));
    if (isObj(rec) && ['riskrails', 'own'].includes(rec.mode)) picks.statusline = rec.mode;
  } catch (e) { /* none yet */ }
  if (STATUSLINE_GIVEN) picks.statusline = STATUSLINE;
  const detected = () => ({ claude: picks.claude, codex: picks.codex,
    plan: PLAN_ALIASES[picks.plan] || picks.plan || (PLAN_GIVEN ? PLAN_ALIASES[PLAN] || PLAN : picks.claude ? prevPlan(CLAUDE_DIR) || live('claude').plan || (live('claude').from === 'team' ? 'team-pro' : 'pro') : ''),
    codexPlan: picks.codexPlan || (CODEX_PLAN_GIVEN ? CODEX_PLAN : (picks.plan || PLAN) === 'balanced-max' ? 'balanced-max'
      : picks.codex ? codexProposal(prevPlan(CODEX_DIR), live('codex')) : '') });
  const choices = () => {
    const d = detected(), has = (id) => wizard.steps(d).some((s) => s.id === id);
    return { target: d.claude && d.codex ? 'both' : d.claude ? 'claude' : 'codex', plan: d.claude ? d.plan : undefined,
      fable: has('fable') ? picks.fable || 'yes' : undefined, statusline: d.claude ? picks.statusline || 'riskrails' : undefined,
      codexPlan: d.codex ? d.codexPlan : undefined, context: picks.context || 'default', version: version() };
  };
  const history = [];
  let id = 'runtimes';
  for (;;) {
    let spec = wizard.steps(detected()).find((s) => s.id === id);
    if (id === 'runtimes' && requested.length === 1 && TARGET !== 'both')
      spec.items = spec.items.filter((item) => item.value === TARGET);
    const kept = picks[STEP_KEY[id] || id];
    const at = typeof kept === 'string' ? spec.items.findIndex((it) => it.value === kept) : -1;
    if (at >= 0) spec = { ...spec, initial: at };
    if (id === 'review') {
      const argv = wizardCommand(choices()), command = argv.map(shellWord).join(' ');
      err(wizard.reviewLines(wizardReview(argv), command).join('\n'));
      const r = wizardPick(spec);
      if (!r.back && r.value === 'install') { WIZARD_COMMAND = command; break; }
      if (!r.back && r.value === 'cancel') die('riskrails: aborted — nothing was written', 130);
      id = history.pop();
      continue;
    }
    if (id === 'codex plan' && !CODEX_PLAN_GIVEN && prevPlan(CODEX_DIR) === 'pro') err(CODEX_PRO_SPLIT);
    const r = wizardPick(spec);
    if (r.back) { id = history.pop(); continue; }
    if (id === 'runtimes') {
      if (r.value.length === 0) continue;   // nothing checked: ask again
      picks.claude = r.value.includes('claude'); picks.codex = r.value.includes('codex');
    } else {
      picks[STEP_KEY[id] || id] = r.value;
    }
    history.push(id);
    const next = wizard.steps(detected());
    id = next[next.findIndex((s) => s.id === id) + 1].id;
  }
  const c = choices();
  DO_CLAUDE = c.target !== 'codex'; DO_CODEX = c.target !== 'claude';
  CONTEXT = c.context; CONTEXT_GIVEN = true;
  if (DO_CLAUDE) {
    PLAN = c.plan; PLAN_GIVEN = true; FABLE_GIVEN = true;
    if (c.fable) FABLE = c.fable;
    STATUSLINE = c.statusline; STATUSLINE_GIVEN = true;
  }
  if (DO_CODEX) { CODEX_PLAN = c.codexPlan; CODEX_PLAN_GIVEN = true; }
}
let RUNTIME_PICKED = false;
if (!UNINSTALL && !DRY && !menuOff()) {
  if (CODEX_PLAN) CODEX_PLAN = codexPlanOf(CODEX_PLAN);
  runWizard(); RUNTIME_PICKED = true;
}

// On a terminal, with nothing naming the runtime, the detected set is the menu's first proposal.
if (!RUNTIME_PICKED && !UNINSTALL && TARGET === 'auto' && !TARGET_GIVEN && !CLAUDE_DIR_GIVEN && !CODEX_DIR_GIVEN) {
  const RUNTIMES = ['claude', 'codex', 'both'];
  const detected = DO_CLAUDE && DO_CODEX ? 'both' : DO_CLAUDE ? 'claude' : 'codex';
  const rt = choose('runtime', pick(RUNTIMES, ['Claude Code', 'Codex', 'Claude Code and Codex']),
    RUNTIMES.indexOf(detected), `detected: ${detected}`);
  if (rt && rt !== detected) { DO_CLAUDE = rt !== 'codex'; DO_CODEX = rt !== 'claude'; RUNTIME_PICKED = true; }
}
if (TARGET === 'auto' && !RUNTIME_PICKED) out('detected runtime:' + (DO_CLAUDE ? ' claude' : '') + (DO_CODEX ? ' codex' : ''));

const TMP = fs.mkdtempSync(path.join(os.tmpdir(), 'riskrails-'));
process.on('exit', () => rmrf(TMP));

// render <src> <dst> — substitute {{PLACEHOLDER}}s from `vars`.
function render(src, dst, vars) {
  const text = read(src).replace(/\{\{([A-Z_]+)\}\}/g, (m, k) => (k in vars ? vars[k] : m));
  if (text.includes('{{')) die(`riskrails: unrendered placeholder in ${src}`, 1);
  fs.writeFileSync(dst, text);
}

// render_stub — the always-loaded managed block (or the routing file), from instructions/stub.md.
function renderStub(scope, runtime, dst, vars, kind = 'block') {
  const e = { ...env };
  for (const [k, v] of Object.entries(vars)) e['RENDER_' + k] = String(v);
  python([path.join(SRC, 'skills/project-update/render_instructions.py'), 'render', '--scope', scope,
    '--runtime', runtime, '--kind', kind, '--source', SRC, '--out', dst], { env: e });
}

// block_size — what the always-loaded block costs, and how much of the file is the user's own.
function blockSize(file, budget) {
  const text = read(file);
  const m = text.match(/<!-- riskrails:start -->[\s\S]*?<!-- riskrails:end -->/);
  const block = m ? Buffer.byteLength(m[0]) : 0;
  out(`${path.basename(file)}: managed block ${spaced(block)} B (budget ${spaced(budget)}), file ${spaced(Buffer.byteLength(text))} B — the rest is yours`);
}

function codexDocAdvisory(file) {
  const size = fs.statSync(file).size;
  if (size > 16384) out(`${path.basename(file)} is ${size} B; Codex reads at most 32 KiB of project docs — consider a project .ai/`);
}

// agentic_profile — the resolved riskrails tables plus who wrote them, for <home>/riskrails/profile.json.
let PLUGIN_VERSION = 'unknown';
try { PLUGIN_VERSION = readJSON(path.join(SRC, '.codex-plugin/plugin.json')).version || 'unknown'; } catch (e) { /* unknown */ }
function agenticProfile(runtime, profile, plan, label, fable) {
  const p = JSON.parse(python([path.join(SRC, 'scripts/resolve-profile.py'), profile, '--src', SRC, '--plan', plan,
    '--label', label, '--fable', fable, '--context', CONTEXT, '--print', 'agentic']));
  p.runtime = runtime; p.plugin_version = PLUGIN_VERSION; p.written_at = utcStamp();
  p.dialog = { tool: runtime === 'claude' ? 'AskUserQuestion' : codexDialogTool() };
  p.set_by = { via: 'installer', at: p.written_at };
  return p;
}

// The first Codex whose request_user_input fires PreToolUse and PostToolUse outside plan
// mode (spike 7.0, docs/dialog-spike.md; G1). An older, unknown or missing codex gets null:
// the dialog stays off for it (R36.19).
const CODEX_DIALOG_SINCE = [0, 165, 0];
function codexDialogTool() {
  const r = spawnSync('codex', ['--version'], { env, encoding: 'utf8', timeout: 5000, stdio: ['ignore', 'pipe', 'ignore'] });
  const m = !r.error && r.status === 0 && /(\d+)\.(\d+)\.(\d+)/.exec(r.stdout || '');
  if (!m) return null;
  const v = m.slice(1, 4).map(Number);
  const i = v.findIndex((n, k) => n !== CODEX_DIALOG_SINCE[k]);
  return i < 0 || v[i] > CODEX_DIALOG_SINCE[i] ? 'request_user_input' : null;
}

// write_profile — plugin state, replaced rather than backed up, and only when something
// other than written_at changed, so a second install leaves it alone.
function writeProfile(home, profile) {
  const dst = path.join(home, 'riskrails/profile.json');
  const strip = (v) => { const c = clone(v); delete c.written_at; if (isObj(c.set_by)) delete c.set_by.at; return sortedJSON(c); };
  try { if (isFile(dst) && strip(readJSON(dst)) === strip(profile)) return; } catch (e) { /* rewrite */ }
  writeManaged(home, dst, pretty(profile) + '\n');
  if (JOURNALS[home]?.runtime) fs.unlinkSync(path.join(home, 'riskrails', '.pending-' + stampOf(home)));
}

function prevPlan(home) {
  try {
    const plan = readJSON(path.join(home, 'riskrails', 'profile.json')).plan;
    return plan === null || plan === undefined || plan === false ? '' : (PLAN_ALIASES[String(plan)] || String(plan));
  } catch (e) { /* none */ }
  return '';
}

// The Codex plan proposed when none was given: an earlier install's plan, else the detected one.
// Generic Pro and the legacy `pro` record do not identify a specific tier.
function codexProposal(prev, live) {
  const known = wizard.steps({ codex: true }).find((s) => s.id === 'codex plan').items.map((it) => it.value);
  if (prev === 'pro') return '';
  if (prev && known.includes(prev)) return prev;
  return live && !live.choices?.length && known.includes(live.plan) ? live.plan : '';
}

// --codex-plan as given, its spellings of BalancedMax resolved; anything that is no plan exits 2.
function codexPlanOf(plan) {
  if (['balanced_max', 'balancedmax'].includes(plan)) return 'balanced-max';
  if (plan === 'pro') die("--codex-plan pro was split into pro-100, pro-200 and pro-500: pass the tier of the account (pro-200 keeps the former pro's tables)", 2);
  const known = wizard.steps({ codex: true }).find((s) => s.id === 'codex plan').items.map((it) => it.value);
  if (!known.includes(plan)) die(`--codex-plan must be ${known.join(', ')} (got '${plan}')`, 2);
  return plan;
}

// ================================================================= Claude Code
const C = {};   // the Claude branch's rendered values

function prettyModel(m, modern = false) {
  if (m === 'opusplan') return 'Opus 5 in plan mode, Sonnet 5 when executing (opusplan)';
  if (!modern) {
    if (m === 'fable[1m]') return 'Fable 5.1 [1m]';
    if (m.startsWith('fable')) return 'Fable 5.1';
    if (m === 'opus[1m]') return 'Opus 5 [1m]';
    if (m.startsWith('opus')) return 'Opus 5';
    if (m.startsWith('sonnet')) return 'Sonnet 5';
    if (m.startsWith('haiku')) return 'Haiku 4.5';
  }
  if (m === 'fable[1m]' || m === 'fable') return m;
  if (m === 'claude-opus-5-5[1m]') return 'Opus 5.5 [1m]';
  if (m === 'opus[1m]') return m;
  if (m.startsWith('claude-opus-5-5')) return 'Opus 5.5';
  return m;
}

// The plan is read by `state.py profile detect` (R36.16), the one copy of the detection;
// live.plan is the profile's plan, live.from why, live.org/live.raw the account's own value.
function detectPlan(runtime) {
  const out = python([path.join(SRC, 'skills/ai-task/state.py'), 'profile', 'detect', '--runtime', runtime, '--json'],
    { env: { ...env, HOME, CLAUDE_CONFIG_DIR: CLAUDE_DIR, CODEX_HOME: CODEX_DIR }, allowFail: true });
  try {
    const detected = JSON.parse(out);
    if (isObj(detected.live)) return { ...detected.live, status: detected.status, render: detected.render,
      command: detected.command, ack: detected.ack };
  } catch (e) { /* none */ }
  return {};
}

function checkTargetVersion(command, minimum, target) {
  const result = spawnSync(command, ['--version'], { env, encoding: 'utf8', timeout: 5000, stdio: ['ignore', 'pipe', 'ignore'] });
  const match = !result.error && result.status === 0 && /(\d+)\.(\d+)\.(\d+)/.exec(result.stdout || '');
  if (!match) { err(`${target}: ${command} version and entitlement unverified`); return; }
  const actual = match.slice(1).map(Number), required = minimum.split('.').map(Number);
  const first = actual.findIndex((n, i) => n !== required[i]);
  if (first >= 0 && actual[first] < required[first]) die(`${target} requires ${command} ${minimum} or newer; installed version is ${actual.join('.')}`, 1);
  err(`${target}: provider entitlement unverified`);
}

// The plan question on a terminal: the plan the previous install recorded, else the detected
// one, is proposed and Enter confirms it; a Team seat, or a plan nothing detected, is typed.
// On a terminal with the menu on, the six plans are a menu instead: the proposal is the same,
// and without one it is team-pro for a Team org, else pro (Enter installs it rather than exiting).
const CLAUDE_PLANS = ['pro', 'team-pro', 'team-max', 'max', 'ultra', 'balanced-max'];
const CLAUDE_PLAN_NOTES = ['Pro', 'Team Standard seat', 'Team Premium seat', 'Max',
  "Ultra: max's settings, larger budgets", 'Max account, only the session runs Opus 5.5 (200k window)'];
function pickClaudePlan(prev, detected, from, org) {
  const proposed = prev || detected;
  const first = proposed || (from === 'team' ? 'team-pro' : 'pro');
  const menuWhy = prev ? 'recorded by the previous install' : detected ? `detected from ${from}`
    : from === 'team' ? `Team org ${org}, seat unknown` : `could not detect the plan, organizationType='${org}'`;
  const picked = choose('plan', pick(CLAUDE_PLANS, CLAUDE_PLAN_NOTES), CLAUDE_PLANS.indexOf(first), menuWhy);
  if (picked !== null) return picked;
  if (proposed) {
    const why = prev ? 'recorded by the previous install' : `detected from ${from}`;
    return ask(`plan: ${proposed} (${why}) — Enter to confirm, or type pro/team-pro/team-max/max/ultra/balanced-max: `) || proposed;
  } else if (from === 'team') {
    return ask(`Team org detected (${org}) but not the seat. Enter plan [team-pro/team-max]: `);
  } else {
    return ask(`Could not detect plan (organizationType='${org}'). Enter plan [pro/team-pro/team-max/max/ultra]: `);
  }
}

function claudeRender() {
  const PREV_PLAN = prevPlan(CLAUDE_DIR);
  if (!FABLE_GIVEN) {
    try {
      const recorded = readJSON(path.join(CLAUDE_DIR, 'riskrails', 'profile.json')).fable;
      if (typeof recorded === 'boolean') FABLE = recorded ? 'yes' : 'no';
    } catch (e) { /* no recorded selection */ }
  }
  if (!PLAN) {
    const live = detectPlan('claude');
    const org = live.org || '', detected = live.plan || '', from = live.from || '';
    if (interactive()) {
      PLAN = pickClaudePlan(PREV_PLAN, detected, from, org);
    } else if (live.status === 'drift' && live.render === 'installer') {
      die(`Claude plan drift: ${live.command}; to keep the installed plan, ${live.ack}`, 1);
    } else if (live.status === 'drift' && live.render === 'profile') {
      PLAN = detected; err(`detected plan: ${PLAN} (${from})`);
    } else if (PREV_PLAN && !(from === 'team' && !detected)) {
      PLAN = PREV_PLAN; err(`plan: ${PLAN} (recorded by the previous install; organizationType='${org}')`);
    } else if (detected) {
      PLAN = detected; err(`detected plan: ${PLAN} (${from})`);
    } else if (from === 'team') {
      PLAN = 'team-pro';
      err(`detected plan: team (${org}) — seat unknown, using team-pro (Pro's models and limits); pass --plan team-max for a Premium seat`);
    } else {
      die('Could not detect plan; pass --plan pro|team-pro|team-max|max|ultra', 1);
    }
  }
  PLAN = { 'team-standard': 'team-pro', team_standard: 'team-pro', team: 'team-pro', 'team-premium': 'team-max',
    team_premium: 'team-max', team_pro: 'team-pro', team_max: 'team-max' }[PLAN] || PLAN;
  const plans = {
    pro: ['pro', 'pro', 'Pro'], 'team-pro': ['pro', 'pro', 'Team Pro'], 'team-max': ['max', 'max', 'Team Max'],
    max: ['max', 'max', 'Max'], ultra: ['max', 'ultra', 'Ultra'], 'balanced-max': ['max', 'balanced-max', 'BalancedMax'],
  };
  PLAN = PLAN_ALIASES[PLAN] || PLAN;
  if (['balanced_max', 'balancedmax'].includes(PLAN)) PLAN = 'balanced-max';
  if (!plans[PLAN]) die(`--plan must be pro, team-pro, team-max, max, ultra or balanced-max (got '${PLAN}')`, 2);
  const [TIER, PROFILE_NAME, PLAN_LABEL] = plans[PLAN];
  // The option menus on a terminal, each skipped by its own flag: fable, context, statusline.
  if (!FABLE_GIVEN && TIER === 'max' && PLAN !== 'balanced-max') {
    const f = choose('fable', pick(['yes', 'no'], ['Fable session and architect share the Fable allowance',
      'no Fable anywhere in this install']), FABLE === 'no' ? 1 : 0, `auto on ${PLAN}`);
    if (f) FABLE = f;
  }
  askContext();
  askStatusline();
  if (FABLE === 'auto') FABLE = TIER === 'max' && PLAN !== 'balanced-max' ? 'yes' : 'no';
  else if (!['yes', 'no'].includes(FABLE)) die('--fable must be auto|yes|no', 2);
  if ((TIER === 'pro' || PLAN === 'balanced-max') && FABLE === 'yes') {
    err(`Fable is not available on the ${PLAN} plan; using --fable no`); FABLE = 'no';
  }

  // The profile's riskrails tables are the plugin's, not Claude Code's: the resolver
  // prints the settings half alone, so they never reach settings.json.
  // --context economy puts the plan's autoCompactWindow into that half; default leaves it out.
  const profile = JSON.parse(python([path.join(SRC, 'scripts/resolve-profile.py'), PROFILE_NAME, '--src', SRC,
    '--context', CONTEXT, '--fable', FABLE, '--print', 'settings']));
  if (!UNINSTALL && FABLE === 'yes' && JSON.stringify(profile).includes('claude-fable-5-2')) checkTargetVersion('claude', '2.1.321', 'Fable 5.2');
  const claudeProfile = agenticProfile('claude', PROFILE_NAME, PLAN, PLAN_LABEL, FABLE);
  const tier = (t, f) => String(claudeProfile.tiers[t][f]);
  let snippet = deepMerge(readJSON(path.join(SRC, 'settings.common.json')), profile);

  const SESSION_MODEL = String(snippet.model);
  const fallbacks = Array.isArray(snippet.fallbackModel) ? snippet.fallbackModel : [snippet.fallbackModel];
  const FALLBACK = fallbacks.join(', then ');
  const EFFORT = String(snippet.effortLevel);
  // The plan's own window (riskrails.economy), written only with --context economy; in
  // default the runtime compacts against the model's window. Auto-compaction fires about
  // 33k under the window; context-guard.py derives its thresholds from the same point and
  // holds a prompt back only when a window is configured. Claude Code caps
  // autoCompactWindow at the model's own window, so print the number that matches the
  // session this install configures.
  const COMPACT = CONTEXT === 'economy' ? Number(snippet.autoCompactWindow) || 0 : 0;
  const MODEL_WINDOW = SESSION_MODEL.includes('[1m]') ? 1000000 : 200000;
  const fires = (window) => (COMPACT ? Math.min(COMPACT, window) : window) - 33000;
  const COMPACT_AT = fires(MODEL_WINDOW);
  const ONE_M_AT = fires(1000000);
  const COMPACT_NOTE = COMPACT ? `\`autoCompactWindow\` ${COMPACT}` : 'the runtime default, `--context economy` sets a window';
  const ONE_M_FABLE = FABLE === 'yes' ? ' and `claude-1m fable` for fable[1m]' : '';
  let ONE_M_RULE = COMPACT
    ? `One \`autoCompactWindow\` of ${COMPACT} serves every model: Claude Code caps it at the model's own window, so this session compacts near ${COMPACT_AT} and a \`[1m]\` one near ${ONE_M_AT}, whether it was started with \`claude-1m\` (\`~/.claude/bin/claude-1m\`) for \`opus[1m]\`${ONE_M_FABLE} or switched to with \`/model\`. \`claude-1m\` pins the model at launch and \`CLAUDE_1M_COMPACT_WINDOW\` lowers the window for that one process; it is no longer what grants the large window. When a task inside an ordinary session needs one large-context read, say so and, once the user agrees, run \`claude-1m -p '<brief>'\` from Bash — its own process, only the answer comes back.`
    : `Compaction is at the runtime default: each model compacts against its own window, so this session near ${COMPACT_AT} and a \`[1m]\` one near ${ONE_M_AT}, whether it was started with \`claude-1m\` (\`~/.claude/bin/claude-1m\`) for \`opus[1m]\`${ONE_M_FABLE} or switched to with \`/model\`. \`claude-1m\` pins the model at launch and \`CLAUDE_1M_COMPACT_WINDOW\` sets an earlier window for that one process. When a task inside an ordinary session needs one large-context read, say so and, once the user agrees, run \`claude-1m -p '<brief>'\` from Bash — its own process, only the answer comes back.`;
  if (MODEL_WINDOW > 200000) {
    ONE_M_RULE = COMPACT
      ? `\`autoCompactWindow\` ${COMPACT} applies uncapped to this 1M session, so it compacts near ${COMPACT_AT}; a 200k model picked with \`/model opus\` is capped at its own window and compacts near 167000. For a small task a 200k session is cheaper per turn — say so and let the user switch. \`claude-1m\` (\`~/.claude/bin/claude-1m\`) still pins the model at launch${ONE_M_FABLE}, and \`CLAUDE_1M_COMPACT_WINDOW\` lowers the window for that one process.`
      : `Compaction is at the runtime default, so this 1M session compacts near ${COMPACT_AT} and context-guard only warns; a 200k model picked with \`/model opus\` compacts near 167000. For a small task a 200k session is cheaper per turn — say so and let the user switch. \`claude-1m\` (\`~/.claude/bin/claude-1m\`) still pins the model at launch${ONE_M_FABLE}, and \`CLAUDE_1M_COMPACT_WINDOW\` sets an earlier window for that one process.`;
  }
  const READ_LINES = String(snippet.env.CLAUDE_READ_MAX_LINES);
  const READ_BYTES = String(snippet.env.CLAUDE_READ_MAX_BYTES);
  const SESSION_HUMAN = prettyModel(SESSION_MODEL, claudeProfile.routing_version === 2);
  const FALLBACK_HUMAN = fallbacks.map((m) => prettyModel(String(m), claudeProfile.routing_version === 2)).join(', then ');
  const WEEKLY = env.CLAUDE_FABLE_GATE_WEEKLY_PCT || '90';

  // Every agent pins its own `model:`; CLAUDE_CODE_SUBAGENT_MODEL is not set. architect,
  // the EXPERT-tier agent, pins opus on pro/team-pro, fable[1m] on max with Fable, and
  // inherits the session otherwise.
  let EXPERT_EFFORT, EXPERT_MODEL_LINE, ARCHITECT_MODEL_LINE, ARCHITECT_EFFORT, EXPERT_ROW, PLAN_SPECIFIC, EFFORT_RULE;
  if (TIER === 'pro') {
    EXPERT_EFFORT = 'high';
    EXPERT_MODEL_LINE = 'model: opus';
    ARCHITECT_MODEL_LINE = 'model: opus';
    ARCHITECT_EFFORT = 'high';
    EXPERT_ROW = '`opus` / `high`, pinned — on opusplan an inherited model is Sonnet outside plan mode';
    PLAN_SPECIFIC = '- Session model is `opusplan`: Opus 5 in plan mode, Sonnet 5 when executing. Use plan mode for T3+ and for a T2 that spans several modules — that is where Opus is paid for. Fable is off this plan; never request it. `xhigh`/`max` are unavailable. STRONG and EXPERT both pin `model: opus` explicitly.';
    EFFORT_RULE = 'Raise to `high` only for architecture, root-cause analysis and adversarial verification, and say that you are raising it.';
  } else {
    EXPERT_EFFORT = tier('EXPERT', 'effort');
    EXPERT_MODEL_LINE = 'model: opus';
    if (FABLE === 'yes') {
      ARCHITECT_MODEL_LINE = 'model: fable[1m]';
      ARCHITECT_EFFORT = 'high';
      EXPERT_ROW = '`fable` / `xhigh` for critical EXPERT work; architect uses `fable[1m]` / `high`';
      PLAN_SPECIFIC = `- Session model is ${SESSION_HUMAN} by default, compaction near ${COMPACT_AT} tokens (${COMPACT_NOTE}). ${ONE_M_RULE} The session and architect share the Fable allowance; readers and reviewers use their assigned tiers.
- \`runtime-gate\` reroutes eligible Fable children to Opus during an availability failure. Overall weekly usage does not establish Fable capacity. A parent rate limit may require switching models or resuming after reset; the gate cannot switch the session. \`~/.claude/hooks/runtime-gate.py status\` shows the gate; \`clear\` re-enables Fable early.`;
    } else {
      ARCHITECT_MODEL_LINE = 'model: opus';
      ARCHITECT_EFFORT = 'high';
      EXPERT_ROW = '`opus` / `high`';
      PLAN_SPECIFIC = `- Session model is ${SESSION_HUMAN} by default, compaction near ${COMPACT_AT} tokens (${COMPACT_NOTE}). ${ONE_M_RULE} Fable is disabled in this install (\`--fable no\`). Do not request \`model: fable\` anywhere. \`xhigh\` and \`max\` stay off.`;
    }
    if (PLAN === 'balanced-max') {
      ARCHITECT_MODEL_LINE = '# model: intentionally omitted — inherits the session model (Opus 5.5; no Fable on BalancedMax)';
      PLAN_SPECIFIC = `- BalancedMax: only the session runs the strong model. Session model is Opus 5.5 with the 200k window and compaction near ${COMPACT_AT} tokens (${COMPACT_NOTE}); it plans and implements. Agents keep their cheap tiers — readers (\`Explore\`, \`log-reader\`) on \`${tier('FAST', 'model')}\` / \`${tier('FAST', 'effort')}\`, judgement (\`ai-discovery\`) on \`${tier('BALANCED', 'model')}\`, \`ai-reviewer\` on \`${tier('STRONG', 'model')}\`, and \`architect\` inherits the session. \`opus[1m]\` is a per-task choice, never the default. ${ONE_M_RULE} Fable is off on this plan; never request \`model: fable\`. \`xhigh\` and \`max\` stay off.`;
    }
    EFFORT_RULE = 'Raise to `high` for architecture, root-cause analysis and adversarial verification, and say that you are raising it; readers stay at `low`.';
  }

  if (claudeProfile.routing_version === 2) {
    const expert = claudeProfile.tiers.EXPERT;
    ARCHITECT_MODEL_LINE = `model: ${expert.architect_model_with_fable && FABLE === 'yes' ? expert.architect_model_with_fable : expert.model}`;
    ARCHITECT_EFFORT = tier('STRONG', 'effort');
  }

  // runtime-gate runs on every plan; its Fable branch (StopFailure) only where Fable does.
  const GATE = TIER === 'max' && FABLE === 'yes' ? 'on' : 'off';
  const gate = readJSON(path.join(SRC, 'settings.gate.json'));
  if (GATE === 'off' && isObj(gate.hooks)) delete gate.hooks.StopFailure;
  snippet.hooks = snippet.hooks || {};
  for (const [k, v] of Object.entries(gate.hooks || {})) snippet.hooks[k] = (snippet.hooks[k] || []).concat(v);

  const vars = {
    PLAN: PLAN_LABEL, PLAN_LABEL, SESSION_MODEL: SESSION_HUMAN, FALLBACK_MODEL: FALLBACK_HUMAN,
    DEFAULT_EFFORT: EFFORT, COMPACT_WINDOW: spaced(COMPACT_AT),
    CONTEXT_WARN: `${Math.trunc(COMPACT_AT * 80 / 100000)}k`,
    CONTEXT_BLOCK: COMPACT
      ? `and from ${Math.trunc(COMPACT_AT * 120 / 100000)}k the prompt is held back once — sending it again goes through`
      : 'and the prompt is never held back (only `--context economy` sets a block threshold)',
    READ_LINES, PLAN_SPECIFIC_ROUTING: PLAN_SPECIFIC, EFFORT_RULE, EXPERT_EFFORT, EXPERT_MODEL_LINE, EXPERT_ROW,
    ARCHITECT_MODEL_LINE, ARCHITECT_EFFORT,
    FAST_MODEL: tier('FAST', 'model'), FAST_EFFORT: tier('FAST', 'effort'),
    BALANCED_MODEL: tier('BALANCED', 'model'), BALANCED_EFFORT: tier('BALANCED', 'effort'),
    STRONG_MODEL: tier('STRONG', 'model'), STRONG_EFFORT: tier('STRONG', 'effort'),
    AI_SHARED: path.join(CLAUDE_DIR, 'riskrails/ai'), AI_RESOLVER: path.join(CLAUDE_DIR, 'riskrails/ai-path'),
  };
  // Every agent source is a template: tiers from the resolved profile, EXPERT lines from above.
  mkdirp(path.join(TMP, 'agents'));
  for (const f of glob(path.join(SRC, 'agents'), '.md.tmpl')) render(f, path.join(TMP, 'agents', path.basename(f, '.tmpl')), vars);
  if (claudeProfile.routing_version === 2 && TIER === 'max') {
    const arch = path.join(TMP, 'agents', 'architect.md');
    const strong = tier('STRONG', 'model');
    const strongest = ARCHITECT_MODEL_LINE.slice('model: '.length);
    const routes = strongest === strong
      ? `The strongest and STRONG routes are collapsed on ${strong} / ${ARCHITECT_EFFORT}.`
      : `For the strongest route launch architect with ${strongest} / ${ARCHITECT_EFFORT}; for STRONG explicitly select ${strong} / ${tier('STRONG', 'effort')}.`;
    fs.appendFileSync(arch, `\n${routes} The session and architect share the plan allowance; choose the route appropriate to the task.\n`);
  }
  renderStub('global', 'claude', path.join(TMP, 'CLAUDE.block.md'), vars);
  renderStub('global', 'claude', path.join(TMP, 'claude-routing.md'), vars, 'routing');

  Object.assign(C, { TIER, PROFILE_NAME, PLAN_LABEL, GATE, snippet, claudeProfile, SESSION_MODEL, SESSION_HUMAN,
    FALLBACK, EFFORT, COMPACT, COMPACT_AT, MODEL_WINDOW, ONE_M_AT, READ_LINES, READ_BYTES, ARCHITECT_EFFORT, WEEKLY });
}

// Only the statusline receives the account's rate_limits, so the gate's weekly check rides
// on it: on a Fable install the statusline command is wrapped as
//   "$HOME/.claude/hooks/runtime-gate.py" statusline --then '<your command>'
// (or set to the bare check when there was none), and unwrapped to exactly the original
// command on any other install. Written as Python's json.dump wrote it (ASCII, indent 2).
function shQuote(s) {                                            // shlex.quote
  if (!s) return "''";
  if (!/[^\w@%+=:,./-]/.test(s)) return s;
  return "'" + s.replace(/'/g, "'\"'\"'") + "'";
}

function shSplit(s) {                                            // shlex.split, POSIX mode
  const words = [];
  let cur = null, i = 0;
  while (i < s.length) {
    const c = s[i];
    if (/\s/.test(c)) { if (cur !== null) { words.push(cur); cur = null; } i++; continue; }
    cur = cur || '';
    if (c === "'") {
      const j = s.indexOf("'", i + 1);
      if (j < 0) throw new Error('No closing quotation');
      cur += s.slice(i + 1, j); i = j + 1;
    } else if (c === '"') {
      i++;
      for (;;) {
        if (i >= s.length) throw new Error('No closing quotation');
        if (s[i] === '"') { i++; break; }
        if (s[i] === '\\' && i + 1 < s.length && (s[i + 1] === '"' || s[i + 1] === '\\')) { cur += s[i + 1]; i += 2; continue; }
        cur += s[i++];
      }
    } else if (c === '\\') {
      if (i + 1 >= s.length) throw new Error('No escaped character');
      cur += s[i + 1]; i += 2;
    } else { cur += c; i++; }
  }
  if (cur !== null) words.push(cur);
  return words;
}

// The wrapper is `<PREFIX> [--context] [--line] [--then '<the user's command>']`; --context
// (--statusline-context yes) adds a line with the model, effort and context use, --line
// (--statusline riskrails, the default) the plugin's prompt line. With riskrails the
// command is exactly `<PREFIX> [--context] --line`: a command of the user's is replaced
// (printed, and kept in <home>/riskrails/statusline.json: the dated settings.json backup is
// replaced by a second run the same day); with own it stays behind --then, and own brings
// a replaced command back. The mode is recorded there too: a run without --statusline
// keeps the recorded one, so the update notice's `--yes` does not undo own.
// Bind only shipped commands, preserving user hooks and the default spelling.
function bindCommand(command, runtime) {
  const selected = path.resolve(runtime === 'claude' ? CLAUDE_DIR : CODEX_DIR);
  const dir = exists(selected) ? fs.realpathSync(selected) : selected;
  if (dir === path.join(HOME, '.' + runtime)) return command;
  const escaped = dir.replace(/["\\$`]/g, (c) => '\\' + c);
  return command.replace('$HOME/.' + runtime + '/hooks/', () => escaped + '/hooks/');
}

function instanceHooks(doc, runtime, existing) {
  for (const [event, groups] of Object.entries(doc.hooks || {})) {
    const replacements = new Map();
    for (const group of groups) for (const hook of group.hooks) {
      const old = hook.command;
      hook.command = bindCommand(old, runtime);
      replacements.set(old, hook.command);
    }
    for (const group of existing?.hooks?.[event] || []) {
      if (!Array.isArray(group?.hooks)) continue;
      for (const h of group.hooks) if (replacements.has(h?.command)) h.command = replacements.get(h.command);
    }
  }
  return doc;
}

const legacyGate = '"$HOME/.claude/hooks/runtime-gate.py" statusline';
function statuslineGate(file, gate, mode) {
  const PREFIX = bindCommand(legacyGate, 'claude');
  const RECORD = path.join(path.dirname(file), 'riskrails', 'statusline.json');
  let record = {};
  try { const r = JSON.parse(read(RECORD)); if (isObj(r)) record = r; } catch (e) { /* none yet */ }
  const MODE = STATUSLINE_GIVEN ? STATUSLINE : (['riskrails', 'own'].includes(record.mode) ? record.mode : 'riskrails');
  const OWN = MODE === 'own';
  const kept = typeof record.replaced === 'string' && record.replaced.trim() ? record.replaced : '';
  let saved = '';                                    // a command of the user's this run replaces
  const persist = () => {
    if (mode === 'dry') return;
    const next = Object.assign({}, record, { mode: MODE },
      saved ? { replaced: saved, replaced_at: BACKUP_DATE } : {});
    if (JSON.stringify(next) === JSON.stringify(record)) return;
    writeManaged(path.dirname(file), RECORD, asciiJSON(next) + '\n');
  };
  const CTX = STATUSLINE_CONTEXT === 'yes' ? `${PREFIX} --context` : PREFIX;
  const WANT = OWN ? CTX : `${CTX} --line`;
  const OLD_PREFIX = '"$HOME/.claude/hooks/fable-gate.py" statusline';
  let settings = {};
  if (exists(file)) {
    try { settings = JSON.parse(read(file)); } catch (e) { return ['statusline: settings.json is not valid JSON; left alone']; }
  }
  const line = settings.statusLine;
  const cmd = isObj(line) ? (line.command === undefined ? '' : line.command) : '';
  if (PREFIX !== legacyGate && typeof cmd === 'string' && cmd.startsWith(legacyGate)) {
    line.command = PREFIX + cmd.slice(legacyGate.length);
    gate = 'moved';
  }
  let ours = typeof cmd === 'string' && cmd.startsWith(PREFIX);
  if (typeof cmd === 'string' && cmd.startsWith(OLD_PREFIX)) {
    line.command = PREFIX + cmd.slice(OLD_PREFIX.length);
    ours = true; gate = 'moved';
  }
  // What follows the prefix and its --context/--line flags: the user's --then, byte for byte.
  const tail = () => line.command.slice(PREFIX.length).trim().replace(/^((--context|--line)(\s+|$))+/, '');
  // The user's own command inside a `--then '<command>'` tail, for the replaced message.
  const wrapped = (rest) => {
    // an unparsable tail is not recorded: an earlier good `replaced` stays, the dated backup holds the line
    try { const parts = shSplit(rest); return parts.length > 1 ? parts[1] : ''; } catch (e) { return ''; }
  };
  const shown = STATUSLINE_CONTEXT === 'yes' ? ' with the model and the context use' : '';
  const plugin = STATUSLINE_CONTEXT === 'yes'
    ? 'the model, effort and context line and the prompt line' : 'the prompt line';
  const backup = '--statusline own brings it back';
  let action = null;
  if (gate === 'moved') {
    const rest = tail();
    if (OWN) {
      line.command = rest ? `${WANT} ${rest}` : WANT;
      action = 'moved the fable-gate statusline wrapper to runtime-gate (your command is unchanged)';
    } else {
      line.command = WANT;
      saved = rest.startsWith('--then') ? wrapped(rest) : '';
      action = `moved the fable-gate statusline wrapper to runtime-gate, with the plugin's statusline (${plugin})` +
        (saved ? `; replaced your statusline command: ${saved} (${backup})` : '');
    }
  } else if (gate === 'on') {
    if (ours) {
      const rest = tail();
      const hadLine = /(^|\s)--line(\s|$)/.test(cmd.slice(PREFIX.length));
      // one-shot: only the run that switches to own restores; once own is recorded, a bare line stays bare
      const restore = OWN && !rest && kept && record.mode !== 'own';
      saved = !OWN && rest.startsWith('--then') ? wrapped(rest) : '';
      const want = restore ? `${WANT} --then ${shQuote(kept)}` : OWN && rest ? `${WANT} ${rest}` : WANT;
      if (want === cmd) {
        persist();
        return [OWN ? 'statusline: already records the quota' : "statusline: already the plugin's statusline"];
      }
      line.command = want;
      if (saved) {
        action = `replaced your statusline command with the plugin's statusline (${plugin}): ${saved} (${backup})`;
      } else if (restore) {
        action = `restored your statusline command behind the quota check${shown}: ${kept}`;
      } else if (!OWN) {
        action = `set the plugin's statusline (${plugin})`;
      } else if (hadLine) {
        action = rest ? `removed the plugin's prompt line; your command runs behind the quota check${shown}`
          : `removed the plugin's prompt line; no command of yours to restore, so the quota check runs${shown} alone`;
      } else {
        action = STATUSLINE_CONTEXT === 'yes'
          ? 'added the model and the context use to the statusline wrapper (your command is unchanged)'
          : 'removed the model and context line from the statusline wrapper (your command is unchanged)';
      }
    } else if (line === undefined || line === null) {
      settings.statusLine = { type: 'command', command: WANT };
      action = OWN ? `added a statusline that records the quota (and the Fable weekly limit)${shown}`
        : `added the plugin's statusline (${plugin}), which also records the quota`;
    } else if (!OWN && isObj(line) && line.type === 'command' && typeof cmd === 'string' && cmd.trim()) {
      line.command = WANT;
      saved = cmd;
      action = `replaced your statusline command with the plugin's statusline (${plugin}): ${cmd} (${backup})`;
    } else if (isObj(line) && line.type === 'command' && typeof cmd === 'string' && cmd.trim()) {
      line.command = `${WANT} --then ${shQuote(cmd)}`;
      action = `wrapped your statusline command with the quota check${shown} (its output is unchanged)`;
    } else {
      return ['statusline: not a command statusline; the weekly-limit check is not wired'];
    }
  } else {
    if (!ours) return [];
    const rest = tail();
    if (rest.startsWith('--then')) {
      const parts = shSplit(rest);
      line.command = parts.length > 1 ? parts[1] : '';
      action = 'restored your original statusline command (runtime-gate off)';
    } else {
      delete settings.statusLine;
      action = 'removed the quota statusline (runtime-gate off)';
    }
  }
  if (mode === 'dry') return ['statusline: would have ' + action];
  persist();                                         // the replaced command first: never lost
  writeManaged(path.dirname(file), file, asciiJSON(settings) + '\n');
  return ['statusline: ' + action];
}

const agentNames = (sep) => ls(path.join(SRC, 'agents')).filter((n) => n !== 'superseded')
  .map((n) => n.replace(/\.md(\.tmpl)?$/, '')).join(sep);

// The hook files claudeApply installs: hooks/*.sh and *.py but the Codex-only guards, lib/, guard/.
const claudeHookFiles = () => [...glob(path.join(SRC, 'hooks'), '.sh'), ...glob(path.join(SRC, 'hooks'), '.py'),
  ...glob(path.join(SRC, 'hooks/lib'), '.sh'), ...glob(path.join(SRC, 'hooks/guard'), '.py')]
  .filter((f) => !path.basename(f).startsWith('codex-'));
const skillsLine = (plugin) => out(`   skills:  ${ls(path.join(SRC, 'skills')).filter((n) => isDir(path.join(SRC, 'skills', n))).join(',')}${plugin ? ' (without SKILL.md: the plugin loads them)' : ''}`);

// Without --context economy, an autoCompactWindow equal to a shipped plan's economy window
// (800000 Max, 300000 Pro — the one an earlier install wrote, whichever plan it was for)
// goes; any other value is the user's own and stays. Returns the value to remove, or 0.
function ownCompactWindow(doc) {
  if (CONTEXT === 'economy' || !isObj(doc)) return 0;
  const shipped = glob(path.join(SRC, 'profiles'), '.json').map((f) => {
    try { return Number(((readJSON(f).riskrails || {}).economy || {}).autoCompactWindow) || 0; } catch (e) { return 0; }
  });
  return shipped.includes(doc.autoCompactWindow) ? doc.autoCompactWindow : 0;
}

function claudeDryRun() {
  out(`== claude: plan=${PLAN} (${C.PLAN_LABEL}, ${C.TIER} profile) fable=${FABLE} fable-gate=${C.GATE} runtime-gate=on (dry run, nothing written)`);
  out(`== claude: target directory ${CLAUDE_DIR}`);
  for (const l of statuslineGate(path.join(CLAUDE_DIR, 'settings.json'), 'on', 'dry')) out('== ' + l);
  out(`== settings snippet (merged into ${CLAUDE_DIR}/settings.json):`);
  out(pretty(instanceHooks(clone(C.snippet), 'claude')));
  let current = {};
  try { current = readJSON(path.join(CLAUDE_DIR, 'settings.json')); } catch (e) { /* nothing installed yet */ }
  if (Object.hasOwn(current, 'autoCompactWindow') && !Object.hasOwn(ownershipPlans.claude.plan.merged, 'autoCompactWindow'))
    out(`== would remove autoCompactWindow ${current.autoCompactWindow} (economy off)`);
  out('== agents/architect.md (rendered head):');
  out(read(path.join(TMP, 'agents/architect.md')).split('\n').slice(0, 10).join('\n'));
  out('== CLAUDE.md managed block:');
  fs.writeSync(1, read(path.join(TMP, 'CLAUDE.block.md')));
  out(`== routing.md (on demand): ${CLAUDE_DIR}/riskrails/routing.md`);
  fs.writeSync(1, read(path.join(TMP, 'claude-routing.md')));
  out(`== profile.json (plan tables): ${CLAUDE_DIR}/riskrails/profile.json`);
  out(pretty(C.claudeProfile));
  out('== would install:');
  out(`   agents:  ${agentNames(',')}`);
  out(`   hooks:   ${claudeHookFiles().map((f) => path.relative(path.join(SRC, 'hooks'), f)).join(',')},ai-path-guard-defaults.json,ai-git-guard-defaults.json`);
  if (C.TIER === 'max') out(`   bin:     claude-1m (opus[1m]${FABLE === 'yes' ? ' / fable[1m]' : ''}, pins the model at launch; compacts near ${C.ONE_M_AT})`);
  const plugin = claudePlugin(CLAUDE_DIR);
  skillsLine(plugin);
  out('   retire:  skills/{status,ai-status,sdlc-intent,sdlc-plan,sdlc-spec}, into backups/<date>/ if present');
  shimLine('settings.json');
  pluginLine(plugin, true);
  sharedLine();
  out('   config:  ai-git-guard.json (only if absent)');
  out('   routing: riskrails/routing.md');
  out('   profile: riskrails/profile.json');
}

// Every backup goes to one dated directory, <root>/backups/<date>/<path>: a backup beside
// the file it saves would be loaded too. The directory is the run's stamp for that home (stampOf).
function backupFile(dst, root, src = dst) {
  const rel = path.relative(root, dst);
  const bak = path.join(root, 'backups', stampOf(root), rel);
  mkdirp(path.dirname(bak));
  if (exists(bak)) return;
  // A file is copied through a symlink: a CLAUDE.md linked from dotfiles is saved as its content.
  if (isDir(src)) copyTree(src, bak); else fs.copyFileSync(fs.realpathSync(src), bak);
  out(`backup: ${rel} -> backups/${stampOf(root)}/${rel}`);
}

function retire(root, rel) {                       // move what nothing installs any more into backups/<date>/
  if (!exists(path.join(root, rel))) return;
  const dest = path.join(root, 'backups', stampOf(root), rel);
  mkdirp(path.dirname(dest));
  rmrf(dest);
  fs.renameSync(path.join(root, rel), dest);
  out(`retired: ${rel} -> backups/${stampOf(root)}/${rel}`);
}

// sweep_bak — every *.bak an older installer left beside a live file moves into
// backups/<date>/, keeping its path. Only the directories and root files this installer writes.
function sweepBak(root, ...names) {
  const candidates = [];
  for (const d of ['agents', 'hooks', 'hooks/lib', 'riskrails', 'bin']) candidates.push(...glob(path.join(root, d), '.bak'));
  for (const n of names) candidates.push(path.join(root, n + '.bak'));
  for (const bak of candidates) {
    if (!isFile(bak) || !exists(bak.slice(0, -4))) continue;
    const rel = path.relative(root, bak);
    const dest = path.join(root, 'backups', stampOf(root), rel);
    mkdirp(path.dirname(dest));
    fs.renameSync(bak, dest);
    out(`moved: ${rel} -> backups/${stampOf(root)}/${rel}`);
  }
}

const RETIRED_SKILLS = ['status', 'ai-status', 'sdlc-intent', 'sdlc-plan', 'sdlc-spec'];

// The seven agents the 2026-09-02 install shipped, and the nine redesign 2.4 removed (with
// the Codex -strong/-balanced twins). Moved, not deleted: one mv out of backups/ restores one.
const STALE_AGENTS = ['code-implementer', 'qa-runner', 'qa-fixer', 'db-migrator', 'doc-lookup', 'log-inspector',
  'sylius-i18n-keys', 'ai-context', 'ai-expert', 'ai-implementer', 'ai-indexer', 'ai-planner', 'ai-release',
  'ai-risk', 'ai-security', 'ai-tester'];
const STALE_CODEX_TWINS = ['ai-reviewer-balanced', 'ai-risk-strong', 'ai-planner-strong', 'ai-expert-strong'];
function retireStaleAgents(root, ext) {
  for (const n of STALE_AGENTS) retire(root, `agents/${n}.${ext}`);
  if (ext === 'toml') for (const n of STALE_CODEX_TWINS) retire(root, `agents/${n}.${ext}`);
}

function installFile(src, dst, root = CLAUDE_DIR) {  // back up on a real change, then copy
  writeManaged(root, dst, fs.readFileSync(src));
  out(`installed: ${path.relative(root, dst)}`);
}

// install_skills — a backup must not land inside skills/ (both runtimes load every directory
// there as a skill), so backups go to backups/<date>/skills/. With the plugin active each
// skill goes in without its SKILL.md: the plugin loads the skill, and the skills still find
// their scripts (state.py, ai-path, ...) through $AI_HOME/skills/ as on the npx route.
function installSkills(root, plugin) {
  const backups = path.join(root, 'backups', stampOf(root), 'skills');
  // /status became /rr-status (2.3) and the ai-status and sdlc-* aliases ended in 4.0: a leftover would load as a second command.
  for (const n of RETIRED_SKILLS) retire(root, `skills/${n}`);
  for (const name of ls(path.join(SRC, 'skills')).filter((n) => isDir(path.join(SRC, 'skills', n)))) {
    const d = path.join(SRC, 'skills', name), dst = path.join(root, 'skills', name);
    // A developer who ran the scripts in place leaves __pycache__ behind; it is not copied.
    const skip = plugin ? ['__pycache__', 'SKILL.md'] : '__pycache__';
    if (isDir(dst) && sameTree(d, dst, skip) && !(plugin && exists(path.join(dst, 'SKILL.md')))) continue;
    // The SKILL.md an earlier npx install left goes into the backup with its folder.
    if (isDir(dst) && (!sameTree(d, dst, skip) || (plugin && exists(path.join(dst, 'SKILL.md'))))) backupFile(dst, root);
    rmrf(dst);
    copyTree(d, dst, skip);
    out(`installed: skills/${name}${plugin ? ' (without SKILL.md)' : ''}`);
  }
  // Backups a previous installer left inside skills/, where they loaded as duplicate skills.
  for (const stale of glob(path.join(root, 'skills'), '.bak')) {
    if (!isDir(stale)) continue;
    mkdirp(backups);
    const base = path.basename(stale).slice(0, -4);
    rmrf(path.join(backups, base + '-old'));
    fs.renameSync(stale, path.join(backups, base + '-old'));
    out(`moved: skills/${path.basename(stale)} -> backups/${stampOf(root)}/skills/ (it was loading as a duplicate skill)`);
  }
  for (const f of ['skills/ai-init/scaffold-ai.sh', 'skills/ai-task/state.py', 'skills/ai-task/sensors.py',
    'skills/project-update/update.py', 'skills/rr-status/status.py']) chmodX(path.join(root, f));
}

// install_shared — the .ai/ files every project shares, at <root>/riskrails/ai, and the
// resolver beside them. The new tree is copied next to the old one and renamed into place,
// so there is no moment without a tree; a tree that differs from ai/ is backed up first.
function installShared(root) {
  const home = path.join(root, 'riskrails');
  mkdirp(home);
  if (!isDir(path.join(home, 'ai')) || !sameTree(path.join(SRC, 'ai'), path.join(home, 'ai'))) {
    rmrf(path.join(home, 'ai.new')); rmrf(path.join(home, 'ai.old'));
    copyTree(path.join(SRC, 'ai'), path.join(home, 'ai.new'));
    if (isDir(path.join(home, 'ai'))) {
      backupFile(path.join(home, 'ai'), root);
      fs.renameSync(path.join(home, 'ai'), path.join(home, 'ai.old'));
    }
    fs.renameSync(path.join(home, 'ai.new'), path.join(home, 'ai'));
    rmrf(path.join(home, 'ai.old'));
  }
  out(`installed: riskrails/ai (${countFiles(path.join(home, 'ai'))} files)`);
  installFile(path.join(SRC, 'scripts/ai-path'), path.join(home, 'ai-path'), root);
  chmodX(path.join(home, 'ai-path'));
  // `state.py profile set` resolves a plan through these, wherever the plugin cache is (R36.17).
  mkdirp(path.join(home, 'profiles')); mkdirp(path.join(home, 'scripts'));
  for (const f of glob(path.join(SRC, 'profiles'), '.json')) installFile(f, path.join(home, 'profiles', path.basename(f)), root);
  installFile(path.join(SRC, 'scripts/resolve-profile.py'), path.join(home, 'scripts/resolve-profile.py'), root);
}

const sharedLine = () => out(`   shared:  riskrails/ai (${countFiles(path.join(SRC, 'ai'))} files), riskrails/ai-path`);

// managed_block — replace the one managed block, or append it. Backs up a non-empty target first.
function managedBlock(target, blockFile, label) {
  const block = read(blockFile).replace(/^\n+|\n+$/g, '');
  let text = exists(target) ? read(target) : '';
  const start = '<!-- riskrails:start -->', end = '<!-- riskrails:end -->';
  let nw, action;
  if (text.includes(start) && text.includes(end)) {
    const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    nw = text.replace(new RegExp(esc(start) + '[\\s\\S]*?' + esc(end), 'g'), () => block);
    action = 'updated';
  } else {
    const sep = text.trim() ? '\n\n' : '';
    nw = text.replace(/\n+$/, '') + sep + block + '\n';
    action = 'appended';
  }
  nw = nw.replace(/\n{4,}/g, '\n\n\n');
  writeManaged(path.dirname(target), target, nw);
  out(`${label}: ${action}`);
}

// The three shell guards 3.5 retired: ai-guard.py runs all of them in one process. Their
// entries are removed from an existing install and the files moved into backups/<date>/.
const SHIM_RE = /\/hooks\/ai-(git|path|scope)-guard\.sh(?=["'\s]|$)/;
const SHIMS = ['ai-git-guard.sh', 'ai-path-guard.sh', 'ai-scope-guard.sh'];
const retireShims = (root) => { for (const n of SHIMS) retire(root, `hooks/${n}`); };
const shimLine = (file) => out(`   retire:  ${SHIMS.map((n) => 'hooks/' + n).join(', ')} and their ${file} entries (ai-guard.py runs all three), into backups/<date>/ if present`);

// Hook entries: the commands a group runs, as jq's `.hooks // [] | map(.command)`.
const commands = (group) => (Array.isArray(group && group.hooks) ? group.hooks : []).map((h) => (isObj(h) && 'command' in h ? h.command : null));
const sameList = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// Drop the hooks whose command matches `re` from every group; a group or an event list left
// empty by that goes, the user's own hooks stay.
function dropHooks(doc, re) {
  if (!isObj(doc.hooks)) return doc;
  for (const [ev, groups] of Object.entries(doc.hooks)) {
    if (!Array.isArray(groups)) continue;
    doc.hooks[ev] = groups.flatMap((g) => {
      if (!isObj(g) || !Array.isArray(g.hooks) || g.hooks.length === 0) return [g];
      g.hooks = g.hooks.filter((h) => !re.test(isObj(h) && typeof h.command === 'string' ? h.command : ''));
      return g.hooks.length ? [g] : [];
    });
    if (doc.hooks[ev].length === 0) delete doc.hooks[ev];
  }
  return doc;
}

// Append each new group under its event unless an existing group there already runs one of
// its commands; with `replace`, an existing group that runs exactly a new group's commands is
// replaced by it (so a widened matcher or a raised timeout reaches an old install).
function mergeHooks(doc, newHooks, replace) {
  const before = clone(doc.hooks || {});
  doc.hooks = isObj(doc.hooks) ? doc.hooks : {};
  for (const [ev, entries] of Object.entries(newHooks || {})) {
    const known = (before[ev] || []).flatMap(commands);
    let groups = doc.hooks[ev] || [];
    if (replace) groups = groups.map((old) => entries.find((e) => sameList(commands(e), commands(old))) || old);
    const added = entries.filter((e) => !commands(e).some((c) => known.some((k) => k === c)));
    doc.hooks[ev] = groups.concat(clone(added));
  }
  return doc;
}

// The plugin route (R17): an active riskrails plugin carries the skills (their SKILL.md) and
// the hooks its hooks file names. npx then registers none of those hooks and installs no
// SKILL.md, so no skill loads twice and no hook runs twice; the skills' scripts, agents, the
// profile, the managed block, the shared tree and the settings stay npx's (the plugin format
// cannot carry them). Active is what the runtime itself records, never a cache folder alone:
// a cache outlives a disabled, project-scope or uninstalled plugin.
//
// Claude: plugins/installed_plugins.json has riskrails@<m> installed at scope user, and
// settings.json has enabledPlugins["riskrails@<m>"] true; the folder is its installPath.
function claudePlugin(home) {
  let reg, settings;
  try { reg = readJSON(path.join(home, 'plugins', 'installed_plugins.json')); } catch (e) { return null; }
  try { settings = readJSON(path.join(home, 'settings.json')); } catch (e) { settings = null; }
  const enabled = isObj(settings) && isObj(settings.enabledPlugins) ? settings.enabledPlugins : {};
  const plugins = isObj(reg) && isObj(reg.plugins) ? reg.plugins : {};
  for (const key of lsSort(Object.keys(plugins))) {
    const m = key.match(/^riskrails@(.+)$/);
    if (!m || enabled[key] !== true || !Array.isArray(plugins[key])) continue;
    const e = plugins[key].find((x) => isObj(x) && x.scope === 'user' && typeof x.installPath === 'string' && isDir(x.installPath));
    if (e) return { dir: e.installPath, marketplace: m[1], version: typeof e.version === 'string' ? e.version : path.basename(e.installPath) };
  }
  return null;
}

// 3.10.0 after 3.9.0: numeric parts compare as numbers, the rest as text.
function compareVersions(a, b) {
  const pa = a.split(/[.+-]/), pb = b.split(/[.+-]/);
  for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
    const x = pa[i] === undefined ? '' : pa[i], y = pb[i] === undefined ? '' : pb[i];
    const c = /^\d+$/.test(x) && /^\d+$/.test(y) ? Number(x) - Number(y) : x < y ? -1 : x > y ? 1 : 0;
    if (c) return c;
  }
  return 0;
}

// Codex: config.toml has a [plugins."riskrails@<m>"] table with enabled = true; the folder is
// the numerically latest version under plugins/cache/<m>/riskrails/.
function codexPlugin(home) {
  let toml;
  try { toml = read(path.join(home, 'config.toml')); } catch (e) { return null; }
  const table = /^[ \t]*\[plugins\."riskrails@([^"]+)"\][ \t]*(?:#.*)?$([\s\S]*?)(?=^[ \t]*\[|(?![\s\S]))/gm;
  for (const t of toml.matchAll(table)) {
    if (!/^[ \t]*enabled[ \t]*=[ \t]*true[ \t]*(?:#.*)?$/m.test(t[2])) continue;
    const p = path.join(home, 'plugins', 'cache', t[1], 'riskrails');
    const vers = isDir(p) ? ls(p).filter((v) => isDir(path.join(p, v))).sort(compareVersions) : [];
    if (vers.length) return { dir: path.join(p, vers[vers.length - 1]), marketplace: t[1], version: vers[vers.length - 1] };
  }
  return null;
}

// event -> the hook scripts the plugin registers on it.
function pluginHookKeys(plugin, file) {
  const keys = {};
  if (!plugin) return keys;
  let doc;
  try { doc = readJSON(path.join(plugin.dir, 'hooks', file)); } catch (e) { return keys; }
  for (const [ev, groups] of Object.entries(isObj(doc.hooks) ? doc.hooks : {})) {
    for (const g of Array.isArray(groups) ? groups : []) {
      for (const c of commands(g)) {
        const m = typeof c === 'string' && c.match(/\/hooks\/([\w.-]+)/);
        if (m) (keys[ev] = keys[ev] || new Set()).add(m[1]);
      }
    }
  }
  return keys;
}
const homeScript = (command) => {
  if (typeof command !== 'string') return null;
  for (const rt of ['claude', 'codex']) {
    const prefix = '$HOME/.' + rt + '/hooks/';
    for (const candidate of [prefix, bindCommand(prefix, rt)]) {
      const start = command.indexOf('"' + candidate);
      if (start < 0) continue;
      const script = command.slice(start + 1 + candidate.length).match(/^([\w.-]+)"/);
      if (script) return script[1];
    }
  }
  return null;
};
const pluginRuns = (keys, ev, c) => !!keys[ev] && keys[ev].has(homeScript(c));

// The groups of `newHooks` the plugin does not already run.
function withoutPluginHooks(newHooks, keys) {
  const r = {};
  for (const [ev, groups] of Object.entries(newHooks || {})) {
    const left = groups.filter((g) => !commands(g).every((c) => pluginRuns(keys, ev, c)));
    if (left.length) r[ev] = left;
  }
  return r;
}

// An earlier npx install's own entries for what the plugin now runs.
function dropPluginDuplicates(doc, keys) {
  if (!isObj(doc.hooks)) return 0;
  let n = 0;
  for (const ev of Object.keys(keys)) {
    if (!Array.isArray(doc.hooks[ev])) continue;
    doc.hooks[ev] = doc.hooks[ev].flatMap((g) => {
      if (!isObj(g) || !Array.isArray(g.hooks)) return [g];
      const before = g.hooks.length;
      g.hooks = g.hooks.filter((h) => !(isObj(h) && pluginRuns(keys, ev, h.command)));
      n += before - g.hooks.length;
      return g.hooks.length || before === 0 ? [g] : [];
    });
    if (doc.hooks[ev].length === 0) delete doc.hooks[ev];
  }
  return n;
}

function pluginLine(plugin, dry) {
  if (!plugin) return;
  const line = `riskrails ${plugin.version} (${plugin.marketplace}) loads the skills and runs the hooks; npx installs the skills without SKILL.md and registers none of the plugin's hooks`;
  out(dry ? '   plugin:  ' + line : 'plugin: ' + line);
}

function anyCommand(doc, events, re) {
  if (!isObj(doc.hooks)) return 0;
  let n = 0;
  for (const ev of events || Object.keys(doc.hooks)) {
    for (const g of Array.isArray(doc.hooks[ev]) ? doc.hooks[ev] : []) {
      if (isObj(g) && (Array.isArray(g.hooks) ? g.hooks : []).some((h) => re.test(isObj(h) && typeof h.command === 'string' ? h.command : ''))) n++;
    }
  }
  return n;
}

// The settings.json / hooks.json npx merges into: an object whose hooks, if any, map each
// event to a list of groups. Anything else exits 5 before either runtime is touched, as
// install.sh's jq did: a scripted install must not report success with no guard registered.
function homeJSONProblem(file) {
  if (!exists(file)) return '';
  let doc;
  try { doc = JSON.parse(read(file)); } catch (e) { return 'is not valid JSON'; }
  if (!isObj(doc)) return 'is not a JSON object';
  if (!('hooks' in doc)) return '';
  if (!isObj(doc.hooks)) return "has a 'hooks' that is not an object";
  for (const [ev, groups] of Object.entries(doc.hooks)) {
    if (!Array.isArray(groups)) return `has hooks.${ev} that is not a list`;
    if (groups.some((g) => !isObj(g) || ('hooks' in g && !Array.isArray(g.hooks)))) return `has an entry in hooks.${ev} that is not a hook group`;
  }
  return '';
}
function checkHomeJSON(files) {
  const bad = files.map((f) => [f, homeJSONProblem(f)]).filter(([, p]) => p);
  if (!bad.length) return;
  for (const [f, p] of bad) err(`riskrails: ${f} ${p}; fix it and run again`);
  die('riskrails: nothing was changed', 5);
}
const loadJSONFile = (file) => JSON.parse(read(file));
const writeJSONFile = (file, doc) => { fs.writeFileSync(file + '.tmp', pretty(doc) + '\n'); fs.renameSync(file + '.tmp', file); };

const ownershipPlans = {};
function prepareModelUpdate(runtime, home, profile, proposed, agentDir, blockFile) {
  const catalog = readJSON(path.join(SRC, 'bin/model-defaults.json'));
  const inputs = new Map();
  const readInput = (file) => {
    const value = isFile(file) ? read(file) : null;
    inputs.set(file, value === null ? null : modelUpdate.digest(value));
    return value;
  };
  const previousText = readInput(path.join(home, 'riskrails/profile.json'));
  let previous = null;
  try { previous = JSON.parse(previousText); } catch (e) { /* no proven installation */ }
  const baseline = modelUpdate.previousBaseline(catalog, previous, runtime);
  const settingsPath = path.join(home, runtime === 'claude' ? 'settings.json' : 'config.toml');
  const snapshot = readInput(settingsPath);
  let current;
  if (runtime === 'claude') current = snapshot === null ? {} : JSON.parse(snapshot);
  else {
    const frozen = path.join(TMP, 'preflight.toml');
    fs.writeFileSync(frozen, snapshot ?? '', { mode: 0o600 });
    const inspected = JSON.parse(python([path.join(SRC, 'scripts/merge-codex-config.py'), frozen,
      '--profile', X.profileFile, '--inspect']));
    current = inspected.current;
    proposed = inspected.proposed;
  }
  const plan = modelUpdate.planModelUpdate({ baseline: baseline?.settings || {}, current, proposed });
  const changedPaths = new Set(plan.changes.length ? [path.basename(settingsPath)] : []);
  const managed = { settings: proposed, agents: {} };
  for (const name of ls(agentDir)) {
    const target = path.join(home, 'agents', name), desired = read(path.join(agentDir, name));
    const existing = readInput(target), wanted = modelUpdate.digest(desired, HOME);
    managed.agents[name] = { sha256: wanted };
    if (existing === null || modelUpdate.digest(existing, HOME) !== wanted) changedPaths.add(`agents/${name}`);
    const old = baseline?.agents?.[name]?.sha256 || baseline?.agents_sha256?.[name];
    if (existing !== null && modelUpdate.digest(existing, HOME) !== wanted && modelUpdate.digest(existing, HOME) !== old)
      plan.conflicts.push(`agents/${name}`);
    if (existing === null && old) plan.conflicts.push(`agents/${name}`);
  }
  const blockTarget = path.join(home, runtime === 'claude' ? 'CLAUDE.md' : 'AGENTS.md');
  const text = readInput(blockTarget), desiredBlock = read(blockFile).trim();
  managed.block_sha256 = modelUpdate.digest(desiredBlock, HOME);
  if (text === null || !text.includes(desiredBlock)) changedPaths.add(path.basename(blockTarget));
  if (text !== null && text.includes('<!-- riskrails:start -->')) {
    const match = text.match(/<!-- riskrails:start -->[\s\S]*?<!-- riskrails:end -->/g);
    if (!match || match.length !== 1 || ![managed.block_sha256, baseline?.block_sha256].includes(modelUpdate.digest(match[0], HOME)))
      plan.conflicts.push(path.basename(blockTarget) + ':managed-block');
  } else if ((text !== null && text.includes('<!-- riskrails:end -->')) || baseline?.block_sha256) plan.conflicts.push(path.basename(blockTarget) + ':managed-block');
  profile.managed = managed;
  ownershipPlans[runtime] = { plan, inputs, managed };
  const flagGiven = runtime === 'claude' ? PLAN_GIVEN : CODEX_PLAN_GIVEN;
  const source = WIZARD_COMMAND ? 'menu' : flagGiven ? 'explicit selection' : previous?.plan === profile.plan ? 'recorded selection' : 'detected';
  out(`== ${runtime} plan source: ${source}; changed paths: ${[...changedPaths].join(', ') || 'none'}; conflicts: ${plan.conflicts.join(', ') || 'none'}`);
  const leaves = (value, prefix = '', result = {}) => {
    for (const [key, val] of Object.entries(value || {})) {
      const name = prefix ? `${prefix}.${key}` : key;
      if (isObj(val)) leaves(val, name, result); else result[name] = val;
    }
    return result;
  };
  const oldKeys = leaves(baseline?.settings), newKeys = leaves(proposed), liveKeys = leaves(current);
  // The merged allowlist includes local models that the managed profile must not claim.
  if (runtime === 'claude' && !plan.conflicts.length && Object.hasOwn(newKeys, 'availableModels'))
    newKeys.availableModels = plan.merged.availableModels;
  for (const key of new Set([...Object.keys(oldKeys), ...Object.keys(newKeys)]))
    out(`   ${key}: ${JSON.stringify(liveKeys[key] ?? null)} -> ${JSON.stringify(newKeys[key] ?? null)}`);
  if (profile.tiers) for (const [role, tier] of Object.entries(profile.tiers))
    out(`   ${role}: ${tier.model || 'session'} / ${tier.effort || 'default'}`);
  const architectName = runtime === 'claude' ? 'architect.md' : 'architect.toml';
  const architect = read(path.join(agentDir, architectName));
  const modelLine = architect.match(/^model\s*[:=]\s*(.+)$/m);
  const effortLine = architect.match(/^(?:effort|model_reasoning_effort)\s*[:=]\s*(.+)$/m);
  const strong = profile.tiers?.STRONG || {};
  out(`   architect: ${modelLine ? modelLine[1].trim() : 'inherits session'} / ${effortLine ? effortLine[1].trim() : 'default'}`);
  out(`   STRONG architect: ${strong.model || 'session'} / ${strong.effort || 'default'}`);
  return plan;
}

function recheckModelUpdate(runtime) {
  for (const [file, expected] of ownershipPlans[runtime].inputs) {
    const actual = isFile(file) ? modelUpdate.digest(read(file)) : null;
    if (actual !== expected) { ACTIVE_PATH = path.relative(runtime === 'claude' ? CLAUDE_DIR : CODEX_DIR, file); throw new Error(`${file} changed after preflight; run the installer again`); }
  }
}

function verifyModelUpdate(runtime, home, profile) {
  const expected = ownershipPlans[runtime].plan.merged;
  const file = path.join(home, runtime === 'claude' ? 'settings.json' : 'config.toml');
  const current = runtime === 'claude' ? readJSON(file) : JSON.parse(python([
    path.join(SRC, 'scripts/merge-codex-config.py'), file, '--profile', X.profileFile, '--inspect',
  ])).current;
  const keys = runtime === 'claude' ? ['model', 'availableModels', 'fallbackModel', 'effortLevel', 'modelSettings', 'autoCompactWindow'] : ['model', 'model_reasoning_effort', 'agents'];
  for (const key of keys) {
    if (runtime === 'codex' && key === 'agents') {
      for (const sub of Object.keys(profile.managed.settings.agents || {}))
        if (sortedJSON(current.agents?.[sub]) !== sortedJSON(expected.agents?.[sub])) throw new Error(`readback differs: config.toml agents.${sub}`);
    } else if (sortedJSON(current[key]) !== sortedJSON(expected[key])) throw new Error(`readback differs: ${file} ${key}`);
  }
  for (const [name, info] of Object.entries(profile.managed.agents)) {
    const agent = path.join(home, 'agents', name);
    if (!isFile(agent) || modelUpdate.digest(read(agent), HOME) !== info.sha256) throw new Error(`readback differs: ${agent}`);
  }
  const blockPath = path.join(home, runtime === 'claude' ? 'CLAUDE.md' : 'AGENTS.md');
  const block = isFile(blockPath) && read(blockPath).match(/<!-- riskrails:start -->[\s\S]*?<!-- riskrails:end -->/g);
  if (!block || block.length !== 1 || modelUpdate.digest(block[0], HOME) !== profile.managed.block_sha256) throw new Error(`readback differs: ${blockPath}`);
}

function claudeApply() {
  recheckModelUpdate('claude');
  for (const d of ['agents', 'hooks/lib', 'hooks/guard', 'skills']) mkdirp(path.join(CLAUDE_DIR, d));
  sweepBak(CLAUDE_DIR, 'settings.json', 'CLAUDE.md');

  // ---------------------------------------------------------------- 1. agents
  for (const f of glob(path.join(TMP, 'agents'), '.md')) installFile(f, path.join(CLAUDE_DIR, 'agents', path.basename(f)));
  retireStaleAgents(CLAUDE_DIR, 'md');
  // `reviewer` is superseded by `ai-reviewer`. Retired only when byte-identical to the copy
  // claude-routing shipped — an edited one is the user's, and stays.
  const stale = path.join(CLAUDE_DIR, 'agents/reviewer.md');
  if (exists(stale)) {
    if (sameFile(path.join(SRC, 'agents/superseded/reviewer.md'), stale)) {
      fs.renameSync(stale, stale + '.superseded');
      out('retired: agents/reviewer.md -> reviewer.md.superseded (ai-reviewer replaces it)');
    } else {
      out('kept: agents/reviewer.md — you have edited it. ai-reviewer supersedes it; delete it when you are ready.');
    }
  }

  // ---------------------------------------------------------------- 2. hooks
  // hooks/guard/ is the package hooks/ai-guard.py imports.
  for (const f of claudeHookFiles()) {
    const sub = path.basename(path.dirname(f));
    const dst = sub === 'lib' || sub === 'guard' ? path.join(CLAUDE_DIR, 'hooks', sub, path.basename(f)) : path.join(CLAUDE_DIR, 'hooks', path.basename(f));
    installFile(f, dst);
    chmodX(dst);
  }
  installFile(path.join(SRC, 'hooks/ai-path-guard-defaults.json'), path.join(CLAUDE_DIR, 'hooks/ai-path-guard-defaults.json'));
  installFile(path.join(SRC, 'hooks/ai-git-guard-defaults.json'), path.join(CLAUDE_DIR, 'hooks/ai-git-guard-defaults.json'));
  // The git guard's live config is user-owned: seed it once, never overwrite it.
  seedGitGuard(CLAUDE_DIR);

  // ---------------------------------------------------------------- 2b. opus[1m] launcher
  // Max only. Linked into ~/.local/bin on a real install; a scratch home never writes outside itself.
  if (C.TIER === 'max') {
    mkdirp(path.join(CLAUDE_DIR, 'bin'));
    installFile(path.join(SRC, 'bin/claude-1m'), path.join(CLAUDE_DIR, 'bin/claude-1m'));
    chmodX(path.join(CLAUDE_DIR, 'bin/claude-1m'));
    const link = path.join(HOME, '.local/bin/claude-1m');
    if (CLAUDE_DIR === path.join(HOME, '.claude') && isDir(path.join(HOME, '.local/bin'))) {
      if (!exists(link) || isLink(link)) {
        rmrf(link);
        fs.symlinkSync(path.join(CLAUDE_DIR, 'bin/claude-1m'), link);
        out(`linked: ~/.local/bin/claude-1m -> ${CLAUDE_DIR}/bin/claude-1m`);
      } else {
        out(`kept: ~/.local/bin/claude-1m is not a link to this install; run ${CLAUDE_DIR}/bin/claude-1m directly`);
      }
    }
  }

  // ---------------------------------------------------------------- 3. skills
  const plugin = claudePlugin(CLAUDE_DIR);
  installShared(CLAUDE_DIR);
  pluginLine(plugin, false);
  installSkills(CLAUDE_DIR, plugin);

  // ---------------------------------------------------------------- 4. settings.json
  const SETTINGS = path.join(CLAUDE_DIR, 'settings.json');
  let doc = isFile(SETTINGS) ? loadJSONFile(SETTINGS) : {};
  {
    // Every gate entry already there (fable-gate from before WP5, runtime-gate from an earlier
    // run) is removed first and the snippet's own merged below: two would count every agent twice.
    const beforeGate = anyCommand(doc, null, /fable-gate/);
    const hadStopFailure = anyCommand(doc, ['StopFailure'], /fable-gate|runtime-gate/);
    const hadShims = anyCommand(doc, null, SHIM_RE);
    dropHooks(doc, /\/hooks\/(fable-gate|runtime-gate)\.py/);
    dropHooks(doc, SHIM_RE);
    if (beforeGate) out('replaced: fable-gate hooks with runtime-gate');
    if (hadShims) out('replaced: the ai-git/path/scope-guard.sh hooks with ai-guard.py');
    if (C.GATE === 'off' && hadStopFailure) out('removed: runtime-gate StopFailure (no Fable on this install)');
    // `*` replaces arrays wholesale (wanted for availableModels/fallbackModel), so everything
    // but .hooks merges first. CLAUDE_CODE_SUBAGENT_MODEL=sonnet from older installs goes.
    const snippet = instanceHooks(clone(C.snippet), 'claude', doc);
    const keys = pluginHookKeys(plugin, 'hooks.json');
    const newHooks = withoutPluginHooks(snippet.hooks || {}, keys);
    delete snippet.hooks;
    if (dropPluginDuplicates(doc, keys)) out('removed: the hook entries the riskrails plugin now runs');
    if (isObj(doc.env) && doc.env.CLAUDE_CODE_SUBAGENT_MODEL === 'sonnet') delete doc.env.CLAUDE_CODE_SUBAGENT_MODEL;
    doc = mergeHooks(deepMerge(doc, snippet), newHooks, true);
    for (const key of ['model', 'availableModels', 'fallbackModel', 'effortLevel', 'modelSettings', 'autoCompactWindow']) {
      if (key === 'autoCompactWindow' && Object.hasOwn(doc, key) && !Object.hasOwn(ownershipPlans.claude.plan.merged, key))
        out(`removed: autoCompactWindow ${doc[key]} (economy off)`);
      if (Object.hasOwn(ownershipPlans.claude.plan.merged, key)) doc[key] = ownershipPlans.claude.plan.merged[key];
      else delete doc[key];
    }
    writeManaged(CLAUDE_DIR, SETTINGS, pretty(doc) + '\n');
  }
  out('merged: settings.json');
  for (const l of statuslineGate(SETTINGS, 'on', 'apply')) out(l);
  // The fable-gate.py shim's last users were the entries and the statusline rewritten above.
  retire(CLAUDE_DIR, 'hooks/fable-gate.py');
  retireShims(CLAUDE_DIR);

  // ---------------------------------------------------------------- 5. CLAUDE.md block
  const GLOBAL_MD = path.join(CLAUDE_DIR, 'CLAUDE.md');
  managedBlock(GLOBAL_MD, path.join(TMP, 'CLAUDE.block.md'), 'CLAUDE.md');
  mkdirp(path.join(CLAUDE_DIR, 'riskrails'));
  installFile(path.join(TMP, 'claude-routing.md'), path.join(CLAUDE_DIR, 'riskrails/routing.md'));
  verifyModelUpdate('claude', CLAUDE_DIR, C.claudeProfile);
  writeProfile(CLAUDE_DIR, C.claudeProfile);
  blockSize(GLOBAL_MD, 2560);

  // ---------------------------------------------------------------- 6. audits
  const missing = [], unpinned = [];
  for (const f of glob(path.join(CLAUDE_DIR, 'agents'), '.md')) {
    const text = read(f);
    if (!/^effort:/m.test(text)) missing.push(path.basename(f));
    if (path.basename(f) === 'architect.md') continue;       // may inherit the session on purpose
    if (!/^model:/m.test(text)) unpinned.push(path.basename(f));
  }
  if (missing.length) {
    out('');
    out("WARNING: these agents declare no 'effort:' and inherit the session effort:");
    for (const m of missing) out(`  - ${m}`);
    out("Add 'effort: low' for readers and runners, 'effort: medium' for mechanical work.");
  }
  if (unpinned.length) {
    out('');
    out("WARNING: these agents declare no 'model:' and inherit the session model:");
    for (const m of unpinned) out(`  - ${m}`);
    out("Pin 'model: haiku|sonnet|opus|fable' to the tier the role needs.");
  }
  let override = '';
  try { const v = readJSON(SETTINGS).env.CLAUDE_CODE_SUBAGENT_MODEL; override = v === null || v === undefined || v === false ? '' : String(v); } catch (e) { /* none */ }
  if (override) {
    out('');
    out(`WARNING: CLAUDE_CODE_SUBAGENT_MODEL=${override} is set. Since Claude Code 2.1.251 it only`);
    out("applies to an agent whose call and definition name no model. Before 2.1.251 (the JetBrains ACP");
    out("adapter bundles 2.1.219) it outranks every agent's 'model:' and the call's own model, so the");
    out('FAST/BALANCED/STRONG tiers all run on that one model. Unset it.');
  }
  const outside = read(GLOBAL_MD).replace(/<!-- riskrails:start -->[\s\S]*?<!-- riskrails:end -->/g, '');
  if (/claude-routing:start|# Model routing|# Model allocation by task/.test(outside)) {
    out('');
    out(`WARNING: ${GLOBAL_MD} still has routing rules outside the managed block.`);
    out('They are superseded by the block above — remove them by hand.');
  }
}

function seedGitGuard(root) {
  const live = path.join(root, 'hooks/ai-git-guard.json');
  if (!exists(live)) {
    fs.copyFileSync(path.join(SRC, 'hooks/ai-git-guard-defaults.json'), live);
    out('installed: hooks/ai-git-guard.json (edit this one; it is never overwritten)');
  } else {
    out('kept: hooks/ai-git-guard.json (your edits are preserved)');
  }
}

function claudeSummary() {
  const expert = C.TIER === 'pro' ? 'opus, pinned' : FABLE === 'yes' ? 'fable[1m], pinned' : PLAN === 'balanced-max' ? 'the session model' : 'opus, pinned';
  const lines = [
    '',
    'Done (Claude Code).',
    `  target          ${CLAUDE_DIR}`,
    `  plan            ${PLAN}  (${C.PLAN_LABEL}, ${C.PROFILE_NAME} profile, fable=${FABLE})`,
    `  plan tables     ${CLAUDE_DIR}/riskrails/profile.json`,
    `  session model   ${C.SESSION_MODEL} (${C.SESSION_HUMAN}), effort ${C.EFFORT}`,
    `  fallback        ${C.FALLBACK}`,
    `  EXPERT tier     architect on ${expert} at effort ${C.ARCHITECT_EFFORT}`,
    ...(C.COMPACT ? [
      `  compaction      near ${C.COMPACT_AT} tokens on this ${Math.trunc(C.MODEL_WINDOW / 1000)}k session (autoCompactWindow ${C.COMPACT},`,
      "                  capped at the model's window, --context economy); context-guard warns from",
      `                  ${Math.trunc(C.COMPACT_AT * 80 / 100)} and holds a prompt back once from ${Math.trunc(C.COMPACT_AT * 120 / 100)}`,
    ] : [
      `  compaction      the runtime default: near ${C.COMPACT_AT} tokens on this ${Math.trunc(C.MODEL_WINDOW / 1000)}k session;`,
      `                  context-guard warns from ${Math.trunc(C.COMPACT_AT * 80 / 100)} and never holds a prompt back (economy only)`,
    ]),
    C.TIER === 'max'
      ? `  large context   claude-1m${FABLE === 'yes' ? ' [opus|fable]' : ''} starts one session on opus[1m]${FABLE === 'yes' ? ' or fable[1m]' : ''} that compacts near ${C.ONE_M_AT}\n                  (${C.COMPACT ? 'the same autoCompactWindow, uncapped on a 1M model' : 'the runtime default'})`
      : '',
    `  read guard      an unbounded Read is refused above ${C.READ_LINES} lines / ${C.READ_BYTES} bytes`,
    `  agents          ${agentNames(' ')}`,
    '  hooks           cap-large-read, project-scaffold (Setup:init), ai-guard (git checks global;',
    '                  path and scope checks where .ai/ exists),',
    '                  context-guard (UserPromptSubmit, PreCompact, SessionStart:compact)',
    '  runtime gate    on — budgets from riskrails/profile.json, running agents, quota through the statusline',
    `  fable branch    ${C.GATE} ${C.GATE === 'on' ? '(Fable children go to Opus on an attributed availability failure; session uses shared Fable allowance)' : '(no Fable on this install)'}`,
    `  skills          ${ls(path.join(SRC, 'skills')).join(' ')}`,
    '',
    'Restart Claude Code, then:',
    '  /config        model and effort match the profile',
    `  /hooks         lists cap-large-read, ai-guard, project-scaffold and context-guard, plus runtime-gate on PreToolUse, PostToolUse, SubagentStart, SubagentStop${C.GATE === 'on' ? ' and StopFailure' : ''}`,
    '  /skills        lists rr-setup, rr-spec, rr-plan, rr-build, rr-build-all, rr-review, rr-ship, rr-status',
    '  /rr-setup      in a project, to survey it and build .ai/',
    '  /rr-setup --update in a project that already has .ai/ or docs/sdlc/, to pull in these rules',
  ];
  out(lines.join('\n'));
}

// ======================================================================= Codex
// One profile per ChatGPT plan. The plan is read from the ChatGPT login: the JWT in
// ~/.codex/auth.json carries chatgpt_plan_type.
const X = {};   // the Codex branch's rendered values

// The Codex plan question on a terminal: the previous install's plan, else the detected one,
// is proposed and Enter confirms it; without either the plan is typed.
const CODEX_LABELS = { free: 'Free', go: 'Go', plus: 'Plus', 'pro-100': 'Pro 100', 'pro-200': 'Pro 200', 'pro-500': 'Pro 500',
  business: 'Business', 'balanced-max': 'BalancedMax' };
const CODEX_PLANS = Object.keys(CODEX_LABELS);
const CODEX_PLAN_NOTES = ['ChatGPT Free', 'ChatGPT Go', 'ChatGPT Plus', 'ChatGPT Pro, the 100 tier', 'ChatGPT Pro, the 200 tier',
  'ChatGPT Pro, the 500 tier', 'ChatGPT Business, Enterprise or Edu', 'only the session runs the strong model'];
function pickCodexPlan(prev, live, why, detected) {
  const proposed = codexProposal(prev, live);
  const split = prev === 'pro';
  const known = prev && prev !== 'pro' && proposed === prev;
  const menuWhy = split ? CODEX_PRO_SPLIT
    : known ? 'recorded by the previous install' : live.plan ? `detected from ${why}`
    : `could not detect the ChatGPT plan, chatgpt_plan_type='${detected}'`;
  const picked = choose('codex plan', pick(CODEX_PLANS, CODEX_PLAN_NOTES), CODEX_PLANS.indexOf(proposed), menuWhy);
  if (picked !== null) return picked;
  const typed = CODEX_PLANS.join('/');
  if (proposed) {
    return ask(`codex plan: ${proposed} (${menuWhy}) — Enter to confirm, or type ${typed}: `) || proposed;
  } else {
    return ask(`Could not detect the ChatGPT plan (chatgpt_plan_type='${detected}'). Enter plan [${typed}]: `);
  }
}

function codexRender() {
  const prev = prevPlan(CODEX_DIR);
  // BalancedMax is one routing idea on both runtimes: --plan balanced-max selects the Codex
  // balanced-max profile too, unless --codex-plan says otherwise.
  if (!CODEX_PLAN && PLAN === 'balanced-max') CODEX_PLAN = 'balanced-max';
  askContext();
  if (!CODEX_PLAN) {
    const live = detectPlan('codex');
    const detected = live.raw || '', why = live.from || '';
    if (interactive()) {
      CODEX_PLAN = pickCodexPlan(prev, live, why, detected);
    } else {
      if (live.status === 'drift' && live.render === 'installer' && prev !== 'pro') {
        die(`Codex plan drift: ${live.command}; to keep the installed plan, ${live.ack}; or pass --codex-plan`, 1);
      }
      CODEX_PLAN = live.status === 'drift' && live.render === 'profile' ? live.plan : codexProposal(prev, live);
      if (!CODEX_PLAN) die('Could not resolve the Codex plan; pass --codex-plan ' + CODEX_PLANS.join('|'), 1);
      if (CODEX_PLAN === prev) err(`codex plan: ${CODEX_PLAN} (recorded by the previous install)`);
      else err(`detected codex plan: ${CODEX_PLAN} (${why})`);
    }
  }
  CODEX_PLAN = codexPlanOf(CODEX_PLAN);
  const label = CODEX_LABELS[CODEX_PLAN];
  const profileFile = path.join(TMP, 'codex-profile.json');
  const codexProfile = agenticProfile('codex', `codex-${CODEX_PLAN}`, CODEX_PLAN, label, 'no');
  const P = JSON.parse(python([path.join(SRC, 'scripts/resolve-profile.py'), `codex-${CODEX_PLAN}`, '--src', SRC,
    '--plan', CODEX_PLAN, '--label', label, '--fable', 'no', '--context', CONTEXT, '--print', 'full']));
  fs.writeFileSync(profileFile, JSON.stringify(P));
  let apiKeySignIn = false;
  try { apiKeySignIn = readJSON(path.join(CODEX_DIR, 'auth.json')).auth_mode === 'apikey'; } catch (e) { /* sign-in unverified */ }
  if (P.session.model === 'gpt-6.3-astra' && !apiKeySignIn) checkTargetVersion('codex', '0.177.1', 'Astra 6.3 with ChatGPT sign-in');
  const s = (v) => (v === null || v === undefined ? 'null' : String(v));
  const codexLabel = (m) => s((P.labels && P.labels[m] !== undefined && P.labels[m] !== null && P.labels[m] !== false) ? P.labels[m] : m);
  const t = (k, f) => s(P.tiers[k][f]);
  // The profile's plan rule names the EXPERT model by placeholder; render() makes one pass.
  const planRule = (P.plan_rule === null || P.plan_rule === undefined ? '' : String(P.plan_rule)).split('{{EXPERT_MODEL}}').join(codexLabel(P.tiers.EXPERT.model));

  python([path.join(SRC, 'scripts/render-codex-agents.py'), '--src', SRC, '--out', path.join(TMP, 'codex-agents'),
    '--profile', profileFile, '--ai-shared', path.join(CODEX_DIR, 'riskrails/ai')]);

  let readLines = 'null';
  try { readLines = s(readJSON(path.join(SRC, 'settings.common.json')).env.CLAUDE_READ_MAX_LINES); } catch (e) { /* null */ }
  const vars = {
    CODEX_PLAN: label, CODEX_PLAN_RULE: planRule,
    SESSION_MODEL: codexLabel(P.session.model), SESSION_MODEL_ID: s(P.session.model),
    SESSION_EFFORT: s(P.session.model_reasoning_effort), SUBAGENT_EFFORT: s(P.agents.default_subagent_reasoning_effort),
    FAST_EFFORT: t('FAST', 'effort'), BALANCED_EFFORT: t('BALANCED', 'effort'), STRONG_EFFORT: t('STRONG', 'effort'),
    FAST_MODEL: codexLabel(P.tiers.FAST.model), FAST_MODEL_ID: t('FAST', 'model'),
    BALANCED_MODEL: codexLabel(P.tiers.BALANCED.model), BALANCED_MODEL_ID: t('BALANCED', 'model'),
    STRONG_MODEL: codexLabel(P.tiers.STRONG.model), STRONG_MODEL_ID: t('STRONG', 'model'),
    EXPERT_MODEL: codexLabel(P.tiers.EXPERT.model), EXPERT_MODEL_ID: t('EXPERT', 'model'),
    EXPERT_EFFORT: t('EXPERT', 'effort'), MAX_THREADS: s(P.agents.max_concurrent_threads_per_session),
    PLAN_LABEL: `ChatGPT ${label}`, READ_LINES: readLines,
    AI_SHARED: path.join(CODEX_DIR, 'riskrails/ai'), AI_RESOLVER: path.join(CODEX_DIR, 'riskrails/ai-path'),
  };
  renderStub('global', 'codex', path.join(TMP, 'AGENTS.block.md'), vars);
  renderStub('global', 'codex', path.join(TMP, 'codex-routing.md'), vars, 'routing');
  Object.assign(X, { label, profileFile, codexProfile, P, s, t });
}

// The guard scripts Codex can use. cap-large-read.py is absent: Codex has no hookable Read
// tool. context-guard.py serves both runtimes: it reads its own location to know which;
// dialog-gate.py reads the payload's envelope (R36.19).
const codexHookFiles = () => ['ai-guard.py', 'runtime-gate.py', 'context-guard.py', 'dialog-gate.py', 'update_notice.py', 'notes_context.py'].map((n) => path.join(SRC, 'hooks', n));

function codexDryRun() {
  out(`== codex: plan=${CODEX_PLAN} (${X.label}) session ${X.s(X.P.session.model)} at ${X.s(X.P.session.model_reasoning_effort)} (dry run, nothing written)`);
  out(`== codex: target directory ${CODEX_DIR}`);
  const merged = python([path.join(SRC, 'scripts/merge-codex-config.py'), path.join(CODEX_DIR, 'config.toml'),
    '--profile', X.profileFile, '--status-context', STATUSLINE_CONTEXT, '--dry-run']);
  for (const l of merged.replace(/\n$/, '').split('\n')) if (merged) out('== ' + l);
  out('== AGENTS.md managed block:');
  fs.writeSync(1, read(path.join(TMP, 'AGENTS.block.md')));
  out(`== routing.md (on demand): ${CODEX_DIR}/riskrails/routing.md`);
  fs.writeSync(1, read(path.join(TMP, 'codex-routing.md')));
  out(`== profile.json (plan tables): ${CODEX_DIR}/riskrails/profile.json`);
  out(pretty(X.codexProfile));
  out('== would install:');
  out(`   agents:  ${ls(path.join(TMP, 'codex-agents')).map((n) => n.replace(/\.toml$/, '')).join(',')}`);
  out(`   hooks:   ${codexHookFiles().map((f) => path.basename(f)).join(',')}`);
  const plugin = codexPlugin(CODEX_DIR);
  skillsLine(plugin);
  out('   retire:  skills/{status,ai-status,sdlc-intent,sdlc-plan,sdlc-spec}, into backups/<date>/ if present');
  shimLine('hooks.json');
  pluginLine(plugin, true);
  sharedLine();
  out('   config:  ai-git-guard.json (only if absent)');
  out('   routing: riskrails/routing.md');
  out('   profile: riskrails/profile.json');
  out(`== hooks.json entries (merged into ${CODEX_DIR}/hooks.json):`);
  out(pretty(instanceHooks(readJSON(path.join(SRC, 'codex/hooks.json')), 'codex')));
  out('== reminder: Codex lists a non-managed hook until you review it in /hooks');
}

function codexApply() {
  recheckModelUpdate('codex');
  for (const d of ['agents', 'hooks/lib', 'hooks/guard', 'skills']) mkdirp(path.join(CODEX_DIR, d));
  sweepBak(CODEX_DIR, 'hooks.json', 'config.toml', 'AGENTS.md');

  // -------------------------------------------------------------- 1. agents
  for (const f of glob(path.join(TMP, 'codex-agents'), '.toml')) installFile(f, path.join(CODEX_DIR, 'agents', path.basename(f)), CODEX_DIR);
  retireStaleAgents(CODEX_DIR, 'toml');

  // -------------------------------------------------------------- 2. hooks
  for (const f of codexHookFiles()) {
    const dst = path.join(CODEX_DIR, 'hooks', path.basename(f));
    installFile(f, dst, CODEX_DIR);
    chmodX(dst);
  }
  for (const f of glob(path.join(SRC, 'hooks/guard'), '.py')) installFile(f, path.join(CODEX_DIR, 'hooks/guard', path.basename(f)), CODEX_DIR);
  installFile(path.join(SRC, 'hooks/lib/ai-hook-common.sh'), path.join(CODEX_DIR, 'hooks/lib/ai-hook-common.sh'), CODEX_DIR);
  installFile(path.join(SRC, 'hooks/ai-path-guard-defaults.json'), path.join(CODEX_DIR, 'hooks/ai-path-guard-defaults.json'), CODEX_DIR);
  installFile(path.join(SRC, 'hooks/ai-git-guard-defaults.json'), path.join(CODEX_DIR, 'hooks/ai-git-guard-defaults.json'), CODEX_DIR);
  seedGitGuard(CODEX_DIR);

  // -------------------------------------------------------------- 3. skills
  const plugin = codexPlugin(CODEX_DIR);
  installShared(CODEX_DIR);
  pluginLine(plugin, false);
  installSkills(CODEX_DIR, plugin);

  // -------------------------------------------------------------- 4. hooks.json
  // codex-model-gate entries from before WP5 and runtime-gate ones from an earlier run go
  // first, so the merge adds exactly one gate per event. Codex runs only hooks the user has
  // reviewed (config.toml keeps a trusted_hash per entry): a changed entry is skipped until
  // it is reviewed once in /hooks. A group whose commands are exactly a new group's is
  // replaced by it, as on Claude, so a reinstall carries a widened matcher (R36 7d2); an
  // unchanged group is written back as it was and keeps its trust.
  const HOOKS = path.join(CODEX_DIR, 'hooks.json');
  let hadShim = false, hadGuardShims = false;
  const doc = isFile(HOOKS) ? loadJSONFile(HOOKS) : {};
  {
    hadShim = anyCommand(doc, null, /\/hooks\/codex-model-gate\.py/) > 0;
    hadGuardShims = anyCommand(doc, null, SHIM_RE) > 0;
    dropHooks(doc, /\/hooks\/(codex-model-gate|runtime-gate)\.py/);
    dropHooks(doc, SHIM_RE);
    const keys = pluginHookKeys(plugin, 'codex-hooks.json');
    if (dropPluginDuplicates(doc, keys)) out('removed: the hook entries the riskrails plugin now runs');
    const fresh = withoutPluginHooks(instanceHooks(readJSON(path.join(SRC, 'codex/hooks.json')), 'codex', doc).hooks, keys);
    const changed = Object.entries(fresh).some(([ev, entries]) => ((isObj(doc.hooks) && doc.hooks[ev]) || []).some(
      (old) => entries.some((e) => sameList(commands(e), commands(old)) && !sameList(e, old))));
    writeManaged(CODEX_DIR, HOOKS, pretty(mergeHooks(doc, fresh, true)) + '\n');
    if (changed) out('changed: riskrails hook entries in hooks.json — review them once in /hooks, or Codex skips them');
  }
  out('merged: hooks.json');
  if (hadShim) out('replaced: codex-model-gate.py hooks with runtime-gate.py — review the changed gate entries once in /hooks, or Codex skips them');
  if (hadGuardShims) out('replaced: the ai-git/path/scope-guard.sh hooks with ai-guard.py — review the new guard entry once in /hooks, or Codex skips it');
  retire(CODEX_DIR, 'hooks/codex-model-gate.py');
  retireShims(CODEX_DIR);

  // -------------------------------------------------------------- 5. config.toml
  // Backed up only when the merge changed it: a second install the same day must not replace
  // the user's original with ours.
  const config = path.join(CODEX_DIR, 'config.toml'), proposedConfig = path.join(TMP, 'config.toml.proposed');
  python([path.join(SRC, 'scripts/merge-codex-config.py'), config, '--profile', X.profileFile,
    '--status-context', STATUSLINE_CONTEXT, '--output', proposedConfig], { capture: false });
  writeManaged(CODEX_DIR, config, fs.readFileSync(proposedConfig));

  // -------------------------------------------------------------- 6. AGENTS.md
  managedBlock(path.join(CODEX_DIR, 'AGENTS.md'), path.join(TMP, 'AGENTS.block.md'), 'AGENTS.md');
  mkdirp(path.join(CODEX_DIR, 'riskrails'));
  installFile(path.join(TMP, 'codex-routing.md'), path.join(CODEX_DIR, 'riskrails/routing.md'), CODEX_DIR);
  verifyModelUpdate('codex', CODEX_DIR, X.codexProfile);
  writeProfile(CODEX_DIR, X.codexProfile);
  blockSize(path.join(CODEX_DIR, 'AGENTS.md'), 2560);
  codexDocAdvisory(path.join(CODEX_DIR, 'AGENTS.md'));
}

function codexSummary() {
  const { P, s, t } = X;
  out([
    '',
    'Done (Codex).',
    `  target          ${CODEX_DIR}`,
    `  plan            ${CODEX_PLAN}  (${X.label})`,
    `  session model   ${s(P.session.model)} at effort ${s(P.session.model_reasoning_effort)}`,
    `  subagent default ${s(P.agents.default_subagent_model)} at ${s(P.agents.default_subagent_reasoning_effort)}, at most ${s(P.agents.max_concurrent_threads_per_session)} threads at once`,
    `  FAST tier       ${t('FAST', 'model')} at ${t('FAST', 'effort')} (Explore, log-reader)`,
    `  BALANCED tier   ${t('BALANCED', 'model')} at ${t('BALANCED', 'effort')} (ai-discovery at low)`,
    `  STRONG tier     ${t('STRONG', 'model')} at ${t('STRONG', 'effort')} (ai-reviewer, architect)`,
    `  EXPERT tier     ${t('EXPERT', 'model')} at ${t('EXPERT', 'effort')} (no agent pins it)`,
    `  architect       strongest: ${t('EXPERT', 'model')} at high (unnamed); STRONG: ${t('STRONG', 'model')} at high (named)`,
    `  runtime gate    sends EXPERT work to ${t('STRONG', 'model')} while ${t('EXPERT', 'model')} is rate-limited or`,
    "                  unavailable, explains an EXPERT launch past the plan's budget, reads the quota",
    "                  from the session rollouts; 'runtime-gate.py status' / 'quota' show it",
    `  agents          ${ls(path.join(TMP, 'codex-agents')).map((n) => n.replace(/\.toml$/, '')).join(' ')}`,
    '  hooks           ai-guard (git checks global; path and scope checks where .ai/ exists),',
    '                  runtime-gate, context-guard. No cap-large-read: Codex has no hookable Read tool.',
    `  skills          ${ls(path.join(SRC, 'skills')).join(' ')}`,
    '',
    'Restart Codex, then:',
    '  /hooks         review and trust the guard, gate and context hooks — until you do, Codex skips them',
    '  /skills        lists rr-setup, rr-spec, rr-plan, rr-build, rr-build-all, rr-review, rr-ship, rr-status',
    '  /rr-setup      in a project, to survey it and build .ai/',
    '',
    `Your previous default model was replaced. backups/${stampOf(CODEX_DIR)}/config.toml holds the old one.`,
  ].join('\n'));
}

// ================================================================= uninstall
// --uninstall: bin/uninstall.js plans it from what a home holds; this part reads the home, prints the
// plan and moves through the helpers above. Nothing is deleted: a path goes to backups/<stamp>/.
const lexists = (p) => isLink(p) || exists(p);
const relToSrc = (files) => files.map((f) => path.relative(SRC, f));
const skillDirs = () => ls(path.join(SRC, 'skills')).filter((n) => isDir(path.join(SRC, 'skills', n))).map((n) => 'skills/' + n);
const sharedShipped = () => ['riskrails', 'hooks/ai-path-guard-defaults.json', 'hooks/ai-git-guard-defaults.json',
  ...SHIMS.map((n) => 'hooks/' + n), ...skillDirs()];
const claudeShipped = () => [...glob(path.join(SRC, 'agents'), '.md.tmpl').map((f) => 'agents/' + path.basename(f, '.tmpl')),
  ...relToSrc(claudeHookFiles()), 'bin/claude-1m', 'hooks/fable-gate.py', ...sharedShipped()];
const codexShipped = () => [...glob(path.join(SRC, 'agents'), '.md.tmpl').map((f) => 'agents/' + path.basename(f, '.md.tmpl') + '.toml'),
  ...relToSrc([...codexHookFiles(), ...glob(path.join(SRC, 'hooks/guard'), '.py'), path.join(SRC, 'hooks/lib/ai-hook-common.sh')]),
  'hooks/codex-model-gate.py', ...sharedShipped()];

function readHomeJSON(file) {
  if (!isFile(file)) return null;
  try { return readJSON(file); } catch (e) {
    return die(`riskrails: ${file} is not valid JSON (${e.message}); expected a JSON file, fix it and run --uninstall again`, 1);
  }
}

// The settings keys the recorded plan renders: the plan, fable and context the install wrote to profile.json.
function recordedSnippet() {
  const rec = readHomeJSON(path.join(CLAUDE_DIR, 'riskrails/profile.json'));
  if (!isObj(rec) || !rec.plan) return {};
  const baseline = modelUpdate.previousBaseline(readJSON(path.join(SRC, 'bin/model-defaults.json')), rec, 'claude');
  PLAN = String(rec.plan); FABLE = rec.fable === true ? 'yes' : 'no';
  CONTEXT = isObj(rec.context) && rec.context.mode === 'economy' ? 'economy' : 'default';
  FABLE_GIVEN = CONTEXT_GIVEN = STATUSLINE_GIVEN = true;
  claudeRender();
  const snippet = clone(C.snippet);
  for (const key of ['model', 'availableModels', 'fallbackModel', 'effortLevel', 'modelSettings', 'autoCompactWindow']) delete snippet[key];
  return { ...snippet, ...(baseline?.settings || {}) };
}

// The plan for one home; `names` are the home's JSON and text files, which the planner calls settings.json and CLAUDE.md.
// The oldest backup of a home's settings file: backups/<stamp>/<name> with the smallest stamp; null when none.
function oldestBackup(home, name) {
  const dir = path.join(home, 'backups');
  return (isDir(dir) ? ls(dir) : []).map((d) => path.join(dir, d, name)).find(isFile) || null;
}

function unpublishedBaseline(home, runtime, names) {
  const dir = path.join(home, 'riskrails');
  const recovered = { agents: {} };
  if (!isDir(dir)) return recovered;
  for (const marker of fs.readdirSync(dir).sort()) {
    if (!/^\.pending-\d{4}-\d{2}-\d{2}(?:T\d{6}(?:-\d+)?)?$/.test(marker)) continue;
    const manifest = path.join(home, 'backups', marker.slice('.pending-'.length), 'manifest.json');
    if (!isFile(manifest)) continue;
    const data = readHomeJSON(manifest);
    if (data?.runtime !== runtime || !data.managed || !data.writes) continue;
    for (const [name, info] of Object.entries(data.managed.agents || {})) {
      if (data.writes['agents/' + name]?.completed) recovered.agents[name] = info;
    }
    if (data.writes[names[1]]?.completed) recovered.block_sha256 = data.managed.block_sha256;
    if (runtime === 'claude' && data.writes[names[0]]?.completed) recovered.settings = data.managed.settings;
  }
  return recovered;
}

function homePlan(home, shipped, names, snippet) {
  const text = path.join(home, names[1]);
  const runtime = names[1] === 'CLAUDE.md' ? 'claude' : 'codex';
  const rec = readHomeJSON(path.join(home, 'riskrails/profile.json'));
  const baseline = modelUpdate.previousBaseline(readJSON(path.join(SRC, 'bin/model-defaults.json')), rec, runtime)
    || (!rec && unpublishedBaseline(home, runtime, names));
  const legacy = rec && baseline && baseline !== rec.managed;
  if (!rec && runtime === 'claude') snippet = baseline.settings || {};
  const managedText = isFile(text) ? read(text) : null;
  const block = managedText?.match(/<!-- riskrails:start -->[\s\S]*?<!-- riskrails:end -->/g);
  const ownedBlock = !!(block && block.length === 1 && baseline?.block_sha256 === modelUpdate.digest(block[0], HOME));
  const keptAgents = [];
  const files = shipped.filter((f) => {
    if (!lexists(path.join(home, f))) return false;
    if (!f.startsWith('agents/')) return true;
    const name = path.basename(f), expected = baseline?.agents?.[name]?.sha256 || baseline?.agents_sha256?.[name];
    const file = path.join(home, f);
    if (expected && isFile(file) && (!legacy || !isLink(file))) {
      const content = read(file);
      if (legacy) {
        // The 4.8.0 catalog rendered AI_SHARED under $HOME/<runtime>.
        // Only the selected installation's path can stand for that token.
        const shared = path.join(home, 'riskrails/ai');
        const normalized = content.replace(shared, `<HOME>/${runtime}/riskrails/ai`);
        if (!content.includes('<HOME>') && modelUpdate.digest(normalized) === expected) return true;
      } else if (modelUpdate.digest(content, HOME) === expected) return true;
    }
    keptAgents.push(`${f}: ownership cannot be established or it was edited; left as it is`);
    return false;
  });
  const plan = uninstall.planUninstall({
    gate: bindCommand(legacyGate, "claude"),
    files,
    shippedHooks: shipped.filter((f) => f.startsWith('hooks/')).map((f) => f.slice('hooks/'.length)),
    earlierSettings: oldestBackup(home, names[0]),
    settings: readHomeJSON(path.join(home, names[0])), snippet,
    statusline: readHomeJSON(path.join(home, 'riskrails/statusline.json')),
    claudeMd: managedText, ownedBlock,
  });
  plan.kept.push(...keptAgents);
  if (!ownedBlock && block && !plan.kept.some((item) => item.startsWith('managed block:')))
    plan.kept.push('managed block: ownership cannot be established or it was edited; left as it is');
  for (const e of plan.edited) e.file = e.file === 'settings.json' ? names[0] : names[1];
  return plan;
}

const noopIO = (log) => ({ move() {}, backup() {}, writeJSON() {}, writeText() {}, log });
function homeIO(home, log) {
  const into = (rel) => { const d = path.join(home, 'backups', stampOf(home), rel); mkdirp(path.dirname(d)); return d; };
  return {
    move: (rel) => fs.renameSync(path.join(home, rel), into(rel)),
    backup: (rel) => fs.copyFileSync(fs.realpathSync(path.join(home, rel)), into(rel)),
    writeJSON: (rel, doc) => writeJSONFile(path.join(home, rel), doc),
    writeText: (rel, text) => fs.writeFileSync(path.join(home, rel), text),
    log,
  };
}

// The launcher link the install made in ~/.local/bin: ours only when it points at this home's bin/claude-1m.
const LAUNCHER = path.join(HOME, '.local/bin/claude-1m');
const launcherIsOurs = (home) => isLink(LAUNCHER) && path.resolve(path.dirname(LAUNCHER), fs.readlinkSync(LAUNCHER)) === path.join(home, 'bin/claude-1m');

function runUninstall() {
  const targets = [];
  if (DO_CLAUDE) targets.push({ home: CLAUDE_DIR, plan: homePlan(CLAUDE_DIR, claudeShipped(), ['settings.json', 'CLAUDE.md'], recordedSnippet()), link: launcherIsOurs(CLAUDE_DIR) });
  if (DO_CODEX) targets.push({ home: CODEX_DIR, plan: homePlan(CODEX_DIR, codexShipped(), ['hooks.json', 'AGENTS.md'], {}), link: false });
  const work = targets.filter((t) => t.plan.moved.length > 0 || t.plan.edited.length > 0 || t.link);
  for (const t of targets.filter((x) => !work.includes(x))) out(`nothing to uninstall in ${t.home}: no file the installer ships and no entry of its is left`);
  for (const t of work) {
    out(`== uninstall: ${t.home}${DRY ? ' (dry run, nothing written)' : ''}`);
    out(`   backups: ${t.home}/backups/${stampOf(t.home, true)}/`);
    if (t.link) out('moved: ~/.local/bin/claude-1m -> backups/');
    uninstall.applyUninstall(t.plan, noopIO(out));
  }
  if (DRY || work.length === 0) process.exit(0);
  if (!YES && !/^y(es)?$/i.test(ask('Move these into backups and edit the files above? [y/N] ').trim())) {
    die('riskrails: cancelled — nothing was written', 130);
  }
  for (const t of work) {
    try { uninstall.applyUninstall(t.plan, homeIO(t.home, () => {})); } catch (e) {
      die(`${e.message} (backups: ${t.home}/backups/${stampOf(t.home)}/)`, 1);
    }
    if (t.link) {   // the link itself is renamed, never followed; after the edits, so a failure here leaves settings clean
      const dest = path.join(t.home, 'backups', stampOf(t.home), '.local/bin/claude-1m');
      mkdirp(path.dirname(dest));
      try { fs.renameSync(LAUNCHER, dest); } catch (e) {
        die(`riskrails: could not move ${LAUNCHER} into ${dest} (${e.message}); done: the files and settings of ${t.home}; left: the launcher link; nothing was deleted. Move it by hand, or run --uninstall again once the cause is gone`, 1);
      }
    }
    out(`uninstalled: ${t.home} (${t.plan.moved.length} moved, ${t.plan.edited.length} edited; backups/${stampOf(t.home)}/)`);
  }
  process.exit(0);
}

// ======================================================================= run
const missingHomes = [];
if (!DRY) {
  for (const root of new Set([DO_CLAUDE && CLAUDE_DIR, DO_CODEX && CODEX_DIR].filter(Boolean))) {
    if (isDir(root)) lockHome(root);
    else if (!UNINSTALL) missingHomes.push(root);
  }
}
if (UNINSTALL) runUninstall();
if (DO_CLAUDE) claudeRender();
if (DO_CODEX) codexRender();
checkHomeJSON([...(DO_CLAUDE ? [path.join(CLAUDE_DIR, 'settings.json')] : []), ...(DO_CODEX ? [path.join(CODEX_DIR, 'hooks.json')] : [])]);
if (DO_CODEX) python([path.join(SRC, 'scripts/merge-codex-config.py'), path.join(CODEX_DIR, 'config.toml'),
  '--profile', X.profileFile, '--status-context', STATUSLINE_CONTEXT, '--dry-run']);
const ownership = [];
if (DO_CLAUDE) {
  const proposed = {};
  for (const key of ['model', 'availableModels', 'fallbackModel', 'effortLevel', 'modelSettings', 'autoCompactWindow'])
    if (Object.hasOwn(C.snippet, key)) proposed[key] = C.snippet[key];
  ownership.push(prepareModelUpdate('claude', CLAUDE_DIR, C.claudeProfile, proposed, path.join(TMP, 'agents'), path.join(TMP, 'CLAUDE.block.md')));
}
if (DO_CODEX) {
  ownership.push(prepareModelUpdate('codex', CODEX_DIR, X.codexProfile, null, path.join(TMP, 'codex-agents'), path.join(TMP, 'AGENTS.block.md')));
}
if (ownership.some((p) => p.conflicts.length)) die('riskrails: managed values have local changes; reconcile the listed conflicts and run again; nothing was changed', 5);
if (DRY) {
  if (DO_CLAUDE) claudeDryRun();
  if (DO_CODEX) codexDryRun();
  process.exit(0);
}
// Do not create a new home until every target passes preflight. If another
// writer created it meanwhile, the preflight no longer describes this home.
for (const root of missingHomes) {
  try {
    mkdirp(path.dirname(root));
    fs.mkdirSync(root);
    lockHome(root);
    if (fs.readdirSync(root).length) throw new Error('home changed after preflight');
  } catch (e) { die(`riskrails: cannot prepare ${root}: ${e.message}; retry`, 1); }
}
const completedTargets = [];
try {
  if (DO_CLAUDE) { ACTIVE_TARGET = 'claude'; claudeApply(); completedTargets.push('claude'); }
  if (DO_CODEX) { ACTIVE_TARGET = 'codex'; LAST_WRITE = ''; codexApply(); completedTargets.push('codex'); }
} catch (e) {
  const root = ACTIVE_TARGET === 'claude' ? CLAUDE_DIR : CODEX_DIR;
  die(`riskrails: ${ACTIVE_TARGET} update failed at ${ACTIVE_PATH || 'preflight'}: ${e.message}; completed targets: ${completedTargets.join(', ') || 'none'}; last completed write: ${LAST_WRITE || 'none'}; backups: ${path.join(root, 'backups', stampOf(root))}; fix the cause and retry`, 1);
}
ACTIVE_TARGET = '';
if (DO_CLAUDE) claudeSummary();
if (DO_CODEX) codexSummary();
if (WIZARD_COMMAND) out(wizard.finalBox({ command: WIZARD_COMMAND }).join('\n'));
process.exit(0);
