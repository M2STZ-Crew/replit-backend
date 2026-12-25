// What the console says aloud: "Fire escalation request" and "Fire escalated"
// (v1.12.62). Run: npm test
import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { beforeEach, test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { build } from 'vite';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const REQUEST = [{ voice: 'alarm_request', categories: ['fire'] }];
const RAISED = [{ voice: 'alarm_raised', categories: ['fire', 'medical'] }];
const FIRE = { requested_agencies: ['fire_volunteer'] };

const store = new Map();
globalThis.localStorage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => { store.set(k, String(v)); } };

// A pretend speaker: what was started, how loud, and when.
let played = [];
let missing = [];
let clock = 0;
const node = (extra) => ({ connect(next) { this.next = next; return next; }, ...extra });
const ramp = () => ({ value: 1, setValueAtTime() {}, linearRampToValueAtTime() {}, exponentialRampToValueAtTime() {} });
class Speaker {
  state = 'running';
  destination = {};
  get currentTime() { return clock; }
  createGain() { return node({ gain: ramp() }); }
  createBufferSource() {
    return node({
      start(at) { played.push({ file: this.buffer.file, volume: this.next.gain.value, at }); },
      stop() {},
    });
  }
  createOscillator() {
    return node({ frequency: ramp(), start(at) { played.push({ file: 'pattern', at }); }, stop() {} });
  }
  async decodeAudioData(file) { return { file, duration: 3 }; }
}
globalThis.window = { AudioContext: Speaker, addEventListener() {} };
globalThis.fetch = async (path) => {
  assert.ok(existsSync(join(root, 'public', path)), `${path} is in public/sounds`);
  return { ok: !missing.includes(path), statusText: 'Not Found', arrayBuffer: async () => path.replace(/^\/sounds\/|\.mp3$/g, '') };
};

const [{ output: [{ code }] }] = await build({
  root, configFile: false, logLevel: 'silent', esbuild: { jsx: 'automatic' },
  build: { write: false, minify: false, copyPublicDir: false, lib: { entry: 'src/sound/cues.js', formats: ['es'] } },
});
let copies = 0;
/// The console's sounds as a page just opened in [language] has them.
async function open(language, settings = null) {
  store.clear();
  store.set('rpl-language', language);
  if (settings) store.set('replit.sound.v1', JSON.stringify(settings));
  copies += 1;
  return import(`data:text/javascript;base64,${Buffer.from(`${code}\n// ${copies}`).toString('base64')}`);
}
const files = () => played.map((p) => p.file);

beforeEach(() => { played = []; missing = []; clock = 0; });

test('both voices speak the console’s language', async () => {
  const en = await open('en');
  await en.announce([], ['fire'], [...REQUEST, ...RAISED]);
  assert.deepEqual(files(), ['alarm_request_en', 'alarm_raised_en']);
  played = [];
  const tl = await open('tl');
  await tl.announce([], ['fire'], [...REQUEST, ...RAISED]);
  assert.deepEqual(files(), ['alarm_request_tl', 'alarm_raised_tl']);
});

test('a voice keeps to its category’s volume, and to its mute', async () => {
  const volume = { fire: 0.4, police: 0.8, medical: 0.9, barangay: 0.8 };
  const medicalToo = await open('en', { enabled: true, volume, muted: {} });
  await medicalToo.announce([], ['fire', 'medical'], RAISED);
  await medicalToo.announce([], ['fire'], RAISED);
  assert.deepEqual(played.map((p) => p.volume), [0.9, 0.4]);
  played = [];
  const muted = await open('en', { enabled: true, volume, muted: { fire: true } });
  assert.equal(await muted.announce([], ['fire'], REQUEST), 0);
  const off = await open('en', { enabled: false, volume, muted: {} });
  assert.equal(await off.announce([], ['fire'], REQUEST), 0);
  const police = await open('en');
  assert.equal(await police.announce([], ['police'], RAISED), 0, 'an organization hears only its own');
  assert.deepEqual(played, []);
});

test('a voice that will not load is its category’s alarm, never silence', async () => {
  missing = ['/sounds/alarm_request_en.mp3'];
  const cues = await open('en');
  await cues.announce([], ['fire'], REQUEST);
  assert.deepEqual(files(), ['fire']);
  played = [];
  missing = ['/sounds/alarm_request_en.mp3', '/sounds/fire.mp3'];
  const bare = await open('en');
  assert.ok(await bare.announce([], ['fire'], REQUEST) > 0);
  assert.equal(files()[0], 'pattern');
});

test('voices never talk over each other or over the alarm', async () => {
  const cues = await open('en');
  // While a fire rings, a pass says what waited, once each, and then rings.
  const lasts = await cues.announce([FIRE], ['fire'], [...REQUEST, ...REQUEST, ...RAISED]);
  assert.deepEqual(files(), ['alarm_request_en', 'alarm_raised_en', 'fire']);
  const gaps = played.slice(1).map((p, i) => p.at - played[i].at);
  assert.ok(gaps.every((gap) => gap >= 3), 'one after another');
  assert.ok(lasts >= 9);
  // A second later another request comes in: it waits for its turn.
  clock = 1;
  await cues.announce([], ['fire'], REQUEST);
  assert.ok(played.at(-1).at >= played.at(-2).at + 3);
  // Stopped, the next is heard at once.
  cues.stopCues();
  clock = 2;
  await cues.announce([], ['fire'], REQUEST);
  assert.ok(played.at(-1).at < 2.1);
});
