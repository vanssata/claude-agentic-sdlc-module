'use strict';

const crypto = require('crypto');

// Compare managed values individually; an absent old value is distinct from a
// value the user deliberately removed after an earlier installation.
const MISSING = Symbol('missing');
const object = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);
const equal = (a, b) => a === MISSING || b === MISSING ? a === b : JSON.stringify(a) === JSON.stringify(b);
const at = (o, k) => object(o) && Object.hasOwn(o, k) ? o[k] : MISSING;

function planModelUpdate({ baseline = {}, current = {}, proposed = {} }) {
  const conflicts = [];
  const changes = [];
  function merge(old, live, next, name) {
    if (name === 'availableModels' && Array.isArray(live) && Array.isArray(next)) {
      if (!Array.isArray(old)) {
        if (!equal(live, next)) conflicts.push(name);
        return live;
      }
      const previous = Array.isArray(old) ? old : [];
      const removed = previous.filter((item) => !live.includes(item) && next.includes(item));
      if (removed.length) conflicts.push(name);
      const result = live.filter((item) => !previous.includes(item) || next.includes(item));
      for (const item of next) if (!result.includes(item) && !removed.includes(item)) result.push(item);
      if (!equal(result, live)) changes.push(name);
      return result;
    }
    if ((object(old) || object(next)) && (object(live) || live === MISSING)) {
      const result = object(live) ? { ...live } : {};
      const keys = new Set([...Object.keys(object(old) ? old : {}), ...Object.keys(object(next) ? next : {})]);
      for (const key of keys) {
        const value = merge(at(old, key), at(live, key), at(next, key), name ? `${name}.${key}` : key);
        if (value === MISSING || (object(value) && !Object.keys(value).length && object(at(old, key)) && at(next, key) === MISSING)) delete result[key]; else result[key] = value;
      }
      return result;
    }
    if (equal(live, next)) return live;
    if (equal(live, old) || (live === MISSING && old === MISSING)) {
      changes.push(name);
      return next;
    }
    conflicts.push(name);
    return live;
  }
  return { merged: merge(baseline, current, proposed, ''), changes, conflicts };
}

function digest(text, home) {
  return crypto.createHash('sha256').update(home ? text.split(home).join('<HOME>') : text).digest('hex');
}

function previousBaseline(catalog, profile, runtime) {
  if (!profile || profile.runtime !== runtime) return null;
  if (profile.managed && profile.managed.settings) return profile.managed;
  if (profile.plugin_version !== catalog.release) return null;
  const fable = profile.fable ? 'yes' : 'no';
  const context = profile.context && profile.context.mode || 'default';
  return catalog.entries[`${runtime}/${profile.plan}/${fable}/${context}`] || null;
}

module.exports = { planModelUpdate, digest, previousBaseline };
