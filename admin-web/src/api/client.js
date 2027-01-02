import { t as tr } from '../i18n/i18n.jsx';
import { EARLY, endSession, getToken, renew, timeLeft } from './session.js';
// Thin fetch wrapper around the RepLiT FastAPI backend.
//
// The trailing slash is stripped deliberately. Paths below all start with "/",
// so a base of "https://host/" builds "https://host//auth/login" — a double
// slash the router does not match. FastAPI answers that with a 404 whose
// message is the literal "Not Found", which the UI then shows on the login
// form. Pasting a URL with its trailing slash into VITE_API_BASE is the easiest
// mistake to make in a hosting dashboard, and the symptom points nowhere near
// the cause.
const BASE = (import.meta.env.VITE_API_BASE || 'http://localhost:8000').replace(/\/+$/, '');

/// The server's live channel (v1.12.53; live/socket.js).
export function liveSocketUrl(token) {
  return `${BASE.replace(/^http/, 'ws')}/ws?token=${encodeURIComponent(token)}`;
}

/// How long a request may take before it is given up. The free-tier API can
/// take most of a minute to wake after being idle; a request that never
/// answers must still end, so the console can say so instead of waiting
/// forever on a blank screen.
const TIMEOUT_MS = 60_000;

/// A failed request. `status` is the HTTP status, or 0 when the server could
/// not be reached or did not answer in time, so a caller can tell "your
/// session ended" (401/403) apart from "the server is unreachable".
export class ApiError extends Error {
  constructor(message, status, code = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    // The API's machine-readable reason ("wrong_password"), for a message in
    // the console's own words and language.
    this.code = code;
  }
}

/// The API's reasons the console says in its own words and language, whichever
/// page asked; the API's own message is in English. A burner email address
/// (v1.12.23) is refused on the Create Coordinator dialog and the public
/// affiliation form alike.
const OWN_WORDS = new Map([
  ['disposable_email', () => tr('Temporary email addresses can’t be used. Use your own, like Gmail.')],
  ['signed_in_elsewhere', () => tr('Your account was opened on another device and signed out here.')],
  // Five wrong passwords and the account waits (v1.12.36); or Supabase is
  // busy with everyone signing in at once.
  ['too_many_attempts', (data) => tr('Too many wrong passwords. Wait {minutes} min, or use Forgot password?.', {
    minutes: Math.max(1, Math.ceil((data?.details?.retry_after_seconds ?? 900) / 60)),
  })],
  ['too_many_requests', () => tr('Too many sign-ins right now. Try again in a few minutes.')],
  // Since v1.12.74: too many from one address or for one person; the server is
  // full for a moment; and what a fire or a place on the map no longer allows.
  ['limit_reached', () => tr('Too many tries for now. Try again later.')],
  ['database_busy', () => tr('The server is busy. Try again in a minute.')],
  ['another_city', () => tr('Only Admins of its own city and the central hub can delete it.')],
  ['not_alerted', () => tr('This fire hasn’t alerted your station, so you can only follow it.')],
  ['area_ended', () => tr('One of the two incidents has ended, so they stay separate.')],
  ['crews_on_both', () => tr('Crews are on their way to both incidents, so they stay separate.')],
  ['not_waiting', () => tr('Nobody is waiting for this team’s report any more.')],
]);

/// Why this console signed out by itself, for the sign-in page to say
/// (pages/Login.jsx reads the note).
export const SIGNED_OUT_NOTE = 'replit_admin_signed_out';

export function signOutSaying(message) {
  endSession();
  try {
    sessionStorage.setItem(SIGNED_OUT_NOTE, message);
  } catch {
    // Private window: the sign-in page simply shows no note.
  }
}

function leave(message) {
  signOutSaying(message);
  window.location.assign('/');
}

const noAnswer = () => new ApiError(tr('The server did not answer. Try again in a minute.'), 0, 'no_answer');

