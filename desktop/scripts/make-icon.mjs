// Regenerates desktop/build/icon.png (1024 px) and desktop/build/icon.icns from the Fathom logo:
// the "F" of fathom/static/icons/icon-512.png on its #0b1020 ground, set on the macOS rounded
// square (824 px body on a 1024 px canvas). Pure Node (zlib), no image tools needed:
//
//   node desktop/scripts/make-icon.mjs
//
// Both outputs are committed; rerun this only when the logo changes.
import { deflateSync } from 'node:zlib';
import { writeFileSync, mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const OUT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', 'build');

const GROUND = [0x0b, 0x10, 0x20];
const GLYPH = [0x8e, 0xa2, 0xff];
// The glyph in the 512 px logo's coordinates: [x0, y0, x1, y1), stem, top bar, middle bar.
const GLYPH_RECTS = [[155, 109, 219, 403], [155, 109, 367, 168], [155, 233, 321, 288]];
// macOS icon grid, in 1024 px units.
const CANVAS = 1024;
const BODY = 824;
const INSET = (CANVAS - BODY) / 2;
const RADIUS = 185;
// The glyph sits a little smaller on the rounded body than on the square logo.
const GLYPH_SCALE = 0.86;

function overlap(a0, a1, b0, b1) {
  return Math.max(0, Math.min(a1, b1) - Math.max(a0, b0));
}

function render(size) {
  const k = size / CANVAS;
  const bodyScale = (BODY / 512) * GLYPH_SCALE;
  const bodyOffset = INSET + (BODY * (1 - GLYPH_SCALE)) / 2;
  const rects = GLYPH_RECTS.map((r) => r.map((v) => (bodyOffset + v * bodyScale) * k));
  const half = (BODY * k) / 2;
  const radius = RADIUS * k;
  const centre = size / 2;
  const px = Buffer.alloc(size * size * 4);
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      // Rounded-square coverage from the signed distance at the pixel centre.
      const qx = Math.abs(x + 0.5 - centre) - (half - radius);
      const qy = Math.abs(y + 0.5 - centre) - (half - radius);
      const dist = Math.hypot(Math.max(qx, 0), Math.max(qy, 0)) + Math.min(Math.max(qx, qy), 0) - radius;
      const body = Math.min(1, Math.max(0, 0.5 - dist));
      // Glyph coverage: the union of three axis-aligned bars, exact per pixel.
      let glyph = 0;
      for (const [x0, y0, x1, y1] of rects) {
        glyph = Math.max(glyph, overlap(x, x + 1, x0, x1) * overlap(y, y + 1, y0, y1));
      }
      const i = (y * size + x) * 4;
      for (let c = 0; c < 3; c++) px[i + c] = Math.round(GROUND[c] + (GLYPH[c] - GROUND[c]) * glyph);
      px[i + 3] = Math.round(body * 255);
    }
  }
  return px;
}

const CRC_TABLE = (() => {
  const t = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let j = 0; j < 8; j++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    t[n] = c >>> 0;
  }
  return t;
})();

function crc32(buf) {
  let c = 0xffffffff;
  for (const b of buf) c = CRC_TABLE[(c ^ b) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function chunk(type, data) {
  const head = Buffer.alloc(8);
  head.writeUInt32BE(data.length, 0);
  head.write(type, 4, 'latin1');
  const tail = Buffer.alloc(4);
  tail.writeUInt32BE(crc32(Buffer.concat([head.subarray(4), data])), 0);
  return Buffer.concat([head, data, tail]);
}

function png(size) {
  const px = render(size);
  const raw = Buffer.alloc(size * (size * 4 + 1));
  for (let y = 0; y < size; y++) px.copy(raw, y * (size * 4 + 1) + 1, y * size * 4, (y + 1) * size * 4);
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(size, 0);
  ihdr.writeUInt32BE(size, 4);
  ihdr[8] = 8;
  ihdr[9] = 6;
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk('IHDR', ihdr),
    chunk('IDAT', deflateSync(raw, { level: 9 })),
    chunk('IEND', Buffer.alloc(0)),
  ]);
}

// .icns: "icns" + total length, then one PNG per (type, pixel size) entry.
const ICNS_ENTRIES = [
  ['icp4', 16], ['icp5', 32], ['ic07', 128], ['ic08', 256], ['ic09', 512], ['ic10', 1024],
  ['ic11', 32], ['ic12', 64], ['ic13', 256], ['ic14', 512],
];

function icns() {
  const cache = new Map();
  const parts = ICNS_ENTRIES.map(([type, size]) => {
    if (!cache.has(size)) cache.set(size, png(size));
    const data = cache.get(size);
    const head = Buffer.alloc(8);
    head.write(type, 0, 'latin1');
    head.writeUInt32BE(data.length + 8, 4);
    return Buffer.concat([head, data]);
  });
  const body = Buffer.concat(parts);
  const head = Buffer.alloc(8);
  head.write('icns', 0, 'latin1');
  head.writeUInt32BE(body.length + 8, 4);
  return Buffer.concat([head, body]);
}

mkdirSync(OUT, { recursive: true });
writeFileSync(path.join(OUT, 'icon.png'), png(1024));
writeFileSync(path.join(OUT, 'icon.icns'), icns());
console.log('wrote ' + path.join(OUT, 'icon.png') + ' and icon.icns');
