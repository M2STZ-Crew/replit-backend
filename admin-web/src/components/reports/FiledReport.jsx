import { t } from '../../i18n/i18n.jsx';
import { roleName } from '../../lib/audit.js';
import { momentText } from '../../lib/ciar.js';
import { AGENCY_LABEL, fireTypeText } from '../../lib/status.js';
import Said from './Said.jsx';

/* One filed Post-Incident Report, read only (REPLIT (MAIN) 10 · A61 878:8354):
 * when it happened, the unit and crew that went, and what the captain wrote.
 * Reports sent since v1.12.57 also have the scene profile (COO-13): the smoke,
 * the signs, the water used and the backup that came. Reports cannot be edited
 * after they are sent. */

const SMOKE = {
  get thick_black() { return t('Thick black (petrochemicals suspected)'); },
  get grey_white() { return t('Grey-white (wood, paper)'); },
  get other() { return t('Other'); },
};
const SIGN = {
  get lpg_explosion() { return t('LPG or explosion profile'); },
  get electrical_arcing() { return t('Electrical arcing'); },
  get other() { return t('Other'); },
};

const time = (iso) => momentText(iso) ?? t('Not recorded');
const listed = (values) => (values.length ? values.join(', ') : t('Not recorded'));

function level({ before_pct: before, after_pct: after }) {
  if (before != null && after != null) return `${before}% → ${after}%`;
  if (after != null) return t('{percent}% left', { percent: after });
  return before == null ? null : t('{percent}% before', { percent: before });
}

function came({ name, units }) {
  if (!units) return name;
  return units === 1 ? t('{name} (1 unit)', { name }) : t('{name} ({count} units)', { name, count: units });
}

/// Rows of [label, value]; a value of several lines is an array.
function Facts({ rows }) {
  return (
    <dl className="rpl-facts rpl-facts--wide">
      {rows.map(([label, value]) => (
        <div className="rpl-fact" key={label}>
          <dt>{label}</dt>
          <dd>
            {Array.isArray(value)
              ? value.map((line) => <span className="rpl-fact-line" key={line}><Said text={line} /></span>)
              : value}
          </dd>
        </div>
      ))}
    </dl>
  );
}

function Panel({ id, title, children }) {
  return (
    <section className="rpl-panel" aria-labelledby={id}>
      <h2 className="rpl-decision-title" id={id}>{title}</h2>
      {children}
    </section>
  );
}

export default function FiledReport({ report: r }) {
  const units = r.units?.length ? r.units : (r.truck_label ? [{ name: r.truck_label, type: r.truck_type }] : []);
  const crew = (r.roster ?? []).map((m) => m.name || m.full_name).filter(Boolean);
  const { smoke_colours: smoke = [], scene_signs: signs = [], water_used: water = [], backup_arrived: backup = [] } = r;
  // One sent before v1.12.57 has no scene profile, so it isn't asked about.
  const profiled = [smoke, signs, water, backup].some((said) => said.length > 0);

  const scene = [
    [t('Outcome'), r.false_alarm ? t('False alarm — no fire found') : t('Fire responded to')],
    [t('Fire type'), fireTypeText(r) ?? t('Not recorded')],
    ...(profiled
      ? [
        [t('Smoke colour'), listed(smoke.map((s) => SMOKE[s] ?? s))],
        [t('Sound and visual signs'), listed(signs.map((s) => SIGN[s] ?? s))],
      ]
      : []),
    [t('Incident time'), time(r.incident_at)],
    [t('Fire out'), time(r.fire_out_at || r.resolved_at)],
    [t('Filed by'), [r.filed_by_name || t('Name not recorded'), roleName(r.filed_by_role)].filter(Boolean).join(' · ')],
    [t('Agency'), AGENCY_LABEL[r.filed_by_agency] ?? r.filed_by_agency ?? t('Not recorded')],
  ];
  const team = [
    [t('Truck'), units.length ? units.map((u) => [u.name, u.type].filter(Boolean).join(' · ')).join(', ') : t('Not recorded')],
    [t('Driver'), r.driver_name || t('Not recorded')],
    [t('Crew'), listed(crew)],
    [t('Equipment taken'), r.equipment_taken?.length ? r.equipment_taken.join(', ') : t('None recorded')],
  ];
  const supply = [
    [t('Water used'), water.length
      ? water.map((w) => [w.name, level(w)].filter(Boolean).join(', '))
      : t('Not recorded')],
    [t('Backup that arrived'), backup.length ? backup.map(came) : t('Not recorded')],
  ];
  const narrative = r.false_alarm ? (r.false_alarm_note || r.notes) : r.notes;

  return (
    <div className="rpl-stack rpl-report">
      <div className="rpl-report-grid">
        <Panel id={`rpl-scene-${r.id}`} title={t('Scene')}><Facts rows={scene} /></Panel>
        <div className="rpl-report-side">
          <Panel id={`rpl-crew-${r.id}`} title={t('Unit and crew')}><Facts rows={team} /></Panel>
          {profiled && (
            <Panel id={`rpl-supply-${r.id}`} title={t('Water and backup')}><Facts rows={supply} /></Panel>
          )}
        </div>
      </div>
      <Panel id={`rpl-narrative-${r.id}`} title={r.false_alarm ? t('What the team found') : t('Narrative')}>
        <p className="rpl-decision-body rpl-report-narrative">{narrative || t('The team wrote no narrative.')}</p>
      </Panel>
    </div>
  );
}
