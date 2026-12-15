// Shared browser helpers for sending files to the configured provider: the destination banner and photo
// re-encoding (long edge ≤ 2000 px, JPEG 0.85, which also drops EXIF such as GPS). `prefix` keeps each
// feature's CSS classes (`di-dest`, `di-dest-title`, …).
import { h } from './dom.js';
import { destinationText, fitSize, newNonce } from './image-consent-core.js';

export function destinationBanner(dest, opts) {
  opts = opts || {};
  const p = opts.prefix || 'ic';
  return h('div', { class: p + '-dest', role: 'note', 'data-local': dest && dest.local ? 'true' : 'false', 'data-provider': dest ? dest.provider : '' }, [
    h('strong', { class: p + '-dest-title' }, dest && dest.local ? 'Stays on your network' : 'Leaves your network'),
    h('p', { class: p + '-dest-text' }, destinationText(dest, opts.what)),
    opts.keep ? h('p', { class: p + '-dest-keep muted' }, opts.keep) : null,
  ]);
}

export function nonce() {
  const c = typeof window !== 'undefined' && window.crypto && window.crypto.getRandomValues ? window.crypto : null;
  return newNonce(c ? function (n) { return c.getRandomValues(new Uint8Array(n)); } : null);
}

// File -> {name, dataUrl}: decoded by the browser, scaled, re-encoded as JPEG (no metadata).
export function readPhoto(file, maxEdge) {
  return new Promise(function (resolve, reject) {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = function () {
      try {
        const size = fitSize(img.naturalWidth, img.naturalHeight, maxEdge);
        const canvas = document.createElement('canvas');
        canvas.width = size.w;
        canvas.height = size.h;
        const g = canvas.getContext('2d');
        g.fillStyle = '#fff';
        g.fillRect(0, 0, size.w, size.h);
        g.drawImage(img, 0, 0, size.w, size.h);
        const dataUrl = canvas.toDataURL('image/jpeg', 0.85);
        URL.revokeObjectURL(url);
        resolve({ name: file.name || 'photo', dataUrl: dataUrl });
      } catch (e) {
        URL.revokeObjectURL(url);
        reject(e);
      }
    };
    img.onerror = function () {
      URL.revokeObjectURL(url);
      reject(new Error(file.name + ' could not be read. Use a JPEG, PNG, WebP or GIF photo.'));
    };
    img.src = url;
  });
}

// File -> data: URL of its bytes, unchanged.
export function readFile(file) {
  return new Promise(function (resolve, reject) {
    const r = new FileReader();
    r.onload = function () { resolve(String(r.result || '')); };
    r.onerror = function () { reject(new Error(file.name + ' could not be read.')); };
    r.readAsDataURL(file);
  });
}
