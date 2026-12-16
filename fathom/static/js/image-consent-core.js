// Shared consent and image helpers for features that send files to the configured provider (pure; imports in Node).
// Mirrors fathom/llm/images.py: the destination is shown before anything is chosen, the consent names it, and a
// one-time nonce makes every send its own consent (the server refuses a reused nonce with 409 consent_used).

export const MAX_EDGE = 2000;

export function destinationName(dest) {
  if (!dest) return 'the provider';
  return (dest.label || dest.provider) + (dest.host ? ' (' + dest.host + ')' : '');
}

// The sentence shown before anything is sent. `what` is the plural noun ("Photos", "Documents").
export function destinationText(dest, what) {
  what = what || 'Files';
  if (!dest) return 'No language model is set up.';
  const name = dest.label || dest.provider;
  const where = dest.host ? ' (' + dest.host + ')' : '';
  const model = dest.model ? ', model ' + dest.model : '';
  return dest.local
    ? what + ' are sent to ' + name + where + model + ' on your own network.'
    : what + ' are sent over the internet to ' + name + where + model + '. That provider\u2019s data policy applies.';
}

// 22 url-safe characters; `rand(n)` returns n random bytes (crypto.getRandomValues in the browser).
export function newNonce(rand) {
  const abc = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_';
  const bytes = rand ? rand(22) : null;
  let out = '';
  for (let i = 0; i < 22; i++) out += abc[(bytes ? bytes[i] : Math.floor(Math.random() * 256)) & 63];
  return out;
}

// Body for the server's check_consent (+ claim_consent when a nonce is given, + scope when given).
export function consentFor(dest, extra) {
  dest = dest || {};
  const out = {accepted: true, provider: dest.provider || '', model: dest.model || '', host: dest.host || ''};
  Object.keys(extra || {}).forEach(function (k) { out[k] = extra[k]; });
  return out;
}

// Scale (w, h) so the long edge is at most `max`.
export function fitSize(w, h, max) {
  max = max || MAX_EDGE;
  const long = Math.max(w, h);
  if (!(long > max)) return {w: Math.round(w), h: Math.round(h)};
  const k = max / long;
  return {w: Math.max(1, Math.round(w * k)), h: Math.max(1, Math.round(h * k))};
}

// Exact decoded size of a base64 string or data: URL (what the server counts as the file's bytes).
export function b64Bytes(data) {
  const s = String(data || '');
  const b = s.indexOf('data:') === 0 ? s.slice(s.indexOf(',') + 1) : s;
  if (!b) return 0;
  const pad = b.slice(-2) === '==' ? 2 : (b.slice(-1) === '=' ? 1 : 0);
  return Math.floor(b.length * 3 / 4) - pad;
}
