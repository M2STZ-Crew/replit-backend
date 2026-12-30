// BFP being asked to raise the alarm is on the incident's timeline, and what
// came of it. And who asked whom is a sentence for a screen reader, in Tagalog
// too (v1.12.73). Run: npm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { build } from 'vite';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
let language = 'en';
globalThis.localStorage = { getItem: () => language, setItem() {} };
const [{ output: [{ code }] }] = await build({
  root, configFile: false, logLevel: 'silent', esbuild: { jsx: 'automatic' },
  build: {
    write: false, minify: false, copyPublicDir: false,
    lib: { entry: join(root, 'src/lib/requests.js'), formats: ['es'] },
  },
});
// The language is read once, on loading: a module for each.
const load = (lang) => {
  language = lang;
  return import(`data:text/javascript;base64,${Buffer.from(`${code}\n// ${lang}`).toString('base64')}`);
};
const en = await load('en');
const tl = await load('tl');

const at = (minute) => `2026-12-31T08:${String(minute).padStart(2, '0')}:00Z`;
const VOLUNTEERS = { requested_by: 'ana', requested_by_name: 'Ana Cruz', requested_by_organization_name: 'Hercules' };
const BFP = { reviewed_by: 'ben', reviewed_by_name: 'Ben Reyes', reviewed_by_organization_name: 'BFP Pasay' };
const asked = (minute, level, more = {}) => ({
  ...VOLUNTEERS, id: `${level}@${minute}`, created_at: at(minute), requested_alarm_level: level, status: 'pending', ...more,
});
const answered = (minute, status, more = {}) => ({
  ...BFP, status, reviewed_at: at(minute), executed_at: status === 'approved' ? at(minute) : null, ...more,
});
// BFP raising it without being asked is kept as a request it answered at once.
const raised = (minute, level) => ({
  ...asked(minute, level), ...answered(minute, 'approved'),
  requested_by: 'ben', requested_by_name: 'Ben Reyes', requested_by_organization_name: 'BFP Pasay',
});
const said = (entries) => entries.map((e) => [e.at, e.title, e.sub]);

test('asking BFP is on the timeline at once, with who asked', () => {
  const [entry, ...more] = en.alarmEntries({ alarm_level: 'positive' }, [asked(5, 'second_alarm')]);
  assert.deepEqual(more, []);
  assert.deepEqual([entry.at, entry.title, entry.sub], [at(5), 'Asked BFP for 2nd alarm', 'Ana Cruz · Hercules']);
  assert.equal(entry.tone, 'accent');
});

test('BFP’s yes is the line the incident already has, not a second one', () => {
  const yes = asked(5, 'second_alarm', answered(7, 'approved'));
  assert.deepEqual(said(en.alarmEntries({ alarm_level: 'second_alarm' }, [yes])), [
    [at(5), 'Asked BFP for 2nd alarm', 'Ana Cruz · Hercules'],
  ]);
  // Raised again since: that line now says the newer level.
  assert.deepEqual(said(en.alarmEntries({ alarm_level: 'third_alarm' }, [raised(12, 'third_alarm'), yes])), [
    [at(5), 'Asked BFP for 2nd alarm', 'Ana Cruz · Hercules'],
    [at(7), 'Alarm set to 2nd alarm', 'Ben Reyes · BFP Pasay'],
  ]);
});

test('BFP’s no, and its reason', () => {
  const no = asked(5, 'second_alarm', answered(8, 'rejected', { review_notes: 'Two engines are enough.' }));
  assert.deepEqual(said(en.alarmEntries({ alarm_level: 'positive' }, [no])), [
    [at(5), 'Asked BFP for 2nd alarm', 'Ana Cruz · Hercules'],
    [at(8), 'BFP declined 2nd alarm', 'Ben Reyes · BFP Pasay · Two engines are enough.'],
  ]);
});

test('BFP raising it by itself was asked by nobody', () => {
  assert.deepEqual(en.alarmEntries({ alarm_level: 'first_alarm' }, [raised(4, 'first_alarm')]), []);
  assert.deepEqual(said(en.alarmEntries({ alarm_level: 'third_alarm' }, [raised(4, 'first_alarm')])), [
    [at(4), 'Alarm set to 1st alarm', 'Ben Reyes · BFP Pasay'],
  ]);
  // An officer may ask first, too, and answer it later.
  const { requested_by, requested_by_name, requested_by_organization_name } = raised(5, 'second_alarm');
  const own = { ...asked(5, 'second_alarm', answered(7, 'approved')), requested_by, requested_by_name, requested_by_organization_name };
  assert.deepEqual(said(en.alarmEntries({ alarm_level: 'second_alarm' }, [own])), [
    [at(5), 'Asked BFP for 2nd alarm', 'Ben Reyes · BFP Pasay'],
  ]);
});

test('a level that was only met by a higher one was never set', () => {
  // BFP went straight to 3rd, which answers the request for 2nd, then to 4th.
  const met = asked(5, 'second_alarm', answered(9, 'approved'));
  assert.deepEqual(said(en.alarmEntries({ alarm_level: 'fourth_alarm' }, [raised(9, 'third_alarm'), met])), [
    [at(9), 'Alarm set to 3rd alarm', 'Ben Reyes · BFP Pasay'],
    [at(5), 'Asked BFP for 2nd alarm', 'Ana Cruz · Hercules'],
  ]);
});

test('a request taken back, but not one that made way for another level', () => {
  const back = asked(5, 'second_alarm', {
    status: 'cancelled', reviewed_at: at(6), reviewed_by: 'ana', reviewed_by_name: 'Ana Cruz',
    reviewed_by_organization_name: 'Hercules',
  });
  assert.deepEqual(said(en.alarmEntries({ alarm_level: 'positive' }, [back])), [
    [at(5), 'Asked BFP for 2nd alarm', 'Ana Cruz · Hercules'],
    [at(6), 'Request for 2nd alarm taken back', 'Ana Cruz · Hercules'],
  ]);
  assert.deepEqual(said(en.alarmEntries({ alarm_level: 'positive' }, [asked(6, 'third_alarm'), back])), [
    [at(6), 'Asked BFP for 3rd alarm', 'Ana Cruz · Hercules'],
    [at(5), 'Asked BFP for 2nd alarm', 'Ana Cruz · Hercules'],
  ]);
});

test('the timeline speaks Tagalog too', () => {
  const no = asked(5, 'second_alarm', answered(8, 'rejected'));
  const back = asked(9, 'third_alarm', { status: 'cancelled', reviewed_at: at(10), reviewed_by_name: 'Ana Cruz' });
  const titles = tl.alarmEntries({ alarm_level: 'positive' }, [no, back]).map((e) => e.title);
  assert.deepEqual(titles, [
    'Hiniling sa BFP ang 2nd alarm', 'Tinanggihan ng BFP ang 2nd alarm',
    'Hiniling sa BFP ang 3rd alarm', 'Binawi ang request para sa 3rd alarm',
  ]);
});

const US = { variant: 'agency', organization: { id: 'us' } };
const ME = { id: 'me' };
const field = (r) => ({ type: 'field', r: { requested_by_name: 'Ana Cruz', requested_by_role: 'sub_admin', ...r } });
const CASES = {
  coordinator: field({ organization_id: 'us', organization_name: 'Hercules' }),
  toUs: field({ organization_id: 'them', organization_name: 'BFP Pasay', to_organization_id: 'us' }),
  fromUs: field({ organization_id: 'us', to_organization_id: 'them', to_organization_name: 'BFP Pasay' }),
  elsewhere: field({ organization_id: 'them', organization_name: 'BFP Pasay' }),
  alarm: { type: 'alarm', r: VOLUNTEERS },
  myAlarm: { type: 'alarm', r: { ...VOLUNTEERS, requested_by: 'me' } },
};
const parties = (lib) => Object.fromEntries(Object.entries(CASES).map(([name, item]) => [name, lib.fromTo(US, ME, item)]));

test('who asked whom: seen with an arrow, heard as a sentence', () => {
  assert.deepEqual(parties(en), {
    coordinator: ['Ana Cruz (your Coordinator)', 'you', 'asked you'],
    toUs: ['BFP Pasay', 'you', 'asked you'],
    fromUs: ['You', 'BFP Pasay', 'asked BFP Pasay'],
    elsewhere: ['Ana Cruz', 'BFP Pasay', 'asked BFP Pasay'],
    alarm: ['Ana Cruz', 'BFP', 'asked BFP'],
    myAlarm: ['You', 'BFP', 'asked BFP'],
  });
});

test('in Tagalog it is “sa iyo”, never “sa ikaw”', () => {
  const heard = Object.fromEntries(Object.entries(parties(tl)).map(([name, [from, , words]]) => [name, `${from} ${words}`]));
  assert.equal(heard.coordinator, 'Ana Cruz (Coordinator mo) ang humiling sa iyo');
  assert.equal(heard.toUs, 'BFP Pasay ang humiling sa iyo');
  assert.equal(heard.fromUs, 'Ikaw ang humiling sa BFP Pasay');
  assert.equal(heard.alarm, 'Ana Cruz ang humiling sa BFP');
  assert.doesNotMatch(Object.values(heard).join('\n'), /sa ikaw/);
});

test('the page says it, and hides the arrow and the second name from being said twice', () => {
  const parts = readFileSync(join(root, 'src/components/requests/parts.jsx'), 'utf8');
  assert.match(parts, /<span aria-hidden="true"><Mark name="arrow" \/>\{' '\}\{to\}<\/span>/);
  assert.match(parts, /<span className="web-sr-only">\{said\}<\/span>/);
  const page = readFileSync(join(root, 'src/pages/Requests.jsx'), 'utf8');
  assert.match(page, /<Parties from=\{from\} to=\{to\} said=\{said\} \/>/);
});

test('an incident asks for its own alarm requests', () => {
  // The whole list ends at 200: an older incident's would be missing.
  const desk = readFileSync(join(root, 'src/pages/IncidentDesk.jsx'), 'utf8');
  assert.match(desk, /api\.alarmRequests\(null, \{ areaId: id \}\)/);
});
