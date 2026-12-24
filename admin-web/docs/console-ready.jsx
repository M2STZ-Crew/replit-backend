import React, { useCallback, useState } from 'react';
import { createRoot } from 'react-dom/client';

import CreateCoordinatorDialog from '../src/components/accounts/CreateCoordinatorDialog.jsx';
import AdminRegistration from '../src/pages/AdminRegistration.jsx';
import Reports from '../src/pages/Reports.jsx';
import Requests from '../src/pages/Requests.jsx';
import '../src/index.css';
import '../src/styles/pass6.css';
import '../src/styles/pass6-pages.css';
import '../src/styles/pass6-auth.css';
import '../src/styles/pass6-existing.css';
import '../src/styles/pass6-incidents.css';
import '../src/styles/pass6-map.css';
import '../src/styles/pass6-access.css';
import '../src/styles/pass7-responsive.css';
import '../src/styles/pass8-console.css';
import '../src/styles/pass9-refined.css';

/* DEVELOPMENT PREVIEW ONLY — what the console preview (console-preview.html)
 * can't reach by itself: the empty and failed states of the Requests and
 * Reports pages, the Coordinator form's failure, and every state of the Admin
 * registration link, on fictional data. Every callback here is simulated in
 * this page: nothing is fetched, sent or stored.
 * Open http://localhost:5173/docs/console-ready.html on the Vite dev server.
 * Not part of the production build (vite builds index.html only). */

const wait = (ms = 600) => new Promise((r) => setTimeout(r, ms));

function Section({ id, frames, title, note, children }) {
  return (
    <section className="ready-section" aria-labelledby={id}>
      <header className="ready-head">
        <p className="web-eyebrow">{frames}</p>
        <h2 className="rpl-decision-title" id={id}>{title}</h2>
        {note && <p className="rpl-decision-body">{note}</p>}
      </header>
      {children}
    </section>
  );
}

function Choice({ value, options, onChange, label }) {
  return (
    <div className="rpl-choice-options" role="group" aria-label={label}>
      {options.map(([k, text]) => (
        <button key={k} type="button" className={`rpl-choice-option${value === k ? ' is-on' : ''}`} onClick={() => onChange(k)} aria-pressed={value === k}>
          {text}
        </button>
      ))}
    </div>
  );
}

function PageStates() {
  const [which, setWhich] = useState('requests-empty');
  const empty = useCallback(async () => { await wait(); return []; }, []);
  const failing = useCallback(async () => { await wait(); throw new Error('Fictional failure: the server did not answer.'); }, []);
  const emptyPage = useCallback(async () => { await wait(); return { items: [], hasMore: false }; }, []);
  const none = useCallback(async () => [], []);
  const noPdf = useCallback(async () => {}, []);
  const reader = which.endsWith('empty') ? (which.startsWith('requests') ? empty : emptyPage) : failing;
  return (
    <Section id="ready-states" frames="10 · A40, A60 · integrated pages" title="Empty and failed states"
             note="The live pages, given readers that return nothing or fail.">
      <Choice label="State" value={which} onChange={setWhich} options={[
        ['requests-empty', 'Requests · empty'], ['requests-failed', 'Requests · failed'],
        ['reports-empty', 'Reports · empty'], ['reports-failed', 'Reports · failed'],
      ]} />
      <div className="ready-frame">
        {which.startsWith('requests')
          ? <Requests key={which} readRequests={reader} />
          : (
            <Reports
              key={which}
              readReports={reader}
              readIncidentReports={none}
              readCiar={failing}
              readAuditTrail={none}
              addCorrection={failing}
              downloadIncidentPdf={noPdf}
            />
          )}
      </div>
    </Section>
  );
}

function Coordinator() {
  const [open, setOpen] = useState(false);
  const [created, setCreated] = useState(null);
  const [fail, setFail] = useState(false);
  return (
    <Section id="ready-coordinator" frames="10 · A49, A49b" title="Create a Coordinator account"
             note="The Accounts page's form. Here it can fail on purpose.">
      <div className="ready-actions">
        <button type="button" className="rpl-button rpl-button--primary" onClick={() => { setCreated(null); setOpen(true); }}>Create Coordinator</button>
        <label className="ready-toggle"><input type="checkbox" checked={fail} onChange={(e) => setFail(e.target.checked)} /> Simulate a failure</label>
      </div>
      {created && (
        <div className="rpl-alert rpl-alert--ok" role="status">
          <span className="rpl-alert-mark" aria-hidden="true">✓</span>
          <div className="rpl-alert-text">
            <p className="rpl-alert-title">Coordinator account created</p>
            <p className="rpl-alert-body">{created.fullName} · {created.email}{created.title ? ` · ${created.title}` : ''}. Preview only — nothing was sent.</p>
          </div>
        </div>
      )}
      <CreateCoordinatorDialog
        open={open}
        organization="Example Fire Volunteers"
        onClose={() => setOpen(false)}
        onCreate={async (v) => {
          await wait();
          if (fail) throw new Error('Fictional failure: that email already has an account.');
          setCreated(v);
          setOpen(false);
        }}
      />
    </Section>
  );
}

function Registration() {
  const [state, setState] = useState('valid');
  const [done, setDone] = useState(null);
  // A fictional rule and domain for the preview; the real ones are the server's.
  const rule = { test: (p) => /^[a-z0-9-]{3,40}$/.test(p), help: '3–40 characters: lowercase letters, numbers, hyphens' };
  const check = useCallback(async (p) => { await wait(400); if (p === 'taken') return 'taken'; if (p === 'admin') return 'not_allowed'; return 'available'; }, []);
  return (
    <Section id="ready-registration" frames="10 · A07–A11" title="Admin registration link"
             note="The page at /admin-registration, in each state its link can be in. Try “taken” or “admin” as the prefix.">
      <Choice label="Link state" value={state} onChange={(s) => { setDone(null); setState(s); }} options={[['valid', 'Valid'], ['expired', 'Expired'], ['used', 'Already used']]} />
      {done && <p className="rpl-alert-body">Preview only: would create {done.email}.</p>}
      <div className="ready-frame ready-frame--auth">
        <AdminRegistration
          key={state}
          link={{ state, organization: 'Example Rescue Brigade', expiresAt: 'in 48 hours (fictional)' }}
          domain=".admin@example.test"
          rule={rule}
          checkPrefix={check}
          onCreate={async (v) => { await wait(); setDone(v); }}
        />
      </div>
    </Section>
  );
}

function Gallery() {
  return (
    <main className="ready">
      <header className="ready-top">
        <p className="web-eyebrow">Development preview · fictional data</p>
        <h1 className="web-page-title">Page states</h1>
        <p className="web-page-description">Empty, failed and one-off states the console preview doesn’t reach. Nothing here reaches a server.</p>
      </header>
      <PageStates />
      <Coordinator />
      <Registration />
    </main>
  );
}

if (import.meta.env.DEV) {
  createRoot(document.getElementById('root')).render(
    <React.StrictMode>
      <Gallery />
    </React.StrictMode>,
  );
}