/// Sends one request, and reads what comes back.
async function ask(path, init) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const resp = await fetch(`${BASE}${path}`, { ...init, signal: controller.signal });
    return { ok: resp.ok, status: resp.status, text: await resp.text() };
  } catch (e) {
    if (e?.name === 'AbortError') throw noAnswer();
    throw new ApiError(tr('Cannot reach the server. Check your connection and try again.'), 0, 'offline');
  } finally {
    clearTimeout(timer);
  }
}

async function askRenewal(refreshToken) {
  const { status, text } = await ask('/auth/refresh', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ refresh_token: refreshToken }),
  });
  let data = null;
  try { data = JSON.parse(text); } catch { /* a host's own error page */ }
  return { status, data };
}

/// Buys the next hour. A sign-in that is over goes to the sign-in page, which
/// says so: until v1.12.60 the console stayed as it was, and heard nothing.
async function renewSession(token) {
  const outcome = await renew(token, askRenewal);
  if (outcome === 'renewed') return;
  if (outcome === 'later') throw noAnswer();
  const message = tr('Your sign-in has ended. Sign in again.');
  leave(message);
  throw new ApiError(message, 401, 'sign_in_ended');
}

/// The token to send now. One about to run out is renewed meanwhile; one that
/// has run out, after a night asleep, is renewed first.
export async function currentToken() {
  const token = getToken();
  const left = token ? timeLeft() : Infinity;
  if (left > EARLY) return token;
  const renewed = renewSession(token);
  if (left > 0) {
    renewed.catch(() => {}); // asked again with the next request
    return token;
  }
  await renewed;
  return getToken();
}

/// Sends a request as the signed-in Admin: once more with a new token, should
/// the server refuse the one it had.
async function withSession(send) {
  const token = await currentToken();
  const resp = await send(token);
  if (resp.status !== 401 || !token) return resp;
  await renewSession(token);
  return send(getToken());
}

