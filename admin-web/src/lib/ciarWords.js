import { t } from '../i18n/i18n.jsx';

/* The document is written and locked in English, so what is on record is shown
 * as it was written. What names it (the parts, their headings, the rows) is in
 * the reader's language. Part IV's rows are the audit log's own words
 * (lib/audit.js). */
const WORDS = {
  get 'Timeline and confidence'() { return t('Timeline and confidence'); },
  get 'Scene profile'() { return t('Scene profile'); },
  get 'Scene profile — Coordinator observations'() { return t('Scene profile — Coordinator observations'); },
  get 'Evidence trail'() { return t('Evidence trail'); },
  get 'Crowdsourced evidence trail'() { return t('Crowdsourced evidence trail'); },
  get 'Command audit log'() { return t('Command audit log'); },
  get 'Resources and logistics'() { return t('Resources and logistics'); },
  get 'Formal narrative'() { return t('Formal narrative'); },
  get Date() { return t('Date'); },
  get 'First report'() { return t('First report'); },
  get 'Peak report volume'() { return t('Peak report volume'); },
  get 'First acknowledge'() { return t('First acknowledge'); },
  get 'Arrived on scene'() { return t('Arrived on scene'); },
  get 'Alarm level'() { return t('Alarm level'); },
  get 'Under control'() { return t('Under control'); },
  get 'Fire out confirmed'() { return t('Fire out confirmed'); },
  get 'Final confidence'() { return t('Final confidence'); },
  get 'False alarm'() { return t('False alarm'); },
  get 'Fire type'() { return t('Fire type'); },
  get 'Smoke colour'() { return t('Smoke colour'); },
  get 'Sound and visual signs'() { return t('Sound and visual signs'); },
  get 'Agencies requested'() { return t('Agencies requested'); },
  get Narrative() { return t('Narrative'); },
  get Reports() { return t('Reports'); },
  get 'Reporters’ badges'() { return t('Reporters’ badges'); },
  get 'Citizens asked nearby'() { return t('Citizens asked nearby'); },
  // As the records locked before v1.12.59 have it.
  get 'Residents asked nearby'() { return t('Citizens asked nearby'); },
  get 'Safety roll call'() { return t('Safety roll call'); },
  get 'Said the fire looked out'() { return t('Said the fire looked out'); },
  get 'Reports in the order they came in'() { return t('Reports in the order they came in'); },
  get 'On scene'() { return t('On scene'); },
  get 'Water used'() { return t('Water used'); },
  get 'Backup that arrived'() { return t('Backup that arrived'); },
  get 'Water requested'() { return t('Water requested'); },
  get 'Equipment requested'() { return t('Equipment requested'); },
  get 'Backup requested'() { return t('Backup requested'); },
  get 'Fire code'() { return t('Fire code'); },
  get 'Time of the incident'() { return t('Time of the incident'); },
  get 'Time the fire was out'() { return t('Time the fire was out'); },
  get Units() { return t('Units'); },
  get Driver() { return t('Driver'); },
  get Crew() { return t('Crew'); },
  get 'Equipment taken'() { return t('Equipment taken'); },
  get 'No report from'() { return t('No report from'); },
};

/// What names a part or a row, in the reader's language. One about a team ends
/// in its name: "Narrative · Example Fire Volunteers". The record has straight
/// apostrophes, the texts here curly ones.
export function ciarWord(text) {
  const said = String(text ?? '').replaceAll("'", '’');
  const numbered = said.match(/^Report (\d+)$/);
  if (numbered) return t('Report {number}', { number: numbered[1] });
  const [name, ...team] = said.split(' · ');
  return [WORDS[name] ?? t(name), ...team].join(' · ');
}

/// The line under a group's title: who reported it and when, or how many more.
export function ciarSub(text) {
  if (!text) return null;
  const by = text.match(/^Reported by (.+?), (.+)$/);
  if (by) return t('Reported by {name}, {time}', { name: by[1], time: by[2] });
  const more = text.match(/^and (\d+) more reports?$/);
  if (more) return t('and {count} more reports', { count: more[1] });
  return text;
}
