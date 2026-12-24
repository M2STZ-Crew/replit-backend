import { api } from '../api/client.js';

/* The production readers behind Requests (A40, A41) and Reports & CIAR
 * (A60 to A66). Both pages take their data through callbacks (documented at
 * the top of each page, so docs/console-ready.html can hand them empty and
 * failing readers); these supply them from endpoints the server already
 * serves an Admin. Every one is a read but addCorrection: nothing here sends,
 * accepts, executes, generates or regenerates.
 *
 * Module-level functions, so their identity is stable across renders. */

/* Requests: the alarm-escalation records. An Admin may read every one
 * (GET /alarm-requests); raising and deciding them happen on mobile. */
export async function readRequests({ status }) {
  return api.alarmRequests(status && status !== 'all' ? status : undefined);
}

/* Reports: filed Post-Incident Reports, newest first. The list endpoint
 * returns a plain page, so one extra row tells whether another page exists. */
export async function readReports({ areaId, offset, pageSize }) {
  const rows = areaId
    ? await api.postIncidentReports(areaId)
    : await api.postIncidentReportList({ limit: pageSize + 1, offset });
  const list = Array.isArray(rows) ? rows : [];
  if (areaId) {
    return { items: list.slice(offset, offset + pageSize), hasMore: list.length > offset + pageSize };
  }
  return { items: list.slice(0, pageSize), hasMore: list.length > pageSize };
}

export async function readIncidentReports({ areaId }) {
  const rows = await api.postIncidentReports(areaId);
  return Array.isArray(rows) ? rows : [];
}

/* An incident's CIAR, or where it stands while there is none (v1.12.57). */
export function readCiar({ areaId }) {
  return api.ciar(areaId);
}

/* Everything on record about one incident, newest first. */
export async function readAuditTrail({ areaId }) {
  const rows = await api.auditLogs({ areaId, limit: 500 });
  return Array.isArray(rows) ? rows : [];
}

/* The incidents a correction can be about, once each: the ones with a
 * Post-Incident Report this Admin may read, the latest report first. */
export async function readReportedIncidents() {
  const rows = await api.postIncidentReportList({ limit: 200 });
  const byArea = new Map();
  for (const r of Array.isArray(rows) ? rows : []) {
    if (byArea.has(r.area_id)) continue;
    byArea.set(r.area_id, { areaId: r.area_id, reference: r.reference, designation: r.area_designation });
  }
  return [...byArea.values()];
}

/* A correction, on record beside the CIAR, which it does not change. */
export function addCorrection({ areaId, field, value, reason }) {
  return api.addCorrection(areaId, { field, value, reason });
}

export function downloadIncidentPdf({ areaId, designation }) {
  return api.incidentReportPdf(areaId, designation);
}
