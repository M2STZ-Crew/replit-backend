import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import AuditTimeline from '../components/audit/AuditTimeline.jsx';
import CorrectionDialog from '../components/audit/CorrectionDialog.jsx';
import CiarView from '../components/reports/CiarView.jsx';
import FiledReport from '../components/reports/FiledReport.jsx';
import { useConsole } from '../components/ConsoleShell.jsx';
import {
  EmptyState, Mark, PageHeader, Pager, StatePanel, StatusChip, Tabs, usePager,
} from '../components/ui/index.js';
import { t } from '../i18n/i18n.jsx';
import { useLiveEvents } from '../live/socket.js';
import { momentText, useCiar } from '../lib/ciar.js';
import { fireAt, fireName, placeTitle } from '../lib/place.js';
import { fireTypeText } from '../lib/status.js';
import SearchBox from '../components/ui/SearchBox.jsx';
import BackButton from '../components/ui/BackButton.jsx';
import ButtonFace, { useStage } from '../components/ui/ButtonFace.jsx';

/* Reports & CIAR (REPLIT (MAIN) 10 · A60 878:8055, A61 878:8354, A62 878:8549,
 * A66 879:9446).
 *
 * Every filed Post-Incident Report, newest first. Opening one shows it, its
 * incident's CIAR and its incident's audit trail, and downloads the
 * incident's PDF. The records are only read here, but for a correction: an
 * audit entry beside them, which changes neither the report nor the CIAR.
 *
 * The host supplies the readers (src/integrations/records.js):
 *   readReports({ areaId, offset, pageSize }) -> { items, hasMore }
 *   readIncidentReports({ areaId }) -> report[]
 *   readCiar({ areaId }) -> what GET /incidents/{id}/ciar answers
 *   readAuditTrail({ areaId }) -> audit entry[]
 *   addCorrection({ areaId, field, value, reason }) -> correction
 *   downloadIncidentPdf({ areaId, designation })
 *
 * `focusId` opens the report of that incident, on the tab `focusTab`.
 *
 * v1.12.65: a report that is filed joins the list by itself. */

// The latest reports, read at once and paged here like every list (v1.12.47),
// so a search covers all of them rather than one page.
const LOADED = 200;
const NOTICE_MS = 6000;
const message = (e, fallback) => (e instanceof Error && e.message ? e.message : fallback);
const oldestFirst = (a, b) => new Date(a.created_at) - new Date(b.created_at);

const TABS = [
  { key: 'report', get label() { return t('Post-incident report'); } },
  { key: 'ciar', get label() { return t('CIAR'); } },
  { key: 'trail', get label() { return t('Audit trail'); } },
];

function outcome(r) {
  return r.false_alarm ? { label: t('False alarm'), tone: 'warn' } : { label: t('Filed'), tone: 'ok' };
}

/* What is on record about the incident, oldest first, with A65's button. It is
 * read again when `version` moves: something was just put on record. */
function AuditTrail({ areaId, readAuditTrail, version, onCorrect }) {
  const [state, setState] = useState({ phase: 'loading', rows: [], error: null });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let alive = true;
    readAuditTrail({ areaId })
      .then((rows) => { if (alive) setState({ phase: 'ready', rows: [...rows].sort(oldestFirst), error: null }); })
      .catch((e) => { if (alive) setState({ phase: 'error', rows: [], error: message(e, t('The audit trail could not be loaded.')) }); });
    return () => { alive = false; };
  }, [areaId, readAuditTrail, version, attempt]);

  const retry = () => {
    setState({ phase: 'loading', rows: [], error: null });
    setAttempt((a) => a + 1);
  };

  if (state.phase === 'loading') return <StatePanel kind="loading" title={t('Loading the audit trail…')} busy />;
  if (state.phase === 'error') return <StatePanel kind="error" title={t('The audit trail couldn’t load')} description={state.error} onRetry={retry} />;
  const { rows } = state;
  return (
    <section className="rpl-panel rpl-audit-group rpl-audit-trail" aria-labelledby="rpl-trail-title">
      <div className="rpl-audit-trail-head">
        <div className="rpl-cell-text">
          <h2 className="rpl-decision-title" id="rpl-trail-title">{t('Audit trail')}</h2>
          <p className="rpl-cell-meta">
            {rows.length === 1
              ? t('{count} entry, append-only', { count: rows.length })
              : t('{count} entries, append-only', { count: rows.length })}
          </p>
        </div>
        {onCorrect && (
          <button type="button" className="rpl-button rpl-button--secondary" onClick={onCorrect}>{t('Add correction')}</button>
        )}
      </div>
      {rows.length > 0 && <AuditTimeline id="rpl-trail" entries={rows} />}
    </section>
  );
}

