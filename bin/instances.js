'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawnSync } = require('child_process');

const flags = { claude: '--home', codex: '--codex-home', antigravity: '--antigravity-home' };
const markers = {
  claude: ['.claude.json', 'riskrails/profile.json', '.credentials.json'],
  codex: ['auth.json', 'riskrails/profile.json'],
  antigravity: ['config/plugins/riskrails', 'antigravity-cli'],
};

function discover(home, active, target) {
  const found = [];
  const allowed = (rt) => target === 'auto' || target === rt || (target === 'both' && rt !== 'antigravity');
  for (const [rt, dir] of Object.entries(active)) {
    if (dir && allowed(rt)) found.push([rt, path.resolve(dir)]);
  }
  if (!fs.existsSync(home)) return found;
  for (const entry of fs.readdirSync(home, { withFileTypes: true })) {
    // Don't follow arbitrary links or descend into backup and cache trees.
    if (!entry.isDirectory()) continue;
    const match = /^\.(claude|codex|gemini|antigravity)(?:[-_][\w.-]+)?$/.exec(entry.name);
    if (!match) continue;
    const rt = match[1] === 'gemini' ? 'antigravity' : match[1];
    if (!allowed(rt)) continue;
    const dir = path.join(home, entry.name);
    if (markers[rt].some((file) => fs.existsSync(path.join(dir, file))) ||
        (entry.name === '.claude' && fs.existsSync(dir + '.json'))) found.push([rt, dir]);
  }
  return found;
}

function unique(entries) {
  const seen = new Map();
  const result = [];
  for (const [rt, dir] of entries) {
    const key = fs.existsSync(dir) ? fs.realpathSync(dir) : dir;
    if (seen.has(key)) {
      if (seen.get(key) !== rt) throw new Error('conflicting runtimes for ' + dir);
      continue;
    }
    seen.set(key, rt);
    result.push([rt, dir]);
  }
  return result;
}

// agy stores native plugins relative to HOME even when GEMINI_HOME is set.
function native(dir, source, remove) {
  if (remove && !fs.existsSync(path.join(dir, 'config/plugins/riskrails'))) return 0;
  fs.mkdirSync(dir, { recursive: true });
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'riskrails-agy-'));
  try {
    fs.symlinkSync(dir, path.join(temp, '.gemini'), 'dir');
    const args = remove ? ['uninstall', 'riskrails'] : ['install', source];
    const result = spawnSync('agy', ['plugin', ...args], {
      env: { ...process.env, HOME: temp, GEMINI_HOME: dir }, stdio: 'inherit',
    });
    if (result.error) throw result.error;
    return result.status ?? 1;
  } finally {
    fs.rmSync(temp, { recursive: true, force: true });
  }
}

// Child invocations always have one explicit home. They keep separate locks,
// backups, plan detection and ownership journals, including during a retry.
function run(entries, options) {
  let failed = false;
  for (const [rt, dir] of unique(entries)) {
    const { source, remove, dry, yes, ask, args } = options;
    const action = remove ? 'uninstall' : 'install/update';
    console.error(`== ${action} ${rt}: ${dir}`);
    try {
      let status;
      if (rt === 'antigravity') {
        if (dry) continue;
        if (!yes && (!process.stdin.isTTY || !/^y(es)?$/i.test(ask(`${action} RiskRails in ${dir} via agy? [y/N] `)))) {
          console.error('Skipped Antigravity. Pass --yes to confirm.');
          failed = true;
          continue;
        }
        status = native(dir, source, remove);
      } else {
        const child = spawnSync(process.execPath, [process.argv[1], '--target', rt, flags[rt], dir, ...args],
          { stdio: 'inherit' });
        if (child.error) throw child.error;
        status = child.status ?? 1;
      }
      if (status === 130) return status;
      if (status) throw new Error('exit ' + status);
    } catch (error) {
      console.error(`riskrails: ${rt} ${dir}: ${error.message}`);
      failed = true;
    }
  }
  return failed ? 1 : 0;
}

module.exports = { discover, unique, run };
