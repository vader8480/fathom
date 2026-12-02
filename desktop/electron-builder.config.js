'use strict';

// electron-builder configuration for Fathom.app (macOS, universal).
//
// Signing follows the environment, so the same command builds either way:
//
//   unsigned (default)   ad-hoc signature, no hardened runtime, no notarization. The app runs
//                        after a one-time "Open Anyway"; it shows a notice when a newer release
//                        exists instead of updating itself.
//   signed               CSC_LINK + CSC_KEY_PASSWORD (a Developer ID Application certificate,
//                        or FATHOM_DESKTOP_SIGN=1 to use one already in the keychain).
//   signed + notarized   the above plus APPLE_ID, APPLE_APP_SPECIFIC_PASSWORD and
//                        APPLE_TEAM_ID. Only this build updates itself.
//
// The decision is signingPlan() in src/core.js (tested in tests/js/desktop-core.test.mjs).

const core = require('./src/core');

// GitHub Actions passes a secret that is not set as an empty string; electron-builder would
// try to use it as a certificate.
for (const key of ['CSC_LINK', 'CSC_KEY_PASSWORD', 'CSC_NAME', 'APPLE_ID', 'APPLE_APP_SPECIFIC_PASSWORD', 'APPLE_TEAM_ID']) {
  if (typeof process.env[key] === 'string' && process.env[key].trim() === '') delete process.env[key];
}

const plan = core.signingPlan(process.env);
const targets = ['dmg', 'zip'].map((target) => ({ target, arch: ['universal'] }));

module.exports = {
  appId: 'io.github.vader8480.fathom',
  productName: 'Fathom',
  copyright: 'Fathom contributors, MIT License',
  directories: { buildResources: 'build', output: 'dist' },
  files: ['src/**/*', 'package.json'],
  asar: true,
  electronLanguages: ['en'],
  // The app never runs as plain Node, whatever the environment or command line says.
  electronFuses: {
    runAsNode: false,
    enableNodeOptionsEnvironmentVariable: false,
    enableNodeCliInspectArguments: false,
  },
  extraMetadata: { fathomDesktop: { autoUpdate: plan.autoUpdate } },
  mac: {
    category: 'public.app-category.productivity',
    icon: 'build/icon.icns',
    target: targets,
    artifactName: 'Fathom-${version}-mac-${arch}.${ext}',
    // "-" is an ad-hoc signature: Apple silicon refuses to run code without any, and it keeps
    // the bundle intact so Gatekeeper offers "Open Anyway" rather than calling the app damaged.
    identity: plan.signed ? undefined : '-',
    hardenedRuntime: plan.signed,
    entitlements: 'build/entitlements.mac.plist',
    entitlementsInherit: 'build/entitlements.mac.plist',
    gatekeeperAssess: false,
    notarize: plan.notarize,
    extraResources: [
      { from: 'node_modules/electron/dist/LICENSE', to: 'LICENSE.electron.txt' },
      { from: 'node_modules/electron/dist/LICENSES.chromium.html', to: 'LICENSES.chromium.html' },
    ],
    // Electron's stock texts say the app "needs" these; it asks for none of them.
    extendInfo: {
      NSCameraUsageDescription: 'Fathom does not use the camera.',
      NSMicrophoneUsageDescription: 'Fathom does not use the microphone.',
      NSBluetoothAlwaysUsageDescription: 'Fathom does not use Bluetooth.',
      NSBluetoothPeripheralUsageDescription: 'Fathom does not use Bluetooth.',
    },
  },
  dmg: {
    title: 'Fathom ${version}',
    writeUpdateInfo: false,
  },
  publish: null,
};