function ReportView({
  report, tab: openedOn, readIncidentReports, readCiar, readAuditTrail, addCorrection, downloadIncidentPdf, onBack,
}) {
  const [view, setView] = useState(openedOn ?? 'report');
  const [team, setTeam] = useState({ phase: 'loading', count: 0 });
  const [pdf, setPdf] = useState({ busy: false, error: null });
  const pdfStage = useStage(pdf.busy, pdf.error);
  const [correcting, setCorrecting] = useState(false);
  const [notice, setNotice] = useState(null);
  const [onRecord, setOnRecord] = useState(0);
  const { phase, ciar, error, reload, retry } = useCiar(report.area_id, readCiar);

  useEffect(() => {
    let alive = true;
    Promise.resolve()
      .then(() => readIncidentReports({ areaId: report.area_id }))
      .then((rows) => { if (alive) setTeam({ phase: 'ready', count: Array.isArray(rows) ? rows.length : 0 }); })
      .catch(() => { if (alive) setTeam({ phase: 'error', count: 0 }); });
    return () => { alive = false; };
    // Again as another team's comes in.
  }, [report.area_id, readIncidentReports, ciar?.reports_filed]);

  useEffect(() => {
    if (!notice) return undefined;
    const timer = setTimeout(() => setNotice(null), NOTICE_MS);
    return () => clearTimeout(timer);
  }, [notice]);

  // The trail has more to say once the CIAR is locked or a report comes in.
  const standing = `${ciar?.state}:${ciar?.reports_filed}:${onRecord}`;

  async function download() {
    setPdf({ busy: true, error: null });
    try {
      await downloadIncidentPdf({ areaId: report.area_id, designation: report.area_designation });
      setPdf({ busy: false, error: null });
    } catch (e) {
      setPdf({ busy: false, error: message(e, t('The PDF could not be downloaded. Try again.')) });
    }
  }

  function added() {
    setCorrecting(false);
    setOnRecord((n) => n + 1);
    reload();
    setNotice(t('Correction on record. The CIAR is unchanged.'));
  }

  // Whoever acknowledged first led; until that is known, whose report this is.
  const lead = ciar?.lead_organization;
  const theirs = report.organization_name;
  const by = [report.filed_by_name, lead && lead !== theirs ? theirs : null].filter(Boolean).join(', ');
  const sent = momentText(report.submitted_at);
  const sub = [
    t('Fire out {time}', { time: momentText(report.fire_out_at || report.resolved_at) ?? '—' }),
    by
      ? t('report sent {time} by {name}', { time: sent, name: by })
      : t('report sent {time} by the team captain', { time: sent }),
    lead ? t('lead {organization}', { organization: lead }) : theirs,
  ].filter(Boolean).join(' · ');
  const correct = ciar?.can_correct ? () => setCorrecting(true) : null;

  return (
    <div className={`rpl-page${view === 'ciar' && ciar?.state === 'ready' ? ' rpl-page--fill' : ''}`}>
      <BackButton onClick={onBack}>{t('All reports')}</BackButton>
      <PageHeader
        className="rpl-report-header"
        eyebrow={[report.reference, fireName(report.area_designation), fireTypeText(report)].filter(Boolean).join(' · ')}
        title={placeTitle({ place_line: report.place_line, designation: report.area_designation })}
        description={sub}
        actions={(
          <button type="button" className="rpl-button rpl-button--secondary" onClick={download} disabled={pdf.busy}>
            <ButtonFace stage={pdfStage} working={t('Preparing PDF…')}>{t('Download PDF')}</ButtonFace>
          </button>
        )}
      />
      {pdf.error && <p className="rpl-inline-error" role="alert">{pdf.error}</p>}

      <div className="rpl-toolbar">
        <Tabs label={t('Report')} at={view} onPick={setView} tabs={TABS} />
        {team.phase === 'ready' && team.count > 1 && (
          <p className="rpl-table-foot">{t('{count} teams filed for {fire}; the PDF has every one.', { count: team.count, fire: fireAt(report.area_designation) })}</p>
        )}
      </div>

      {view === 'report' && (
        <>
          <FiledReport report={report} />
          <div className="rpl-alert rpl-alert--info">
            <span className="rpl-alert-mark" aria-hidden="true">i</span>
            <p className="rpl-alert-body">
              {t('Reports can’t be edited after they’re sent.')}
              {correct && (
                <>
                  {' '}{t('If something in it is wrong,')}{' '}
                  <button type="button" className="rpl-text-button rpl-text-button--inline" onClick={correct}>{t('put a correction on record')}</button>.
                </>
              )}
            </p>
          </div>
        </>
      )}
      {view === 'ciar' && (
        phase === 'loading' ? (
          <StatePanel kind="loading" skeleton="lines" rows={8} title={t('Loading the CIAR…')} busy />
        ) : phase === 'error' ? (
          <StatePanel kind="error" title={t('The CIAR couldn’t load')} description={error ?? t('The report and the audit log are on record.')} onRetry={retry} />
        ) : (
          <CiarView ciar={ciar} />
        )
      )}
      {view === 'trail' && (
        <AuditTrail areaId={report.area_id} readAuditTrail={readAuditTrail} version={standing} onCorrect={correct} />
      )}

      {ciar && (
        <CorrectionDialog
          open={correcting}
          incident={{
            areaId: report.area_id, reference: ciar.reference, designation: ciar.designation, fields: ciar.correctable,
          }}
          addCorrection={addCorrection}
          onAdded={added}
          onClose={() => setCorrecting(false)}
        />
      )}
      {notice && <div className="rpl-toast" role="status"><Mark name="check" />{notice}</div>}
    </div>
  );
}