async function request(path, { method = 'GET', body, auth = true } = {}) {
  const send = (token) => ask(path, {
    method,
    headers: { 'Content-Type': 'application/json', ...(token && { Authorization: `Bearer ${token}` }) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const { ok, status, text } = auth ? await withSession(send) : await send(null);
  let data = {};
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      // A host's own error page (HTML) rather than the API's JSON.
      throw new ApiError(tr('The server sent an unexpected answer ({status}). Try again in a minute.', { status }), status);
    }
  }
  if (!ok) {
    const own = OWN_WORDS.get(data.error);
    const message = own ? own(data) : data.message || tr('Request failed ({status}).', { status });
    // One device per account (v1.12.27): the newest sign-in wins, and this one
    // is over. So it is when a token this new is refused: the account was
    // turned off.
    if (auth && getToken() && (status === 401 || data.error === 'signed_in_elsewhere')) leave(message);
    throw new ApiError(message, status, data.error ?? null);
  }
  return data;
}

/// Fetch a file the API serves (the incident report PDF) and hand it to the
/// browser as a download. It needs the bearer token, so a plain link will not do.
async function download(path, filename) {
  let resp;
  try {
    resp = await withSession((token) => fetch(`${BASE}${path}`, {
      headers: { Authorization: `Bearer ${token ?? ''}` },
    }));
  } catch (e) {
    if (e instanceof ApiError) throw e;
    throw new Error(tr('Cannot reach the server. Check your connection and try again.'));
  }
  if (!resp.ok) {
    const data = await resp.json().catch(() => ({}));
    throw new Error(data.message || tr('Download failed ({status}).', { status: resp.status }));
  }
  const url = URL.createObjectURL(await resp.blob());
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export const api = {
  login: (email, password) =>
    request('/auth/login', { method: 'POST', auth: false, body: { email, password } }),
  me: () => request('/auth/me'),
  // The language this account reads RepLiT in: the console and the app start
  // in it, and its alerts follow it.
  setLanguage: (language) => request('/auth/me/language', { method: 'PUT', body: { language } }),
  // Checked against the current password; other browsers and phones are then
  // signed out, this one stays signed in.
  changePassword: (currentPassword, newPassword) =>
    request('/auth/me/password', {
      method: 'POST',
      body: { current_password: currentPassword, new_password: newPassword },
    }),
  logout: () => request('/auth/logout', { method: 'POST' }).catch(() => {}),
  // "Forgot password?": the server emails a reset link and answers the same
  // way whether or not the address has an account.
  recover: (email) => request('/auth/recover', { method: 'POST', auth: false, body: { email } }),
  // The SEC certificate, right after the form (v1.12.53): no account, the
  // application's own one-hour token.
  uploadAffiliateCertificate: async (id, token, file) => {
    const body = new FormData();
    body.append('token', token);
    body.append('file', file);
    const resp = await fetch(`${BASE}/affiliates/register/${id}/certificate`, { method: 'POST', body });
    let data = {};
    try { data = await resp.json(); } catch { /* not JSON */ }
    if (!resp.ok) throw new ApiError(data.message || tr('The certificate could not be uploaded.'), resp.status, data.error ?? null);
    return data;
  },
  affiliateCertificate: (id) => request(`/affiliates/${id}/certificate`),
  // An accepted organization sets up its Admin (v1.12.53).
  adminRegistration: (token) =>
    request(`/affiliates/admin-registration?token=${encodeURIComponent(token)}`, { auth: false }),
  adminRegistrationCheck: (token, prefix) => request(
    `/affiliates/admin-registration/check?token=${encodeURIComponent(token)}&prefix=${encodeURIComponent(prefix)}`,
    { auth: false },
  ),
  adminRegistrationCreate: (token, prefix) =>
    request('/affiliates/admin-registration', { method: 'POST', auth: false, body: { token, prefix } }),
  // Public affiliate registration (no account required).
  registerAffiliate: (payload) =>
    request('/affiliates/register', { method: 'POST', auth: false, body: payload }),

  // Dashboard data (admin = staff, sees everything).
  incidentStats: () => request('/incidents/stats'),
  // The Dashboard's Statistics (v1.12.50): 7, 30 or 90 days; 'org' or 'all'.
  incidentStatistics: ({ days, scope }) =>
    request(`/incidents/statistics?${new URLSearchParams({ days: String(days), scope }).toString()}`),
  incidents: (opts = {}) => {
    const q = new URLSearchParams();
    if (opts.activeOnly === false) q.set('active_only', 'false');
    if (opts.status) q.set('status', opts.status);
    if (opts.limit) q.set('limit', String(opts.limit));
    const qs = q.toString();
    return request(`/incidents${qs ? `?${qs}` : ''}`);
  },
  // The closed ones whose place says `query`, a page at a time: { total, bands,
  // items }, where bands counts every confidence (v1.12.75).
  closedIncidents: ({ query = '', band = null, limit = 10, offset = 0 } = {}) => {
    const q = new URLSearchParams({ q: query, limit: String(limit), offset: String(offset) });
    if (band) q.set('band', band);
    return request(`/incidents/closed?${q.toString()}`);
  },
  incident: (id) => request(`/incidents/${id}`),
  incidentDispatches: (id) => request(`/incidents/${id}/dispatches`),
  // The latest fix of each responder on it: an organisation's Admin gets its
  // own people's only (the live map's units, A30).
  responderLocations: (id) => request(`/incidents/${id}/responders/locations`),

  // Verification workflow (Section 2.5, stage 3). incidentReports returns the
  // member reports with the reporter's name and a signed photo URL — the
  // evidence a Sub-Admin reviews before deciding.
  incidentReports: (id) => request(`/incidents/${id}/reports`),

  // Accept (v12 Section 2.5.1) verifies: the first moves the incident Reported
  // -> Verified and sends nobody; it goes On the way when someone responds.
  // Admin pressing this is the
  // safety net for an incident no agency has picked up. There is no separate
  // verify call any more, and no routing: the reporter already said which
  // agencies they wanted, and each of those sees its own Accept.
  incidentAccept: (id) => request(`/incidents/${id}/accept`, { method: 'POST' }),
  incidentReject: (id, reason) =>
    request(`/incidents/${id}/reject`, { method: 'POST', body: { reason } }),

  // The Post-Incident Report a team captain filed after fire out (§2.5.3).
  postIncidentReport: (id) => request(`/incidents/${id}/post-incident-report`),
  // Every responding team's report, in the order they were filed.
  postIncidentReports: (id) => request(`/incidents/${id}/post-incident-reports`),
  // The central hub: the CIAR no longer waits for this team's (v1.12.74).
  stopWaitingForReport: (id, teamId, reason) =>
    request(`/incidents/${id}/post-incident-report/let-off`, { method: 'POST', body: { team_id: teamId, reason } }),
  // The incident's CIAR (v1.12.57): its six parts once it is locked, where it
  // stands until then, and the corrections on record beside it.
  ciar: (id) => request(`/incidents/${id}/ciar`),
  // Put a correction of it on record. The CIAR itself never changes.
  addCorrection: (id, body) =>
    request(`/incidents/${id}/corrections`, { method: 'POST', body }),
  // The incident report PDF: the CIAR's six parts, and the corrections.
  incidentReportPdf: (id, designation) =>
    download(
      `/incidents/${id}/report.pdf`,
      `${(designation || 'incident').replace(/[^\w.-]+/g, '-')}-report.pdf`,
    ),
  equipment: () => request('/equipment'),
  // Fire codes (v1.12.46): the catalog, and pressing one on an incident.
  fireCodes: () => request('/fire-codes'),
  // Take Under control back (v1.12.49).
  withdrawUnderControl: (incidentId) =>
    request(`/incidents/${incidentId}/under-control/withdraw`, { method: 'POST' }),
  pressFireCode: (id, areaId) =>
    request(`/fire-codes/${id}/press`, { method: 'POST', body: { area_id: areaId } }),
  mapLayer: (name, { includeInactive = false } = {}) =>
    request(`/map/${name}${includeInactive ? '?include_inactive=true' : ''}`),

  // Immutable action record (Admin sees all of it).
  auditLogs: (opts = {}) => {
    const q = new URLSearchParams();
    if (opts.limit) q.set('limit', String(opts.limit));
    if (opts.action) q.set('action', opts.action);
    if (opts.areaId) q.set('area_id', opts.areaId);
    const qs = q.toString();
    return request(`/audit-logs${qs ? `?${qs}` : ''}`);
  },

  // National ID review (admin only — Section 2.6): who waits, a page at a time
  // ({ total, items }, the longest waiting first). One of them comes with links
  // to the photos, which lie in a private bucket and stop working after 15
  // minutes, and with `seen`, which a decision names: what the reviewer had in
  // front of them (v1.12.75).
  verifications: ({ limit = 1, offset = 0 } = {}) =>
    request(`/admin/verifications?limit=${limit}&offset=${offset}`),
  verification: (id) => request(`/admin/verifications/${id}`),
  approveVerification: (id, seen, philsysResult) =>
    request(`/admin/verifications/${id}/approve`, {
      method: 'POST',
      body: { seen, philsys_result: philsysResult },
    }),
  rejectVerification: (id, seen, notes, philsysResult) =>
    request(`/admin/verifications/${id}/reject`, {
      method: 'POST',
      body: { seen, notes: notes || null, philsys_result: philsysResult || null },
    }),

  // Coordinators' map changes awaiting an Admin (v1.12.43: water resources are
  // added, changed and switched off from the app, and approved here).
  mapLayerRequests: (status = 'pending') =>
    request(`/map-layer-requests?status=${encodeURIComponent(status)}`),
  approveMapLayerRequest: (id, notes) =>
    request(`/map-layer-requests/${id}/approve`, { method: 'POST', body: { notes: notes || null } }),
  rejectMapLayerRequest: (id, notes) =>
    request(`/map-layer-requests/${id}/reject`, { method: 'POST', body: { notes: notes || null } }),

  // Prank-report strikes (v1.12.41, the central hub's): 3rd and 4th steps to
  // check, appeals to decide, every strike; and marking a report a prank.
  reportStrikes: (view = 'to_check') => request(`/report-strikes?view=${encodeURIComponent(view)}`),
  markPrank: (reportId, reason, serious = false) =>
    request('/report-strikes', { method: 'POST', body: { report_id: reportId, reason, serious } }),
  confirmStrike: (id, note) =>
    request(`/report-strikes/${id}/confirm`, { method: 'POST', body: { note: note || null } }),
  declineStrike: (id, note) =>
    request(`/report-strikes/${id}/decline`, { method: 'POST', body: { note: note || null } }),
  decideStrikeAppeal: (id, decision, note) =>
    request(`/report-strikes/${id}/appeal-decision`, { method: 'POST', body: { decision, note: note || null } }),

  // Affiliate organization review (admin).
  affiliates: (statusFilter) =>
    request(`/affiliates${statusFilter ? `?status=${encodeURIComponent(statusFilter)}` : ''}`),
  // With the first Coordinator's name: their sign-in is made from it (v1.12.51).
  affiliateAccept: (id, { notes, firstName, lastName } = {}) =>
    request(`/affiliates/${id}/accept`, {
      method: 'POST',
      body: {
        notes: notes || null,
        coordinator_first_name: firstName || null,
        coordinator_last_name: lastName || null,
      },
    }),
  affiliateReject: (id, notes) =>
    request(`/affiliates/${id}/reject`, { method: 'POST', body: { notes: notes || null } }),

  // Alarm escalation requests. Every Admin reads them; a Fire Volunteer
  // organisation's Admin asks BFP to raise the alarm (A45), and the BFP
  // Admin sets the level or declines (A46, A46b) — as their Coordinators do
  // on mobile.
  /// The newest 200, those still waiting first; [areaId]: one incident's.
  alarmRequests: (statusFilter, { areaId } = {}) => {
    const q = new URLSearchParams();
    if (statusFilter) q.set('status', statusFilter);
    if (areaId) q.set('area_id', areaId);
    const query = q.toString();
    return request(`/alarm-requests${query ? `?${query}` : ''}`);
  },
  alarmRequestCreate: ({ areaId, level, justification }) =>
    request('/alarm-requests', {
      method: 'POST',
      body: { area_id: areaId, requested_alarm_level: level, justification: justification || null },
    }),
  alarmRequestExecute: (id, notes) =>
    request(`/alarm-requests/${id}/execute`, { method: 'POST', body: { notes: notes || null } }),
  alarmRequestReject: (id, notes) =>
    request(`/alarm-requests/${id}/reject`, { method: 'POST', body: { notes: notes || null } }),
  // Whoever asked, an Admin of their organisation or the system Admin takes a
  // request back: cancels one still waiting, or deletes one BFP did not approve.
  alarmRequestCancel: (id, notes) =>
    request(`/alarm-requests/${id}/cancel`, { method: 'POST', body: { notes: notes || null } }),
  alarmRequestDelete: (id) => request(`/alarm-requests/${id}`, { method: 'DELETE' }),

  // Requests for water, equipment and backup: asked on scene of this
  // organization's Admins (server v1.12.56), or between organizations
  // (v1.12.57; `to_organization_id`). Open ones (sent, acknowledged) unless
  // `statuses` says otherwise. An on-scene one is answered 'acknowledged',
  // 'done' or 'declined'; another organization's 'acknowledged', 'accepted' or
  // 'declined'; what this one asked can be 'cancelled'. Whoever asked is told.
  fieldRequests: (statuses, { areaId } = {}) => {
    const q = new URLSearchParams();
    (statuses ?? []).forEach((s) => q.append('status', s));
    if (areaId) q.set('area_id', areaId);
    q.set('limit', '200');
    return request(`/field-requests?${q.toString()}`);
  },
  fieldRequestAnswer: (id, status, note) =>
    request(`/field-requests/${id}/answer`, { method: 'POST', body: { status, note: note || null } }),
  // Ask another organization for water or equipment, or the nearest Admins of an
  // agency for backup; `passesOn` is the on-scene request it answers.
  askOrganizations: ({ areaId, kind, amount, equipment, backupAgency, urgency, toOrganizationId, passesOn }) =>
    request('/field-requests', {
      method: 'POST',
      body: {
        area_id: areaId,
        kind,
        amount: amount || null,
        equipment: equipment || null,
        backup_agency: backupAgency || null,
        urgency,
        to_organization_id: toOrganizationId || null,
        passes_on: passesOn || null,
      },
    }),
  // What residents near a fire answered (v1.12.55): how many are safe, need
  // help or are not in the area, and the "Fire looks out?" votes of the last
  // ten minutes. Counts only: who asked for help is for the team going.
  rollCall: (incidentId) => request(`/incidents/${incidentId}/roll-call`),

  // The closest working water source to an incident, or null.
  nearestWater: (incidentId) => request(`/incidents/${incidentId}/nearest-water`),

  // An Admin's Coordinator accounts (A48, A49), managed like its Responders'
  // since v1.12.51. The sign-in address is made from the name
  // (obryan.fircor@replit.com); the link to set a password goes to their
  // personal email.
  adminCoordinators: () => request('/admin/coordinators'),
  createCoordinator: ({ firstName, lastName, personalEmail, title, mobile, organizationId }) =>
    request('/admin/coordinators', {
      method: 'POST',
      body: {
        first_name: firstName,
        last_name: lastName,
        personal_email: personalEmail,
        title: title || null,
        mobile: mobile || null,
        ...(organizationId ? { organization_id: organizationId } : {}),
      },
    }),
  coordinatorEmailPreview: ({ firstName, lastName, organizationId }) => {
    const q = new URLSearchParams({ first_name: firstName, last_name: lastName });
    if (organizationId) q.set('organization_id', organizationId);
    return request(`/admin/coordinators/email-preview?${q.toString()}`);
  },
  updateCoordinator: (id, changes) => request(`/admin/coordinators/${id}`, { method: 'PATCH', body: changes }),
  coordinatorPasswordLink: (id, personalEmail) => request(`/admin/coordinators/${id}/password-link`, {
    method: 'POST', body: personalEmail ? { personal_email: personalEmail } : {},
  }),
  deactivateCoordinator: (id) => request(`/admin/coordinators/${id}/deactivate`, { method: 'POST' }),
  reactivateCoordinator: (id) => request(`/admin/coordinators/${id}/reactivate`, { method: 'POST' }),

  // An Admin's responder accounts (v1.12.49): its own organization's, or
  // everyone's for the central hub and the system Admin. A password link
  // goes to the responder's own email; none passes through the console.
  adminResponders: () => request('/admin/responders'),
  createResponder: ({ firstName, lastName, personalEmail, title, mobile, organizationId }) =>
    request('/admin/responders', {
      method: 'POST',
      body: {
        first_name: firstName,
        last_name: lastName,
        personal_email: personalEmail,
        title: title || null,
        mobile: mobile || null,
        ...(organizationId ? { organization_id: organizationId } : {}),
      },
    }),
  responderEmailPreview: ({ firstName, lastName, organizationId }) => {
    const q = new URLSearchParams({ first_name: firstName, last_name: lastName });
    if (organizationId) q.set('organization_id', organizationId);
    return request(`/admin/responders/email-preview?${q.toString()}`);
  },
  updateResponder: (id, changes) => request(`/admin/responders/${id}`, { method: 'PATCH', body: changes }),
  responderPasswordLink: (id, personalEmail) => request(`/admin/responders/${id}/password-link`, {
    method: 'POST', body: personalEmail ? { personal_email: personalEmail } : {},
  }),
  deactivateResponder: (id) => request(`/admin/responders/${id}/deactivate`, { method: 'POST' }),
  reactivateResponder: (id) => request(`/admin/responders/${id}/reactivate`, { method: 'POST' }),

  // Every organization's Admins (v1.12.75): the central hub's and the system
  // Admin's. The sign-in address is made from the organization's, not the name.
  adminAdmins: () => request('/admin/admins'),
  createAdmin: ({ firstName, lastName, personalEmail, mobile, organizationId }) =>
    request('/admin/admins', {
      method: 'POST',
      body: {
        first_name: firstName,
        last_name: lastName,
        personal_email: personalEmail,
        mobile: mobile || null,
        organization_id: organizationId,
      },
    }),
  adminEmailPreview: ({ organizationId }) =>
    request(`/admin/admins/email-preview?organization_id=${encodeURIComponent(organizationId)}`),
  updateAdmin: (id, changes) => request(`/admin/admins/${id}`, { method: 'PATCH', body: changes }),
  adminPasswordLink: (id, personalEmail) => request(`/admin/admins/${id}/password-link`, {
    method: 'POST', body: personalEmail ? { personal_email: personalEmail } : {},
  }),
  deactivateAdmin: (id) => request(`/admin/admins/${id}/deactivate`, { method: 'POST' }),
  reactivateAdmin: (id) => request(`/admin/admins/${id}/reactivate`, { method: 'POST' }),

  // Areas that grew within range of each other, waiting for a dispatcher to
  // merge them or keep them apart (120 s; Keep separate is the default).
  pendingOverlaps: () => request('/areas/overlaps/pending'),
  overlapMerge: (id) => request(`/areas/overlaps/${id}/merge`, { method: 'POST' }),
  overlapKeepSeparate: (id) => request(`/areas/overlaps/${id}/keep-separate`, { method: 'POST' }),

  // Filed post-incident reports, newest first, a page at a time.
  postIncidentReportList: ({ limit = 50, offset = 0 } = {}) =>
    request(`/post-incident-reports?limit=${limit}&offset=${offset}`),

  // Affiliate organization directory (admin).
  organizations: () => request('/organizations'),
  // This Admin is away from the console, or back (v1.12.57): other Admins see
  // its organization greyed out. Nothing is blocked.
  setAvailability: (away) =>
    request('/organizations/mine/availability', { method: 'PUT', body: { away } }),
  // The city it stands in (v1.12.69): fires there alert it first. Its own
  // Admin's to say, and the central hub's for any.
  setOrganizationCity: (id, city) => request(`/organizations/${id}/city`, { method: 'PUT', body: { city } }),
  orgPersonnel: (id) => request(`/organizations/${id}/personnel`),
  orgEquipment: (id) => request(`/equipment?organization_id=${id}`),
  // An affiliate's standing (v1.12.28): suspend, revoke, restore, delete.
  affiliateSuspend: (id, reason, note) =>
    request(`/affiliates/organizations/${id}/suspend`, { method: 'POST', body: { reason, note: note || null } }),
  // The fires its crews are going to or at: what suspending it would leave.
  affiliateAtFires: (id) => request(`/affiliates/organizations/${id}/at-fires`),
  affiliateRevoke: (id, reason, note) =>
    request(`/affiliates/organizations/${id}/revoke`, { method: 'POST', body: { reason, note: note || null } }),
  affiliateRestore: (id, note) =>
    request(`/affiliates/organizations/${id}/restore`, { method: 'POST', body: { note: note || null } }),
  affiliateDelete: (id, reason, note, confirmName) =>
    request(`/affiliates/organizations/${id}/delete`, {
      method: 'POST',
      body: { reason, note: note || null, confirm_name: confirmName },
    }),

  // Map-layer management (admin create/update/delete; `path` e.g. 'risk-zones').
  mapLayerCreate: (path, body) => request(`/map/${path}`, { method: 'POST', body }),
  mapLayerUpdate: (path, id, body) =>
    request(`/map/${path}/${id}`, { method: 'PATCH', body }),
  mapLayerDelete: (path, id) => request(`/map/${path}/${id}`, { method: 'DELETE' }),
};

export { BASE };
