// Writes the update file a release carries next to the .dmg and .zip:
//
//   node desktop/scripts/make-update-feed.mjs <zip file> [<out file>]
//
// The file is always published as releases/latest/download/fathom-desktop-mac.json. The
// unsigned app reads it to say "a newer version is available"; the signed and notarized app
// hands it to Electron's autoUpdater (Squirrel.Mac's static JSON format).
import { existsSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const DESKTOP = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const core = require('../src/core.js');
const pkg = require('../package.json');

const zip = process.argv[2];
if (!zip || !existsSync(zip)) {
  console.error('usage: make-update-feed.mjs <zip file> [<out file>]');
  process.exit(2);
}
const out = process.argv[3] || path.join(DESKTOP, 'dist', core.UPDATE_FEED_NAME);
const feed = core.buildUpdateFeed({ version: pkg.version, repository: pkg.fathomDesktop.repository, zipName: path.basename(zip) });
writeFileSync(out, JSON.stringify(feed, null, 2) + '\n');
console.log('wrote ' + out + ' for ' + feed.releases[0].updateTo.url);