export default function Reports({
  readReports, readIncidentReports, readCiar, readAuditTrail, addCorrection, downloadIncidentPdf,
  focusId = null, focusTab = null,
}) {
  const { org } = useConsole();
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState({ phase: 'loading', rows: [], hasMore: false, error: null });
  const [query, setQuery] = useState('');
  const [selected, setSelected] = useState(null); // { report, tab }
  const [opening, setOpening] = useState(Boolean(focusId));

  const reading = useRef(0);
  const load = useCallback(async ({ quiet = false } = {}) => {
    reading.current += 1;
    const mine = reading.current;
    if (!quiet) setState((s) => ({ ...s, phase: 'loading', error: null }));
    try {
      const page = await readReports({ areaId: null, offset: 0, pageSize: LOADED });
      if (!Array.isArray(page?.items)) throw new Error(t('The reports could not be read. Try again.'));
      if (reading.current === mine) setState({ phase: 'ready', rows: page.items, hasMore: page.hasMore === true, error: null });
    } catch (e) {
      // The list that was read stays when only a later check of it fails.
      if (reading.current === mine) {
        setState((s) => (quiet && s.phase === 'ready' ? s
          : { phase: 'error', rows: [], hasMore: false, error: message(e, t('The reports could not be loaded.')) }));
      }
    }
  }, [readReports]);
  useEffect(() => {
    load();
    return () => { reading.current += 1; };
  }, [load, attempt]);
  useLiveEvents(() => load({ quiet: true }), 'area');

  // Come from an incident: its last report, or the list when it can't be read.
  useEffect(() => {
    if (!focusId) return undefined;
    let alive = true;
    readIncidentReports({ areaId: focusId })
      .then((rows) => { if (alive && rows.length) setSelected({ report: rows.at(-1), tab: focusTab }); })
      .catch(() => {})
      .finally(() => { if (alive) setOpening(false); });
    return () => { alive = false; };
  }, [focusId, focusTab, readIncidentReports]);
  const back = useCallback(() => setSelected(null), []);

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return state.rows;
    return state.rows.filter((r) => [r.reference, r.area_designation, r.place_line, r.organization_name, r.filed_by_name, r.driver_name]
      .some((v) => String(v || '').toLowerCase().includes(q)));
  }, [state.rows, query]);
  const { shown: visible, pager } = usePager(shown, { key: 'reports', reset: [query, attempt] });

  if (selected) {
    return (
      <ReportView
        key={selected.report.id}
        report={selected.report}
        tab={selected.tab}
        readIncidentReports={readIncidentReports}
        readCiar={readCiar}
        readAuditTrail={readAuditTrail}
        addCorrection={addCorrection}
        downloadIncidentPdf={downloadIncidentPdf}
        onBack={back}
      />
    );
  }
  if (opening) return <StatePanel kind="loading" title={t('Opening the report…')} busy />;

  return (
    <div className="rpl-page">
      <PageHeader
        eyebrow={org?.name ?? t('Records')}
        title={t('Reports & CIAR')}
        description={t('Every team’s post-incident report, and each incident’s CIAR.')}
        actions={(
          <button type="button" className="rpl-button rpl-button--secondary" onClick={() => setAttempt((a) => a + 1)} disabled={state.phase === 'loading'}>{t('Refresh')}</button>
        )}
      />

      <div className="rpl-toolbar rpl-toolbar--plain">
        <SearchBox label={t('Search reports')} placeholder={t('Search references, places, names')} value={query} onChange={setQuery} />
      </div>

      {state.phase === 'loading' ? (
        <StatePanel kind="loading" title={t('Loading reports…')} busy />
      ) : state.phase === 'error' ? (
        <StatePanel kind="error" title={t('The reports couldn’t load')} description={state.error} onRetry={() => setAttempt((a) => a + 1)} />
      ) : state.rows.length === 0 ? (
        <EmptyState icon="reports" title={t('No reports filed yet')}>{t('Team captains file them in the app after the fire is out.')}</EmptyState>
      ) : (
        <>
          <div className="web-table-wrap">
            <table className="web-table">
              <caption className="web-sr-only">{t('Filed post-incident reports')}</caption>
              <thead>
                <tr>
                  <th scope="col">{t('Incident')}</th>
                  <th scope="col">{t('Filed')}</th>
                  <th scope="col">{t('Organization')}</th>
                  <th scope="col">{t('Outcome')}</th>
                  <th scope="col"><span className="web-sr-only">{t('Open')}</span></th>
                </tr>
              </thead>
              <tbody>
                {visible.map((r) => (
                  <tr key={r.id} className="web-table-row">
                    <th scope="row">
                      <span className="rpl-cell-text">
                        <span className="rpl-cell-title">{fireName(r.area_designation)}</span>
                        <span className="rpl-cell-meta">{r.reference && `${r.reference} · `}{r.filed_by_name ? t('By {name}', { name: r.filed_by_name }) : t('By the team captain')}{r.driver_name ? t(' · driver {name}', { name: r.driver_name }) : ''}</span>
                      </span>
                    </th>
                    <td className="rpl-cell-quiet" data-label={t('Filed')}>{momentText(r.submitted_at)}</td>
                    <td className="rpl-cell-strong" data-label={t('Organization')}>{r.organization_name || t('Not recorded')}</td>
                    <td data-label={t('Outcome')}><StatusChip {...outcome(r)} /></td>
                    <td className="web-table-action-cell">
                      <button type="button" className="web-table-row-action" onClick={() => setSelected({ report: r, tab: 'report' })}>{t('Open')}<span className="web-sr-only">{' '}{t('the report for')}{' '}{fireName(r.area_designation)}</span>
                      </button>
                    </td>
                  </tr>
                ))}
                {shown.length === 0 && (
                  <tr><td className="web-table-empty" colSpan={5}>{t('Nothing matches “{query}”.', { query })}</td></tr>
                )}
              </tbody>
            </table>
          </div>
          <Pager {...pager} />
          {state.hasMore && (
            <p className="rpl-table-foot">{t('The latest {count} reports are listed.', { count: LOADED })}</p>
          )}
        </>
      )}
    </div>
  );
}
