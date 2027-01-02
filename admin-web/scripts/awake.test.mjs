// A console that is open hears every new fire: its browser may not put it to
// sleep, and the server knows when it is asleep all the same (v1.12.76).
// Run: npm test
import assert from 'node:assert/strict';
import { dirname, join } from 'node:path';
import { afterEach, test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { build } from 'vite';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const store = new Map([['replit_admin_token', 'made-up']]);
globalThis.localStorage = {
  getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v), removeItem: (k) => store.delete(k),
};
globalThis.window = new EventTarget();

/// The browser's locks: who holds one now.
const held = [];
Object.defineProperty(globalThis, 'navigator', {
  configurable: true,
  value: {
    locks: {
      request: async (name, options, work) => {
        const lock = { name, mode: options.mode };
        held.push(lock);
        try { return await work(lock); } finally { held.splice(held.indexOf(lock), 1); }
      },
    },
  },
});

/// The server's end of the line.
const lines = [];
globalThis.WebSocket = class {
  constructor() { this.readyState = 0; this.heard = []; lines.push(this); }

  send(text) { this.heard.push(JSON.parse(text)); }

  close() { this.readyState = 3; }

  opens() { this.readyState = 1; this.onopen(); }

  says(message) { this.heard = []; this.onmessage({ data: JSON.stringify(message) }); }
};

const [{ output: [{ code }] }] = await build({
  root, configFile: false, logLevel: 'silent', esbuild: { jsx: 'automatic' },
  define: { 'process.env.NODE_ENV': '"production"' },
  build: {
    write: false, minify: false, copyPublicDir: false, lib: { entry: 'src/live/socket.js', formats: ['es'] },
  },
});
const { openLiveSocket } = await import(`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`);

const settled = () => new Promise((done) => { setTimeout(done, 5); });
let stop = () => {};
afterEach(() => { stop(); lines.length = 0; });

async function signedIn() {
  stop = openLiveSocket();
  await settled();
  const [line] = lines;
  line.opens();
  return line;
}

test('the browser leaves the page awake for as long as somebody is signed in', async () => {
  await signedIn();
  assert.deepEqual(held, [{ name: 'replit-admin-awake', mode: 'shared' }], 'shared: a second window has one too');
  stop();
  await settled();
  assert.deepEqual(held, []);
});

test('the console says that it answers, and answers every ping once', async () => {
  const line = await signedIn();
  assert.deepEqual(line.heard[0], { action: 'ping' });
  assert.deepEqual(line.heard.slice(1).map((m) => m.channel), ['map:areas', 'agency:bfp', 'role:admin']);
  for (let i = 0; i < 3; i += 1) {
    line.says({ type: 'ping' });
    assert.deepEqual(line.heard, [{ action: 'ping' }]);
    line.says({ type: 'pong' });
    assert.deepEqual(line.heard, [], 'or the two would never stop');
  }
});

test('neither is news to a page; a fire is', async () => {
  const line = await signedIn();
  const news = [];
  window.addEventListener('replit:live', (e) => news.push(e.detail.type));
  for (const type of ['connected', 'ping', 'pong', 'area']) line.says({ type });
  assert.deepEqual(news, ['area']);
});

test('a browser without locks opens the line all the same', async () => {
  const { navigator } = globalThis;
  Object.defineProperty(globalThis, 'navigator', { configurable: true, value: {} });
  try {
    const line = await signedIn();
    line.says({ type: 'ping' });
    assert.deepEqual(line.heard, [{ action: 'ping' }]);
  } finally {
    Object.defineProperty(globalThis, 'navigator', { configurable: true, value: navigator });
  }
});
