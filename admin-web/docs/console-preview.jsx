import React from 'react';
import { createRoot } from 'react-dom/client';

import { BASE } from '../src/api/client.js';
import { AuthContext } from '../src/auth.jsx';
import { StartupError, StartupLoading } from '../src/components/StartupScreen.jsx';
import { LanguageProvider, t } from '../src/i18n/i18n.jsx';
import Dashboard from '../src/pages/Dashboard.jsx';
import { applyTheme, initTheme } from '../src/theme.js';
// A fictional incident's CIAR, built by the server's own code
// (app/services/ciar_parts.py).
import CIAR from './ciar-sample.json';
// The same stylesheets, in the same order, as src/main.jsx.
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

/* DEVELOPMENT PREVIEW ONLY — the whole console, signed in as a fictional
 * Admin, on fictional data. Every request the console makes to the API base
 * is answered here in memory; nothing reaches a server, the stored session is
 * never read or written, and a "delete" only removes the row from this page.
 * Open http://localhost:5173/docs/console-preview.html on the Vite dev server.
 * Not part of the production build (vite builds index.html only).
 *
 * ?as= picks which organisation's Admin is signed in (A00 permission
 * variants): central (the default), police, medical, barangay,
 * fire_volunteer, bfp, or system. ?away=11,13 says whose Admins are away from
 * the console, by the number in ORGS below. ?ciar= says where the CIAR of the
 * latest report stands: ready, corrected, writing, failed, waiting, nokey. */

if (import.meta.env.DEV) {
  const at = (minutesAgo) => new Date(Date.now() - minutesAgo * 60000).toISOString();
  const id = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`;
  // One evening's fire, at the times its CIAR keeps (docs/ciar-sample.json).
  const night = (time) => `2026-11-28T${time}+08:00`;
  // Where that CIAR stands: ready, corrected (A66), writing, failed, waiting,
  // nokey, or error when it can't be read.
  const ciarMode = new URLSearchParams(window.location.search).get('ciar') || 'ready';

  const incident = (n, designation, status, minutes, extra = {}) => ({
    id: id(100 + n),
    designation,
    status,
    centroid_lat: 14.5378 + n * 0.0021,
    centroid_lng: 121.0014 - n * 0.0017,
    report_count: 2 + n,
    confidence_score: 0.38 + n * 0.08,
    confidence_band: n > 2 ? 'high' : n > 0 ? 'medium' : 'low',
    alarm_level: null,
    active_dispatch_count: status === 'en_route' || status === 'arrived' ? 1 : 0,
    reported_at: at(minutes),
    updated_at: at(Math.max(0, minutes - 2)),
    requested_agencies: n % 2 ? ['fire_volunteer', 'medical'] : ['fire_volunteer'],
    routed_agencies: ['fire_volunteer'],
    accepted_agencies: status === 'reported' ? [] : ['fire_volunteer'],
    route_count: 1,
    ...extra,
  });

  // A drawn stand-in for an uploaded photo; no real document is shown.
  const placeholder = (label) => `data:image/svg+xml,${encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="480" height="300"><rect width="480" height="300" rx="16" fill="#2a2a2a"/><text x="240" y="160" fill="#a1a1a1" font-family="sans-serif" font-size="22" text-anchor="middle">${label}</text></svg>`,
  )}`;

  // Which Admin is signed in, as the server would describe it on /auth/me.
  const EVERY = ['incidents.acknowledge', 'incidents.overlaps', 'water.delete', 'accounts.coordinators'];
  const ORGS = {
    central: { id: id(10), name: 'Example Barangay Hub', agency: 'barangay', hub: true },
    barangay: { id: id(15), name: 'Example Barangay Office', agency: 'barangay' },
    fire_volunteer: { id: id(11), name: 'Example Fire Volunteers', agency: 'fire_volunteer' },
    bfp: { id: id(13), name: 'Example BFP Station', agency: 'bfp' },
    police: { id: id(12), name: 'Example Police Station', agency: 'police' },
    medical: { id: id(14), name: 'Example Medical Team', agency: 'medical' },
  };
  const as = new URLSearchParams(window.location.search).get('as') || 'central';
  const signedIn = ORGS[as] ?? null;
  const consoleFor = () => {
    if (!signedIn) {
      return {
        variant: 'system', scope: 'system', organization: null, act_agencies: null,
        permissions: [...EVERY, 'incidents.coordinate', 'affiliates.review', 'verifications.review',
          'map.manage', 'accounts.any', 'organizations.all', 'records.all'],
      };
    }
    const fire = ['fire_volunteer', 'bfp'].includes(signedIn.agency);
    return {
      variant: signedIn.hub ? 'central' : signedIn.agency,
      scope: signedIn.hub ? 'central' : 'organization',
      organization: { id: signedIn.id, name: signedIn.name, agency_type: signedIn.agency, is_central_hub: Boolean(signedIn.hub) },
      // The central hub acts on every incident, as the server says (None).
      act_agencies: signedIn.hub ? null : fire ? ['fire_volunteer', 'bfp'] : [signedIn.agency],
      permissions: [
        ...EVERY,
        // The server lets the central hub ask BFP for an alarm too (access.py).
        ...(signedIn.agency === 'fire_volunteer' || signedIn.hub ? ['alarm.request'] : []),
        ...(signedIn.agency === 'bfp' ? ['alarm.decide'] : []),
        ...(fire || signedIn.hub ? ['map.manage'] : []),
        ...(signedIn.hub ? ['affiliates.review', 'verifications.review', 'strikes.review', 'organizations.all'] : []),
      ],
    };
  };

  // Requests for help (v1.12.57): asked on scene of the asker's own Admins,
  // or, with `to`, by one organization of another. Fictional.
  const YESTERDAY = 60 * 26;
  const orgOf = (n) => Object.values(ORGS).find((o) => o.id === id(n));
  const away = new Set((new URLSearchParams(window.location.search).get('away') || '').split(',').filter(Boolean).map((n) => id(Number(n))));
  const help = (n, minutes, from, to, area, asked, extra = {}) => ({
    id: id(n),
    area_id: id(100 + area.n),
    area_designation: area.name,
    place_line: `${area.name}, Example Barangay 9 Zone 1, Example City`,
    area_status: area.status,
    fire_type: area.fire ?? null,
    fire_subtype: area.fire ? 'residential' : null,
    is_practice: false,
    amount: null,
    equipment: null,
    backup_agency: null,
    urgency: 'medium',
    status: 'sent',
    requested_by: to ? id(41) : id(22),
    requested_by_name: to ? 'Sample Admin' : 'Capt. Example',
    requested_by_role: to ? 'admin' : 'sub_admin',
    on_scene_since: to ? null : at(minutes + 5),
    organization_id: id(from),
    organization_name: orgOf(from).name,
    organization_agency: orgOf(from).agency,
    to_organization_id: to ? id(to) : null,
    to_organization_name: to ? orgOf(to).name : null,
    to_organization_agency: to ? orgOf(to).agency : null,
    passes_on: null,
    on_behalf_of_name: null,
    passed_on: [],
    answered_by: null,
    answered_by_name: null,
    answered_at: null,
    answer_note: null,
    created_at: at(minutes),
    ...asked,
    ...extra,
  });
  const AREA_3 = { n: 2, name: 'Example Area 3', status: 'en_route' };
  const AREA_4 = { n: 3, name: 'Example Area 4.1', status: 'arrived', fire: 'structural' };
  const OLD_AREA = { n: 9, name: 'Example Area 9', status: 'closed', fire: 'structural' };

  const fixtures = {
    me: {
      id: id(1),
      email: 'example.admin@example.test',
      full_name: 'Example Admin',
      role: 'admin',
      agency_type: null,
      primary_org_id: signedIn?.id ?? null,
      console: consoleFor(),
    },
    incidents: [
      incident(0, 'Example Area 1.2', 'reported', 3, { requested_agencies: ['fire_volunteer', 'police'] }),
      incident(1, 'Example Area 2.1', 'verified', 14, { accepted_organization_ids: [id(11)] }),
      incident(2, 'Example Area 3', 'en_route', 26, { requested_agencies: ['fire_volunteer', 'police', 'barangay'], accepted_agencies: ['fire_volunteer'], accepted_organization_ids: [id(11)] }),
      // Its approved 1st-alarm request below raised the alarm (A26).
      incident(3, 'Example Area 4.1', 'arrived', 41, { requested_agencies: ['bfp', 'medical'], accepted_agencies: ['bfp', 'medical'], accepted_organization_ids: [id(13), id(14)], alarm_level: 'first_alarm', alarm_level_set_at: at(30), alarm_level_set_by_org: 'Example BFP Station', alarm_level_set_by_name: 'Example Inspector', fire_type: 'structural', fire_subtype: 'residential', fire_type_org_name: 'Example BFP Station', fire_type_at: at(39) }),
      incident(4, 'Example Area 1.3', 'reported', 1, { centroid_lat: 14.5384, centroid_lng: 121.0021, requested_agencies: ['medical'] }),
    ],
    // Past incidents: opened by id only (?open=5), never listed (A28).
    past: [
      incident(5, 'Example Area 6', 'rejected', 220, { report_count: 3, requested_agencies: ['fire_volunteer', 'barangay'], rejected_at: at(160), rejection_reason: 'Fictional example: no fire found on scene; smoke was from a cooking fire.' }),
      // Fire out (?open=6, 7, 8): only the CIAR is left; two teams' reports are
      // still to come; none is in yet.
      incident(8, 'Example Area 8', 'post_incident_report', 180, { confidence_score: 0.82, resolved_at: at(140), has_post_incident_report: true, ciar_pending: true, pir_teams_expected: 1, pir_teams_filed: 1, pir_waiting_on: [], accepted_organization_ids: [id(11)] }),
      incident(9, 'Example Area 9', 'post_incident_report', 180, { confidence_score: 0.82, resolved_at: at(140), has_post_incident_report: true, pir_teams_expected: 3, pir_teams_filed: 1, pir_waiting_on: ['Example BFP Station', 'Example Medical Team'], accepted_agencies: ['fire_volunteer', 'bfp', 'medical'], accepted_organization_ids: [id(11), id(13), id(14)] }),
      incident(10, 'Example Area 10', 'post_incident_report', 120, { confidence_score: 0.82, resolved_at: at(40), has_post_incident_report: false, pir_teams_expected: 1, pir_teams_filed: 0, pir_waiting_on: ['Example Fire Volunteers'], accepted_organization_ids: [id(11)] }),
    ],
    organizations: [
      { id: id(10), name: 'Example Barangay Hub', agency_type: 'barangay', is_active: true, is_central_hub: true, personnel_count: 4, equipment_count: 1, address: 'Example Street, Sample Barangay', contact_email: 'hub@example.test', contact_phone: null, created_at: at(60 * 24 * 40) },
      { id: id(11), name: 'Example Fire Volunteers', agency_type: 'fire_volunteer', is_active: true, personnel_count: 9, equipment_count: 3 },
      { id: id(12), name: 'Example Police Station', agency_type: 'police', is_active: true, personnel_count: 3, equipment_count: 0, address: 'Sample Avenue, Example City', contact_email: 'police@example.test', contact_phone: null, created_at: at(60 * 24 * 30) },
      { id: id(13), name: 'Example BFP Station', agency_type: 'bfp', is_active: true, personnel_count: 2, equipment_count: 1 },
      { id: id(14), name: 'Example Medical Team', agency_type: 'medical', is_active: true, personnel_count: 2, equipment_count: 0 },
      { id: id(15), name: 'Example Barangay Office', agency_type: 'barangay', is_active: true, personnel_count: 1, equipment_count: 0 },
    ],
    // One of each status (v1.12.60), and one whose check is too old to count.
    hydrants: [
      { id: id(200), code: 'EX-074', latitude: 14.538, longitude: 121.0, address: 'Example Avenue corner Sample Street', verified: true, ground_truth_status: 'operational', ground_truth_at: at(180), checked_by_org: 'Example Fire Volunteers', effective_status: 'operational' },
      { id: id(201), code: 'EX-091', latitude: 14.541, longitude: 121.004, address: 'Sample Road', verified: true, ground_truth_status: 'non_operational', ground_truth_at: at(4000), ground_truth_notes: 'Fictional example: no water, the valve is stuck.', checked_by_org: 'Example BFP Station', effective_status: 'non_operational' },
      { id: id(202), code: 'EX-102', latitude: 14.5368, longitude: 121.0035, address: 'Example Lane', verified: false, ground_truth_status: null, ground_truth_at: null, effective_status: 'unknown' },
      { id: id(203), code: 'EX-110', latitude: 14.5421, longitude: 121.0007, address: 'Sample Alley', verified: false, ground_truth_status: 'operational', ground_truth_at: at(60 * 24 * 200), checked_by_org: 'Example BFP Station', effective_status: 'unknown' },
    ].map((h) => ({ bfp_status: 'unknown', source: 'manual', is_active: true, created_at: at(9000), updated_at: at(4000), ...h })),
    water: [
      { id: id(210), name: 'Example Creek', water_type: 'Creek', latitude: 14.535, longitude: 121.006, is_accessible: true, created_at: at(9000), updated_at: at(2000) },
    ],
    cisterns: [
      { id: id(215), name: 'Example court cistern', code: 'EX-C1', latitude: 14.5394, longitude: 121.0021, capacity_liters: 40000, address: null, description: null, verified: true, ground_truth_at: at(900), checked_by_org: 'Example Fire Volunteers', status: 'operational', is_active: true, created_at: at(9000), updated_at: at(900) },
    ],
    // Two evacuation sites, one of them an open court.
    shelters: [
      { id: id(216), name: 'Example covered court', latitude: 14.5361, longitude: 121.0008, capacity: 120, address: 'Example Street', contact_info: null, city: 'Example City', has_roof: true, is_active: true, created_at: at(9000), updated_at: at(9000) },
      { id: id(217), name: 'Basketball court', latitude: 14.5389, longitude: 121.0056, capacity: null, address: 'Sample Street', contact_info: null, city: 'Example City', has_roof: false, is_active: true, created_at: at(9000), updated_at: at(9000) },
    ],
    facilities: [
      { id: id(218), kind: 'fire_station', name: 'Example Fire Station', latitude: 14.5411, longitude: 120.9982, address: 'Example Avenue', city: 'Example City' },
      { id: id(219), kind: 'police_station', name: 'Example Police Station', latitude: 14.5347, longitude: 120.9995, address: 'Sample Road', city: 'Example City' },
      { id: id(222), kind: 'hospital', name: 'Example General Hospital', latitude: 14.5375, longitude: 121.0082, address: null, city: 'Example City' },
    ].map((f) => ({ is_active: true, created_at: at(9000), updated_at: at(9000), ...f })),
    // Three square barangays: one at high fire risk from research, one by the
    // estimate, one neither.
    barangays: [
      { pcode: 'PH-EX-1', name: 'Barangay 901', kind: 'numbered', zone: 91, city: 'Example City', lat: 14.538, lng: 120.9985, fire_risk: { level: 'High', estimate: false, label: 'High fire-risk zone (research-based)' } },
      { pcode: 'PH-EX-2', name: 'Barangay 902', kind: 'numbered', zone: 91, city: 'Example City', lat: 14.538, lng: 121.0035, fire_risk: { level: 'High', estimate: true, label: 'High fire risk (estimate, not from BFP)' } },
      { pcode: 'PH-EX-3', name: 'Barangay 903', kind: 'numbered', zone: 91, city: 'Example City', lat: 14.538, lng: 121.0085, fire_risk: null },
    ].map(({ lat, lng, ...b }) => ({
      ...b,
      area_geojson: JSON.stringify({ type: 'Polygon', coordinates: [[[lng - 0.0025, lat - 0.004], [lng + 0.0025, lat - 0.004], [lng + 0.0025, lat + 0.004], [lng - 0.0025, lat + 0.004], [lng - 0.0025, lat - 0.004]]] }),
    })),
    // Fictional risk zones, each with the circle its Admin set.
    riskZones: [
      { id: id(220), barangay: 'Example 76', name: 'Example market row', risk_level: 'high', description: null, centroid_lat: 14.5352, centroid_lng: 121.0031, radius_m: 180, area_geojson: null, created_at: at(9000), updated_at: at(900) },
      { id: id(221), barangay: 'Example 75', name: null, risk_level: 'medium', description: null, centroid_lat: 14.5402, centroid_lng: 121.0058, radius_m: 120, area_geojson: null, created_at: at(9000), updated_at: at(9000) },
    ],
    // Fictional units on the way to Example Area 3 (two trucks 50 m apart, so
    // they share one marker until zoomed in) and one at Example Area 4.1 whose
    // phone stopped sending five minutes ago (drawn dimmed).
    dispatches: {
      [id(102)]: [
        { id: id(950), area_id: id(102), responder_id: id(70), responder_name: 'Example Driver', organization_id: id(11), dispatch_type: 'self_select', status: 'active', dispatched_at: at(20), vehicle_name: 'Example Engine 1' },
        { id: id(951), area_id: id(102), responder_id: id(71), responder_name: 'Example Nozzleman', organization_id: id(11), dispatch_type: 'self_select', status: 'active', dispatched_at: at(19), vehicle_name: 'Example Engine 1' },
        { id: id(952), area_id: id(102), responder_id: id(72), responder_name: 'Example Medic', organization_id: id(11), dispatch_type: 'self_select', status: 'active', dispatched_at: at(18), vehicle_name: 'Example Rescue 2' },
      ],
      [id(103)]: [
        { id: id(953), area_id: id(103), responder_id: id(73), responder_name: 'Example Pump Operator', organization_id: id(13), dispatch_type: 'self_select', status: 'active', dispatched_at: at(40), arrived_at: at(34), vehicle_name: 'Example Engine 3' },
        { id: id(954), area_id: id(103), responder_id: id(74), responder_name: 'Example Rescuer', organization_id: id(11), dispatch_type: 'self_select', status: 'active', dispatched_at: at(12), vehicle_name: 'Example Rescue 5' },
      ],
    },
    fixes: {
      [id(102)]: [
        { responder_id: id(70), lat: 14.5401, lng: 120.9992, captured_at: at(0.1), created_at: at(0.1) },
        { responder_id: id(71), lat: 14.54005, lng: 120.99925, captured_at: at(0.3), created_at: at(0.3) },
        { responder_id: id(72), lat: 14.5405, lng: 120.9995, captured_at: at(0.2), created_at: at(0.2) },
      ],
      [id(103)]: [
        { responder_id: id(73), lat: 14.5439, lng: 120.9966, captured_at: at(5), created_at: at(5) },
      ],
    },
    alarmRequests: [
      { id: id(300), area_id: id(102), area_designation: 'Example Area 3', requested_by: id(2), requested_by_name: 'Example Captain', requested_by_organization_id: id(11), requested_alarm_level: 'second_alarm', justification: 'Fictional example: fire spreading to the next roof.', status: 'pending', created_at: at(20), updated_at: at(20) },
      { id: id(301), area_id: id(103), area_designation: 'Example Area 4.1', requested_by: id(3), requested_by_name: 'Example Lieutenant', requested_alarm_level: 'first_alarm', justification: null, status: 'approved', reviewed_by: id(4), reviewed_at: at(30), executed_at: at(30), review_notes: null, created_at: at(36), updated_at: at(30) },
      { id: id(302), area_id: id(109), area_designation: 'Example Area 9', requested_by: id(3), requested_by_name: 'Example Lieutenant', requested_alarm_level: 'third_alarm', justification: 'Fictional example: wind picking up.', status: 'rejected', reviewed_by: id(4), reviewed_at: at(1500), review_notes: 'Fictional example: contained at 1st alarm.', created_at: at(1510), updated_at: at(1500) },
    ],
    fieldRequests: [
      // Waiting for the Fire Volunteers' Admin.
      help(400, 6, 11, null, AREA_4, { kind: 'water', amount: '2,000 litres', urgency: 'high' }),
      help(401, 9, 10, 11, AREA_3, { kind: 'backup', backup_agency: 'fire_volunteer' }),
      // Passed on to BFP, which accepted it.
      help(402, 24, 11, null, AREA_4, { kind: 'water', amount: '3,000 L', urgency: 'high' }, {
        status: 'acknowledged', answered_by: id(1), answered_by_name: 'Example Admin', answered_at: at(22),
        passed_on: [{ id: id(403), organization_id: id(13), organization_name: 'Example BFP Station', status: 'accepted', answer_note: 'water tender dispatched', answered_at: at(20), created_at: at(22) }],
      }),
      help(403, 22, 11, 13, AREA_4, { kind: 'water', amount: '3,000 L', urgency: 'high' }, {
        passes_on: id(402), on_behalf_of_name: 'Capt. Example', status: 'accepted', answered_by: id(42), answered_by_name: 'Sample Inspector', answered_at: at(20), answer_note: 'water tender dispatched',
      }),
      help(404, 16, 11, 14, AREA_4, { kind: 'backup', backup_agency: 'medical' }),
      // Answered yesterday, in and out.
      help(405, YESTERDAY, 13, 11, AREA_3, { kind: 'equipment', equipment: 'Extension ladder', urgency: 'low' }, {
        status: 'accepted', answered_by: id(1), answered_by_name: 'Example Admin', answered_at: at(YESTERDAY - 4), answer_note: 'on Example Engine 1',
      }),
      help(406, YESTERDAY + 30, 13, 11, AREA_3, { kind: 'water', amount: '1,500 litres' }, {
        status: 'declined', answered_by: id(1), answered_by_name: 'Example Admin', answered_at: at(YESTERDAY + 21), answer_note: null,
      }),
      help(407, YESTERDAY + 50, 11, 10, AREA_3, { kind: 'equipment', equipment: 'Foam', urgency: 'low' }, {
        status: 'declined', answered_by: id(43), answered_by_name: 'Sample Hub Admin', answered_at: at(YESTERDAY + 42), answer_note: 'our last drum was used today',
      }),
      // Nobody answered before the fire was closed.
      help(408, YESTERDAY * 3, 11, null, OLD_AREA, { kind: 'equipment', equipment: 'Two breathing sets and spare cylinders for the second team', urgency: 'medium' }),
      help(409, YESTERDAY * 4, 11, null, OLD_AREA, { kind: 'water', amount: '500 gallons', urgency: 'low' }, {
        status: 'done', answered_by: id(1), answered_by_name: 'Example Admin', answered_at: at(YESTERDAY * 4 - 12),
      }),
    ],
    personnel: {
      [id(10)]: [
        { id: id(20), full_name: 'Example Coordinator', role: 'sub_admin', agency_type: 'barangay', verified_percent: 100, badge: 'green_check' },
        { id: id(21), full_name: 'Sample Responder', role: 'response_team', agency_type: 'barangay', verified_percent: 60, badge: 'light_green', email: 'sample.responder@example.test', title: 'Tanod', is_active: true, created_at: at(60 * 24 * 3), created_by_name: 'Example Coordinator' },
      ],
      [id(11)]: [
        { id: id(22), full_name: 'Example Captain', role: 'sub_admin', agency_type: 'fire_volunteer', verified_percent: 85, badge: 'green' },
        { id: id(23), full_name: 'Example Lieutenant', role: 'response_team', agency_type: 'fire_volunteer', verified_percent: 40, badge: 'yellow' },
      ],
      [id(12)]: [
        { id: id(1), full_name: 'Example Admin', role: 'admin', agency_type: null, email: 'example.admin@example.test', is_active: true, created_at: at(60 * 24 * 30) },
        { id: id(24), full_name: 'Example Desk Officer', role: 'sub_admin', agency_type: 'police', email: 'desk.officer@example.test', title: 'Desk officer', is_active: true, created_at: at(60 * 24 * 12), created_by_name: 'Example Admin' },
        { id: id(25), full_name: 'Sample Patrol Lead', role: 'sub_admin', agency_type: 'police', email: 'patrol.lead@example.test', title: 'Patrol lead', is_active: false, created_at: at(60 * 24 * 20), created_by_name: 'Example Admin', deactivated_at: at(60 * 24 * 2) },
        { id: id(26), full_name: 'Example Patrol Officer', role: 'response_team', agency_type: 'police', email: 'patrol.officer@example.test', is_active: true, created_at: at(60 * 24 * 10), created_by_name: 'Example Desk Officer' },
      ],
    },
    equipment: [
      { id: id(30), organization_id: id(10), name: 'Example Rescue Van', category: 'vehicle', capacity_liters: null, status: 'available' },
      { id: id(31), organization_id: id(10), name: 'Example Water Tank', category: 'tanker', capacity_liters: 2000, status: 'in_use' },
    ],
    // The first has the scene profile v1.12.57 asks for; the second was sent
    // before it.
    reports: [
      { id: id(700), area_id: id(105), area_designation: 'Near Example Street', reference: 'IR-2026-00142', place_line: 'Near Example Street, Barangay 000 Zone 0, Example City', area_status: ciarMode === 'corrected' || ciarMode === 'ready' ? 'closed' : 'post_incident_report', fire_type: 'structural', fire_subtype: 'residential', resolved_at: night('22:11:02'), incident_at: night('21:38:00'), fire_out_at: night('22:11:00'), filed_by: id(22), filed_by_name: 'Example Captain', filed_by_role: 'sub_admin', filed_by_agency: 'fire_volunteer', organization_id: id(11), organization_name: 'Example Fire Volunteers', units: [{ name: 'Example Tanker 1', type: 'Tanker' }], truck_label: 'Example Tanker 1', truck_type: 'Tanker', driver_name: 'Example Driver', roster: [{ name: 'Example Driver' }, { name: 'Example Lieutenant' }], equipment_taken: ['2 hoses', '1 nozzle'], smoke_colours: ['grey_white'], scene_signs: ['electrical_arcing'], water_used: [{ source_type: 'hydrant', name: 'EX-074', worked: true }, { source_type: 'hydrant', name: 'EX-091', worked: false }], backup_arrived: [{ name: 'Example BFP Station', agency: 'bfp', units: 2 }, { name: 'Example Medical Team', agency: 'medical', units: 1 }], notes: CIAR.parts[1].rows.find((r) => r.label === 'Narrative').text, false_alarm: false, submitted_at: night('22:24:08') },
      { id: id(701), area_id: id(106), area_designation: 'Example Area 6', reference: 'IR-2026-00141', place_line: null, area_status: 'closed', fire_type: null, fire_subtype: null, resolved_at: at(1500), incident_at: at(1520), fire_out_at: null, filed_by: id(22), filed_by_name: 'Example Captain', filed_by_role: 'sub_admin', filed_by_agency: 'fire_volunteer', organization_id: id(11), organization_name: 'Example Fire Volunteers', units: [], truck_label: 'Example Tanker', truck_type: 'Tanker', driver_name: 'Example Driver', roster: [], equipment_taken: [], smoke_colours: [], scene_signs: [], water_used: [], backup_arrived: [], notes: null, false_alarm: true, false_alarm_note: 'Fictional example: smoke from a grill, no fire.', submitted_at: at(1490) },
    ],
    corrections: ciarMode === 'corrected' ? [
      { id: id(720), at: night('22:31:05'), by_name: 'Example Admin', by_role: 'admin', organization: 'Example Fire Volunteers', field: 'fire_type', label: 'Fire type', was: 'Structural — Residential', now: 'Structural — Commercial', reason: 'Fictional example: the captain confirmed the ground floor is a store, not a home.' },
    ] : [],
    verifications: [
      { id: id(600), user_id: id(60), email: 'citizen@example.test', full_name: 'Example Citizen', type: 'national_id', status: 'manual_review', provider: 'manual', submitted_at: at(130), id_image_url: placeholder('Example ID card'), selfie_image_url: placeholder('Example selfie'), qr_image_url: placeholder('Example QR code'), qr_download_url: placeholder('Example QR code') },
    ],
    affiliates: [
      { id: id(400), organization_name: 'Example Rescue Brigade', agency_type: 'fire_volunteer', status: 'pending', contact_name: 'Example Contact', contact_email: 'brigade@example.test', contact_phone: '0900 000 0000', address: 'Sample Street corner Example Avenue', details: { roster: [{ full_name: 'Example Member' }, { full_name: 'Sample Member' }], equipment: [], sec_certificate_name: null }, created_at: at(600), updated_at: at(600) },
      { id: id(401), organization_name: 'Example Fire Volunteers', agency_type: 'fire_volunteer', status: 'approved', organization_id: id(11), contact_name: 'Example Captain', contact_email: 'captain@example.test', reviewed_at: at(60 * 24 * 9), created_at: at(60 * 24 * 10), updated_at: at(60 * 24 * 9) },
    ],
    audit: [
      { id: id(800), actor_user_id: id(1), actor_role: 'admin', actor_agency: null, action: 'incident.accept', entity_type: 'area', entity_id: id(101), area_id: id(101), area_designation: 'Example Area 2.1', metadata: {}, created_at: at(12) },
      { id: id(802), actor_user_id: null, actor_role: null, actor_agency: null, action: 'area.merge', entity_type: 'area', entity_id: id(107), area_id: id(107), area_designation: 'Example Area 7', metadata: { merged_designation: 'Example Area 7.1' }, created_at: at(1600) },
      { id: id(803), actor_user_id: id(1), actor_role: 'admin', actor_agency: 'fire_volunteer', actor_name: 'Example Admin', actor_organization: 'Example Fire Volunteers', action: 'user.coordinator_updated', entity_type: 'user', entity_id: id(22), area_id: null, metadata: { coordinator: 'Example Captain', changed: ['title', 'mobile'] }, created_at: at(700) },
      // About no incident: a map place, an ID, and what a clean-up wrote.
      ...['map_layer.create', 'map_layer.delete', 'kyc.approve', 'kyc.reject', 'incidents.old_fires_made_practice'].map((action, i) => ({
        id: id(810 + i), actor_user_id: id(1), actor_role: 'admin', actor_agency: 'fire_volunteer', actor_name: 'Example Admin', actor_organization: 'Example Fire Volunteers',
        action, entity_type: action.startsWith('kyc') ? 'user_verification' : 'map_layer', entity_id: id(990 + i), area_id: null, area_designation: null, metadata: {}, created_at: at(60 * 30 + i),
      })),
      ...[
        ['21:41:12', 'incident.verify', {}, {}],
        ['21:43:30', 'incident.en_route', {}, {}],
        ['21:49:40', 'incident.arrived', { detected: 'gps', distance_m: 18.4, radius_m: 50 }, {}],
        ['21:50:44', 'incident.fire_type', {}, { fire_type: 'structural', fire_subtype: 'residential' }],
        ['21:54:12', 'field_request.create', { kind: 'water', amount: '2,000 L', urgency: 'high', to_organization: 'Example BFP Station' }, {}],
        ['21:56:20', 'field_request.answer', { kind: 'water', before: 'sent', after: 'accepted', note: 'Fictional example: tender on the way' }, {}, 'bfp'],
        ['21:58:30', 'alarm.raise', { notes: 'Fictional example: strong wind' }, { alarm_level: 'second_alarm' }, 'bfp'],
        ['22:01:10', 'water_reading.create', { source_type: 'hydrant', worked: true }, {}],
        ['22:01:10', 'hydrant.override', { notes: null }, { ground_truth_status: 'operational' }],
        ['22:02:30', 'incident.under_control', {}, {}],
        ['22:11:02', 'incident.resolve', {}, {}],
        ['22:24:08', 'incident.post_incident_report', {}, { units: ['Example Tanker 1'], false_alarm: false, roster_count: 2 }],
        ...(ciarMode === 'ready' || ciarMode === 'corrected'
          ? [['22:26:40', 'incident.ciar_locked', { reference: 'IR-2026-00142', designation: 'Near Example Street', closed_the_incident: true }, {}, 'system']]
          : []),
        ...(ciarMode === 'corrected'
          ? [['22:31:05', 'incident.correction', { field: 'fire_type', label: 'Fire type', was: 'Structural — Residential', now: 'Structural — Commercial', reason: 'Fictional example: the captain confirmed the ground floor is a store, not a home.', reference: 'IR-2026-00142', designation: 'Near Example Street' }, {}, 'admin']]
          : []),
      ].map(([time, action, metadata, after, who = 'captain'], i) => ({
        id: id(820 + i), created_at: night(time), action, metadata, after_state: after, before_state: {},
        area_id: id(105), area_designation: 'Near Example Street', area_reference: 'IR-2026-00142', entity_type: 'area', entity_id: id(105),
        ...({
          captain: { actor_user_id: id(22), actor_role: 'sub_admin', actor_agency: 'fire_volunteer', actor_name: 'Example Captain', actor_organization: 'Example Fire Volunteers' },
          admin: { actor_user_id: id(1), actor_role: 'admin', actor_agency: 'fire_volunteer', actor_name: 'Example Admin', actor_organization: 'Example Fire Volunteers' },
          bfp: { actor_user_id: id(32), actor_role: 'admin', actor_agency: 'bfp', actor_name: 'Sample Inspector', actor_organization: 'Example BFP Station' },
          system: { actor_user_id: null, actor_role: null, actor_agency: null, actor_name: null, actor_organization: null },
        }[who]),
      })),
    ],
    overlaps: [
      { id: id(500), area_a_id: id(100), area_b_id: id(104), area_a_designation: 'Example Area 1.2', area_b_designation: 'Example Area 1.3', distance_m: 82, expires_at: new Date(Date.now() + 110000).toISOString(), created_at: at(0) },
    ],
  };

  const json = (body, status = 200) => new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });

  // The reports filed on one incident. An incident that only says it has one
  // gets the first report's, under its own name.
  const filedOn = (areaId) => {
    const filed = fixtures.reports.filter((r) => r.area_id === areaId);
    const about = fixtures.past.find((i) => i.id === areaId && i.has_post_incident_report);
    return filed.length || !about ? filed : [{
      ...fixtures.reports[0], id: id(702), area_id: about.id, area_designation: about.designation, area_status: about.status, place_line: null,
    }];
  };

  // Which fixture each map layer lives in.
  const MAP_LAYERS = {
    hydrants: 'hydrants',
    'bodies-of-water': 'water',
    'underground-cisterns': 'cisterns',
    'risk-zones': 'riskZones',
    'evacuation-sites': 'shelters',
    facilities: 'facilities',
  };

  /* The Dashboard's statistics (ADM-20 to 20j): ADM-20's 18 fires in the 30
   * days to 28 Nov 2026, repeated back for 90 days and doubled for all
   * incidents. ?stats=empty, error or loading shows ADM-20j, 20h or 20g;
   * ?stats=stale fails every load from 5 s after the first (ADM-20i, at the
   * next minute's refresh; React's development double mount loads twice);
   * ?stats=records has no earlier period to compare (records too new). */
  const statsMode = new URLSearchParams(window.location.search).get('stats');
  /* ADM-12: ?first is a new organization's Admin at its first sign-in: no
   * incidents yet, and records that start today, 28 Nov. */
  const first = new URLSearchParams(window.location.search).has('first');
  if (first) { fixtures.incidents = []; fixtures.past = []; }
  let statsFirstAt = null;
  const statistics = (days, scope) => {
    const last = Date.parse('2026-11-28T00:00:00Z');
    const dayBack = (back) => new Date(last - back * 864e5).toISOString().slice(0, 10);
    // Oct 30 to Nov 28.
    const thirty = [1, 0, 1, 0, 0, 0, 1, 2, 0, 1, 0, 1, 1, 0, 1, 0, 1, 0, 0, 1, 0, 3, 0, 1, 1, 0, 0, 0, 1, 1];
    const empty = statsMode === 'empty' || first;
    const per_day = Array.from({ length: days }, (_, i) => {
      const back = days - 1 - i;
      const count = thirty[(((29 - back) % 30) + 30) % 30] * (scope === 'all' ? 2 : 1);
      return { day: dayBack(back), count: empty ? 0 : count };
    });
    const total = per_day.reduce((n, d) => n + d.count, 0);
    const part = (n) => Math.round((n * total) / 18);
    const comparable = statsMode !== 'records' && !first;
    const then = (value) => (comparable ? value : null);
    const shown = (rows) => rows.filter((row) => row.count > 0);
    const base = {
      days,
      scope,
      start: `${dayBack(days - 1)}T00:00:00+08:00`,
      end: '2026-11-28T15:00:00+08:00',
      records_since: first ? '2026-11-28T00:00:00+08:00'
        : statsMode === 'records' ? '2026-11-13T00:00:00+08:00' : '2026-05-01T00:00:00+08:00',
      comparable,
      per_day,
    };
    if (empty) {
      return {
        ...base,
        comparable: !first,
        minutes_to_acknowledge: { value: null, n: 0, previous: null },
        minutes_to_scene: { value: null, n: 0, previous: null },
        fires: { value: 0, previous: first ? null : 0 },
        false_alarms: { value: null, n: 0, previous: null },
        barangays: [],
        without_barangay: 0,
        alarm_levels: [],
        fire_types: [],
      };
    }
    return {
      ...base,
      minutes_to_acknowledge: { value: 4.2, n: part(15), previous: then(5.0) },
      minutes_to_scene: { value: 8.6, n: part(12), previous: then(7.2) },
      fires: { value: total, previous: then(total - part(3)) },
      false_alarms: { value: 0.14, n: part(21), previous: then(0.21) },
      barangays: shown([
        { pcode: 'PH-EX-1', name: 'Barangay 76', city: 'Pasay', count: part(5) },
        { pcode: 'PH-EX-2', name: 'Barangay 649', city: 'Manila', count: part(4) },
        { pcode: 'PH-EX-3', name: 'Bagong Silangan', city: 'Quezon City', count: part(3) },
        { pcode: 'PH-EX-4', name: 'Poblacion', city: 'Makati', count: part(2) },
        { pcode: 'PH-EX-5', name: 'Western Bicutan', city: 'Taguig', count: part(2) },
      ]),
      without_barangay: part(2),
      alarm_levels: shown([
        { key: 'positive_fire_alarm', count: part(7) },
        { key: 'first_alarm', count: part(6) },
        { key: 'second_alarm', count: part(2) },
        { key: 'third_alarm', count: part(1) },
        { key: null, count: part(2) },
      ]),
      fire_types: shown([
        { key: 'structural', count: part(9) },
        { key: 'electrical', count: part(3) },
        { key: 'rubbish', count: part(2) },
        { key: 'grass', count: part(1) },
        { key: null, count: part(3) },
      ]),
    };
  };

  const realFetch = window.fetch.bind(window);
  window.fetch = async (input, init = {}) => {
    const url = typeof input === 'string' ? input : input.url;
    if (!url.startsWith(BASE)) return realFetch(input, init);
    const { pathname, searchParams } = new URL(url);
    const method = (init.method || 'GET').toUpperCase();
    await new Promise((r) => setTimeout(r, 250));

    if (method === 'DELETE') {
      const match = pathname.match(/^\/map\/([a-z-]+)\/(.+)$/);
      if (match) {
        const key = MAP_LAYERS[match[1]];
        if (key) fixtures[key] = fixtures[key].filter((r) => r.id !== match[2]);
      }
      const request = pathname.match(/^\/alarm-requests\/([^/]+)$/);
      if (request) fixtures.alarmRequests = fixtures.alarmRequests.filter((r) => r.id !== request[1]);
      return new Response(null, { status: 204 });
    }
    // Simulated in this page only: a map element added or changed.
    const created = method === 'POST' && pathname.match(/^\/map\/([a-z-]+)$/);
    if (created && MAP_LAYERS[created[1]]) {
      const key = MAP_LAYERS[created[1]];
      const body = JSON.parse(init.body || '{}');
      const row = {
        id: id(230 + Object.values(MAP_LAYERS).reduce((n, k) => n + fixtures[k].length, 0)),
        ...body,
        // A new hydrant or cistern waits for a check on site.
        ...(['hydrants', 'cisterns'].includes(key) ? { verified: false, effective_status: 'unknown', status: 'unknown' } : {}),
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      };
      fixtures[key] = [...fixtures[key], row];
      return json(row, 201);
    }
    const changed = method === 'PATCH' && pathname.match(/^\/map\/([a-z-]+)\/([^/]+)$/);
    if (changed && MAP_LAYERS[changed[1]]) {
      const key = MAP_LAYERS[changed[1]];
      const body = JSON.parse(init.body || '{}');
      fixtures[key] = fixtures[key].map((r) => (r.id === changed[2]
        ? { ...r, ...body, updated_at: new Date().toISOString() }
        : r));
      return json(fixtures[key].find((r) => r.id === changed[2]));
    }
    // Simulated in this page only: a request taken back by whoever asked.
    const withdrawn = method === 'POST' && pathname.match(/^\/alarm-requests\/([^/]+)\/cancel$/);
    if (withdrawn) {
      const now = new Date().toISOString();
      fixtures.alarmRequests = fixtures.alarmRequests.map((r) => (r.id === withdrawn[1]
        ? { ...r, status: 'cancelled', reviewed_by: fixtures.me.id, reviewed_at: now, review_notes: JSON.parse(init.body || '{}').notes ?? null }
        : r));
      return json(fixtures.alarmRequests.find((r) => r.id === withdrawn[1]));
    }
    // Simulated in this page only: an overlap decision.
    const decide = method === 'POST' && pathname.match(/^\/areas\/overlaps\/([^/]+)\/(merge|keep-separate)$/);
    if (decide) {
      const o = fixtures.overlaps.find((x) => x.id === decide[1]);
      fixtures.overlaps = fixtures.overlaps.filter((x) => x.id !== decide[1]);
      if (o && decide[2] === 'merge') fixtures.incidents = fixtures.incidents.filter((i) => i.id !== o.area_b_id);
      return json({ message: 'ok' });
    }
    // Simulated in this page only: Acknowledge moves the fictional Area on.
    const accept = method === 'POST' && pathname.match(/^\/incidents\/([^/]+)\/accept$/);
    if (accept) {
      const ours = fixtures.me.console?.organization;
      fixtures.incidents = fixtures.incidents.map((i) => (i.id === accept[1]
        ? {
          ...i,
          ...(i.status === 'reported' ? { status: 'verified', verified_at: new Date().toISOString(), verified_by_name: fixtures.me.full_name } : {}),
          accepted_agencies: ours ? [...new Set([...(i.accepted_agencies ?? []), ours.agency_type])] : i.accepted_agencies,
          accepted_organization_ids: ours ? [...new Set([...(i.accepted_organization_ids ?? []), ours.id])] : i.accepted_organization_ids,
          updated_at: new Date().toISOString(),
        }
        : i));
      return json({ ok: true });
    }
    // Simulated in this page only: an affiliate decision.
    const affiliate = method === 'POST' && pathname.match(/^\/affiliates\/([^/]+)\/(accept|reject)$/);
    if (affiliate) {
      const now = new Date().toISOString();
      fixtures.affiliates = fixtures.affiliates.map((a) => (a.id === affiliate[1]
        ? { ...a, status: affiliate[2] === 'accept' ? 'approved' : 'rejected', reviewed_at: now, updated_at: now, review_notes: JSON.parse(init.body || '{}').notes ?? null }
        : a));
      const row = fixtures.affiliates.find((a) => a.id === affiliate[1]);
      // As the server answers (v1.12.53): the Coordinator's @replit.com
      // sign-in, made from the name typed as responder_accounts.staff_email
      // makes it ('jdelacruz.fircor'), and the Admin registration link.
      const body = JSON.parse(init.body || '{}');
      const part = (s) => String(s || '').normalize('NFKD').toLowerCase().replace(/[^a-z]/g, '');
      const agencyCode = { fire_volunteer: 'fir', bfp: 'bfp', police: 'pol', medical: 'med', barangay: 'bar' }[row.agency_type];
      const first = part(body.coordinator_first_name);
      const last = part(body.coordinator_last_name);
      const signIn = first && last && agencyCode ? `${first[0]}${last}.${agencyCode}cor@replit.com` : null;
      return json(affiliate[2] === 'accept'
        ? { request: row, account_email: row.contact_email, sign_in_address: signIn, account_provisioned: true, account_created: true, invite_email_sent: true, admin_link_sent: true, detail: null }
        : row);
    }
    // Simulated in this page only: an ID review decision.
    const review = method === 'POST' && pathname.match(/^\/admin\/verifications\/([^/]+)\/(approve|reject)$/);
    if (review) {
      fixtures.verifications = fixtures.verifications.filter((v) => v.id !== review[1]);
      return json({ verified: review[2] === 'approve', verified_percent: review[2] === 'approve' ? 60 : 10, badge: 'light_green', message: 'ok' });
    }
    // Simulated in this page only: a Coordinator account made, or turned off/on.
    if (method === 'POST' && pathname === '/admin/coordinators') {
      const body = JSON.parse(init.body || '{}');
      const orgId = body.organization_id || fixtures.me.primary_org_id;
      const row = { id: id(40 + Math.floor(Math.random() * 900)), full_name: body.full_name, role: 'sub_admin', agency_type: signedIn?.agency ?? 'police', email: body.email, title: body.title, is_active: true, created_at: new Date().toISOString(), created_by_name: fixtures.me.full_name };
      fixtures.personnel[orgId] = [...(fixtures.personnel[orgId] ?? []), row];
      return json({ coordinator: row, invite_email_sent: true, detail: null }, 201);
    }
    const flip = method === 'POST' && pathname.match(/^\/admin\/coordinators\/([^/]+)\/(deactivate|reactivate)$/);
    if (flip) {
      const on = flip[2] === 'reactivate';
      Object.keys(fixtures.personnel).forEach((k) => {
        fixtures.personnel[k] = fixtures.personnel[k].map((p) => (p.id === flip[1]
          ? { ...p, is_active: on, deactivated_at: on ? null : new Date().toISOString() } : p));
      });
      return json({});
    }
    // Simulated in this page only: alarm escalations raised and decided.
    if (method === 'POST' && pathname === '/alarm-requests') {
      const body = JSON.parse(init.body || '{}');
      const area = fixtures.incidents.find((i) => i.id === body.area_id);
      const row = { id: id(390 + fixtures.alarmRequests.length), area_id: body.area_id, area_designation: area?.designation, requested_by: id(1), requested_by_name: fixtures.me.full_name, requested_alarm_level: body.requested_alarm_level, justification: body.justification, status: 'pending', created_at: new Date().toISOString(), updated_at: new Date().toISOString() };
      fixtures.alarmRequests = [row, ...fixtures.alarmRequests];
      return json(row, 201);
    }
    const answer = method === 'POST' && pathname.match(/^\/alarm-requests\/([^/]+)\/(execute|reject)$/);
    if (answer) {
      const now = new Date().toISOString();
      fixtures.alarmRequests = fixtures.alarmRequests.map((r) => (r.id === answer[1]
        ? { ...r, status: answer[2] === 'execute' ? 'approved' : 'rejected', reviewed_at: now, executed_at: answer[2] === 'execute' ? now : null, review_notes: JSON.parse(init.body || '{}').notes ?? null }
        : r));
      return json(fixtures.alarmRequests.find((r) => r.id === answer[1]));
    }
    // Simulated in this page only: help asked of other organizations.
    if (method === 'POST' && pathname === '/field-requests') {
      const body = JSON.parse(init.body || '{}');
      const area = fixtures.incidents.find((i) => i.id === body.area_id);
      const agencies = ['fire_volunteer', 'bfp'].includes(body.backup_agency) ? ['fire_volunteer', 'bfp'] : [body.backup_agency];
      const asked = Object.values(ORGS).filter((o) => o.id !== signedIn?.id
        && (body.kind === 'backup' ? agencies.includes(o.agency) : o.id === body.to_organization_id));
      if (!asked.length) return json({ error: 'nobody_to_ask', message: 'No other organization of that agency has an Admin on RepLiT yet.' }, 409);
      const now = new Date().toISOString();
      const original = fixtures.fieldRequests.find((r) => r.id === body.passes_on);
      const rows = asked.map((o, i) => ({
        ...help(450 + fixtures.fieldRequests.length + i, 0, 11, 13, { n: 0, name: area?.designation ?? original?.area_designation, status: area?.status ?? original?.area_status }, {}),
        area_id: body.area_id,
        kind: body.kind, amount: body.amount, equipment: body.equipment, backup_agency: body.backup_agency, urgency: body.urgency,
        requested_by: fixtures.me.id, requested_by_name: fixtures.me.full_name,
        organization_id: signedIn.id, organization_name: signedIn.name, organization_agency: signedIn.agency,
        to_organization_id: o.id, to_organization_name: o.name, to_organization_agency: o.agency,
        passes_on: body.passes_on, on_behalf_of_name: original?.requested_by_name ?? null, created_at: now,
      }));
      fixtures.fieldRequests = [...rows, ...fixtures.fieldRequests.map((r) => (r.id === body.passes_on
        ? {
          ...r,
          ...(r.status === 'sent' ? { status: 'acknowledged', answered_by: fixtures.me.id, answered_by_name: fixtures.me.full_name, answered_at: now } : {}),
          passed_on: [...r.passed_on, ...rows.map((p) => ({ id: p.id, organization_id: p.to_organization_id, organization_name: p.to_organization_name, status: 'sent', answer_note: null, answered_at: null, created_at: now }))],
        }
        : r))];
      return json(rows, 201);
    }
    const replied = method === 'POST' && pathname.match(/^\/field-requests\/([^/]+)\/answer$/);
    if (replied) {
      const body = JSON.parse(init.body || '{}');
      const said = { status: body.status, answer_note: body.note ?? null, answered_at: new Date().toISOString() };
      fixtures.fieldRequests = fixtures.fieldRequests.map((r) => (r.id === replied[1]
        ? { ...r, ...said, answered_by: fixtures.me.id, answered_by_name: fixtures.me.full_name }
        : { ...r, passed_on: r.passed_on.map((p) => (p.id === replied[1] ? { ...p, ...said } : p)) }));
      return json(fixtures.fieldRequests.find((r) => r.id === replied[1]));
    }
    // Simulated in this page only: this Admin away from the console, or back.
    if (method === 'PUT' && pathname === '/organizations/mine/availability') {
      const since = JSON.parse(init.body || '{}').away ? new Date().toISOString() : null;
      fixtures.organizations = fixtures.organizations.map((o) => (o.id === signedIn?.id ? { ...o, away_since: since } : o));
      return json({ organization_id: signedIn?.id, away_since: since });
    }
    // Simulated in this page only: a correction put on record (ADM-65).
    const corrected = method === 'POST' && pathname.match(/^\/incidents\/([^/]+)\/corrections$/);
    if (corrected) {
      const body = JSON.parse(init.body || '{}');
      const field = CIAR.correctable.find((f) => f.field === body.field);
      const row = {
        id: id(730 + fixtures.corrections.length), at: new Date().toISOString(),
        by_name: fixtures.me.full_name, by_role: 'admin', organization: signedIn?.name ?? null,
        field: field.field, label: field.label, was: field.value, now: body.value, reason: body.reason,
      };
      const report = fixtures.reports.find((r) => r.area_id === corrected[1]);
      fixtures.corrections = [...fixtures.corrections, row];
      fixtures.audit = [...fixtures.audit, {
        id: row.id, created_at: row.at, action: 'incident.correction', entity_type: 'area', entity_id: corrected[1],
        area_id: corrected[1], area_designation: report.area_designation, area_reference: report.reference,
        actor_user_id: fixtures.me.id, actor_role: 'admin', actor_agency: signedIn?.agency ?? null, actor_name: row.by_name, actor_organization: row.organization,
        metadata: { field: row.field, label: row.label, was: row.was, now: row.now, reason: row.reason, reference: report.reference, designation: report.area_designation },
      }];
      return json(row, 201);
    }
    if (method !== 'GET') return json({ detail: 'This preview does not save changes.' }, 409);

    if (pathname === '/auth/me') return json(fixtures.me);
    if (pathname === '/incidents/stats') {
      return json({ active_incidents: fixtures.incidents.length, pending_verify: 1, units_deployed: 2, units_standby: 3, pending_reports: 0 });
    }
    // ADM-20g: the Dashboard's queue cards wait with the statistics.
    if (statsMode === 'loading' && method === 'GET'
      && ['/admin/verifications/pending', '/affiliates', '/alarm-requests', '/field-requests'].includes(pathname)) {
      return new Promise(() => {});
    }
    if (pathname === '/incidents/statistics') {
      statsFirstAt ??= Date.now();
      if (statsMode === 'error' || (statsMode === 'stale' && Date.now() - statsFirstAt > 5000)) {
        return json({ detail: 'This preview fails the statistics on purpose.' }, 500);
      }
      if (statsMode === 'loading') return new Promise(() => {});
      return json(statistics(Number(searchParams.get('days') || 30), searchParams.get('scope') || 'org'));
    }
    if (pathname === '/incidents') return json(fixtures.incidents);
    if (pathname === '/areas/overlaps/pending') return json(fixtures.overlaps);
    const one = pathname.match(/^\/incidents\/([^/]+)$/);
    if (one) return json([...fixtures.incidents, ...fixtures.past].find((i) => i.id === one[1]) ?? {});
    if (pathname === '/map/hydrants') return json(fixtures.hydrants);
    if (pathname === '/map/bodies-of-water') return json(fixtures.water);
    if (pathname === '/map/underground-cisterns') return json(fixtures.cisterns);
    if (pathname === '/map/risk-zones') return json(fixtures.riskZones);
    if (pathname === '/map/evacuation-sites') return json(fixtures.shelters);
    if (pathname === '/map/facilities') return json(fixtures.facilities);
    if (pathname === '/map/barangays') return json(fixtures.barangays);
    // The accounts an Admin manages (ADM-48): fictional Coordinators and
    // Responders, one of them on a fire and one turned off.
    if (method === 'GET' && pathname === '/admin/coordinators') {
      const made = Object.values(fixtures.personnel).flat().filter((p) => p.role === 'sub_admin' && p.created_by_name === fixtures.me.full_name && p.id !== id(24));
      return json([
        { id: id(30), full_name: 'Example Coordinator', role: 'sub_admin', agency_type: 'barangay', organization_id: id(10), organization_name: 'Example Barangay Hub', email: 'example.coordinator@example.test', title: 'Barangay coordinator', mobile: '0900 000 0001', is_active: true, responding: false, created_at: at(60 * 24 * 2), created_by_name: fixtures.me.full_name },
        { id: id(31), full_name: 'Example Captain', role: 'sub_admin', agency_type: 'fire_volunteer', organization_id: id(11), organization_name: 'Example Fire Volunteers', email: 'example.captain@example.test', title: 'Team captain', mobile: '0900 000 0002', is_active: true, responding: true, responding_to: 'Example Area 3', responding_area_id: id(102), created_at: at(60 * 24 * 4), created_by_name: fixtures.me.full_name },
        { id: id(32), full_name: 'Sample Inspector', role: 'sub_admin', agency_type: 'bfp', organization_id: id(13), organization_name: 'Example BFP Station', email: 'sample.inspector@example.test', title: 'Fire inspector', mobile: '0900 000 0003', is_active: true, responding: false, created_at: at(60 * 24 * 6), created_by_name: fixtures.me.full_name },
        { id: id(33), full_name: 'Sample Desk Officer', role: 'sub_admin', agency_type: 'police', organization_id: id(12), organization_name: 'Example Police Station', email: 'sample.desk@example.test', title: 'Desk officer', mobile: '0900 000 0004', is_active: false, deactivated_at: at(60 * 24 * 3), responding: false, created_at: at(60 * 24 * 7), created_by_name: fixtures.me.full_name },
        ...made,
      ]);
    }
    if (method === 'GET' && pathname === '/admin/responders') {
      return json([
        { id: id(34), full_name: 'Sample Responder', role: 'response_team', agency_type: 'barangay', organization_id: id(10), organization_name: 'Example Barangay Hub', email: 'sample.responder@example.test', title: 'Tanod', mobile: '0900 000 0005', is_active: true, responding: false, created_at: at(60 * 24 * 3), created_by_name: 'Example Coordinator' },
      ]);
    }
    // Prank reports (ADM-52): one 3rd strike waiting for a second check, and
    // one appealed 2nd strike. Fictional residents, masked numbers.
    if (method === 'GET' && pathname === '/report-strikes') {
      const check = { id: id(610), status: 'awaiting_confirmation', step: 3, serious: true, resident_name: 'Example Reporter', resident_phone: '+63 9•• ••• 0001', resident_strikes: 2, reason: 'Fictional example: reported a fire where there was none; a unit went out.', given_at: at(35), given_by_name: 'Example Coordinator', given_by_me: false, report_created_at: at(60), report_lat: 14.5401, report_lng: 121.0035, report_notes: 'Example: big fire!' };
      const appeal = { id: id(611), status: 'in_effect', step: 2, serious: false, appeal_state: 'pending', resident_name: 'Sample Reporter', resident_phone: '+63 9•• ••• 0002', resident_strikes: 2, reason: 'Fictional example: a second report of a fire that wasn’t there.', given_at: at(60 * 30), given_by_name: 'Example Captain', given_by_me: false, report_created_at: at(60 * 31), report_lat: 14.5402, report_lng: 121.004, pause_ends_at: at(-60 * 24 * 6), expires_at: at(-60 * 24 * 60), appealed_at: at(60 * 6), appeal_text: 'Example appeal: I saw smoke from a roof; it was a neighbour burning leaves.' };
      const view = searchParams.get('view') || 'to_check';
      return json(view === 'to_check' ? [check] : view === 'appeals' ? [appeal] : [check, appeal]);
    }
    if (method === 'POST' && /^\/report-strikes\/[^/]+\/(confirm|decline|appeal-decision)$/.test(pathname)) return json({ ok: true });
    // One coordinator's new water source waiting for an Admin (ADM-36).
    if (pathname === '/map-layer-requests' && method === 'GET') {
      return json(searchParams.get('status') === 'pending' && !first ? [
        { id: id(520), layer_type: 'underground_cistern', operation: 'create', status: 'pending', requested_by_name: 'Example Coordinator', organization_name: 'Example Fire Volunteers', reason: 'Fictional example: new cistern under the covered court.', proposed_data: { name: 'Example covered court cistern', latitude: 14.5367, longitude: 121.0012, capacity_liters: 12000 }, created_at: at(45) },
      ] : []);
    }
    const dispatched = pathname.match(/^\/incidents\/([^/]+)\/dispatches$/);
    if (dispatched) return json(fixtures.dispatches[dispatched[1]] ?? []);
    const located = pathname.match(/^\/incidents\/([^/]+)\/responders\/locations$/);
    if (located) {
      // As the server does: an organisation's Admin gets its own people's fixes only.
      const ours = fixtures.me.console?.organization?.id;
      const area = located[1];
      const mine = (fixtures.dispatches[area] ?? []).filter((d) => !ours || d.organization_id === ours).map((d) => d.responder_id);
      return json((fixtures.fixes[area] ?? []).filter((f) => mine.includes(f.responder_id)));
    }
    if (pathname === '/alarm-requests') {
      const status = searchParams.get('status');
      return json(status ? fixtures.alarmRequests.filter((r) => r.status === status) : fixtures.alarmRequests);
    }
    if (pathname === '/field-requests') {
      const wanted = searchParams.getAll('status');
      const area = searchParams.get('area_id');
      const us = signedIn?.hub ? null : signedIn?.id;
      return json(fixtures.fieldRequests.filter((r) => (wanted.length ? wanted : ['sent', 'acknowledged']).includes(r.status)
        && (!area || r.area_id === area)
        && (!us || r.organization_id === us || r.to_organization_id === us)));
    }
    // What the residents around it answered (A26): counts, as an Admin gets them.
    if (/^\/incidents\/[^/]+\/roll-call$/.test(pathname)) {
      const there = [...fixtures.incidents, ...fixtures.past].find((i) => pathname.includes(i.id));
      return json(there?.status === 'arrived'
        ? { safe: 12, need_help: 1, not_in_area: 4, updated_at: at(2), help_visible: false, help: [], fire_out_votes: 3, fire_out_window_minutes: 10, fire_out_last_at: at(1) }
        : { safe: 0, need_help: 0, not_in_area: 0, updated_at: null, help_visible: false, help: [], fire_out_votes: 0, fire_out_window_minutes: 10, fire_out_last_at: null });
    }
    if (/^\/incidents\/[^/]+\/nearest-water$/.test(pathname)) {
      return json({ source_type: 'hydrant', source_id: id(200), name: 'EX-074', distance_m: 120, status: 'operational', checked_at: at(60 * 24 * 3), checked_by_organization: 'Example BFP Station' });
    }
    if (pathname === '/admin/verifications/pending') return json(fixtures.verifications);
    const areaEvidence = pathname.match(/^\/incidents\/([^/]+)\/reports$/);
    if (areaEvidence) {
      const area = [...fixtures.incidents, ...fixtures.past].find((i) => i.id === areaEvidence[1]);
      if (!area) return json([]);
      return json([
        { id: id(900), reporter_id: id(61), reporter_name: 'Example Citizen', photo_url: placeholder('Example scene photo'), device_lat: area.centroid_lat + 0.0002, device_lng: area.centroid_lng - 0.0001, has_exif: true, gps_discrepancy_flag: false, user_verified_percent: 60, selected_agencies: area.requested_agencies, notes: 'Fictional example: smoke from a second floor.', created_at: area.reported_at },
        { id: id(901), reporter_id: id(62), reporter_name: 'Sample Neighbour', photo_url: null, device_lat: area.centroid_lat - 0.0001, device_lng: area.centroid_lng + 0.0002, has_exif: false, gps_discrepancy_flag: false, user_verified_percent: 10, selected_agencies: area.requested_agencies, notes: null, created_at: area.updated_at },
      ]);
    }
    if (pathname === '/post-incident-reports') {
      const offset = Number(searchParams.get('offset') || 0);
      const limit = Number(searchParams.get('limit') || 50);
      return json(fixtures.reports.slice(offset, offset + limit));
    }
    const areaReports = pathname.match(/^\/incidents\/([^/]+)\/post-incident-reports$/);
    if (areaReports) return json(filedOn(areaReports[1]));
    const written = pathname.match(/^\/incidents\/([^/]+)\/ciar$/);
    if (written) {
      const filed = filedOn(written[1]);
      const last = filed.at(-1);
      if (!last || ciarMode === 'error') return json({ error: 'server_error', message: 'This preview fails the CIAR on purpose.' }, 500);
      const locked = ciarMode === 'ready' || ciarMode === 'corrected';
      return json({
        area_id: last.area_id, reference: last.reference, designation: last.area_designation, place_line: last.place_line,
        status: last.area_status, fire_type: last.fire_type, fire_subtype: last.fire_subtype,
        state: { corrected: 'ready', nokey: 'failed' }[ciarMode] ?? ciarMode,
        reason: { failed: 'ai_error', nokey: 'no_ai_key' }[ciarMode] ?? null,
        waiting_on: ciarMode === 'waiting' ? ['Example BFP Station', 'Example Medical Team'] : [],
        fire_out_at: last.resolved_at, reports_filed: filed.length, report_sent_at: last.submitted_at, report_sent_by: last.filed_by_name,
        lead_organization: 'Example Fire Volunteers',
        locked_at: locked ? night('22:26:40') : null, model: locked ? 'example-model' : null,
        parts: locked ? CIAR.parts : [],
        corrections: last.area_id === id(105) ? fixtures.corrections : [],
        can_correct: true, correctable: CIAR.correctable,
      });
    }
    if (pathname === '/affiliates') {
      const status = searchParams.get('status');
      return json(status ? fixtures.affiliates.filter((r) => r.status === status) : fixtures.affiliates);
    }
    if (pathname === '/organizations') {
      return json(fixtures.organizations.map((o) => ({
        admin_count: o.id === id(15) ? 0 : 1, away_since: away.has(o.id) ? at(55) : null, standing: 'active', ...o,
      })));
    }
    const people = pathname.match(/^\/organizations\/([^/]+)\/personnel$/);
    if (people) return json(fixtures.personnel[people[1]] ?? []);
    if (pathname === '/equipment') return json(fixtures.equipment.filter((e) => e.organization_id === searchParams.get('organization_id')));
    if (pathname === '/audit-logs') {
      const area = searchParams.get('area_id');
      return json(fixtures.audit
        .filter((r) => !area || r.area_id === area)
        .sort((a, b) => new Date(b.created_at) - new Date(a.created_at)));
    }
    return json([]);
  };

  const session = {
    user: fixtures.me,
    loading: false,
    login: async () => {},
    logout: () => window.alert('Preview: signing out is not available here.'),
  };

  // ?theme=light|dark picks the ground for this page (it is also remembered,
  // as the console remembers it); otherwise the stored choice, dark by default.
  const theme = new URLSearchParams(window.location.search).get('theme');
  if (theme) applyTheme(theme);
  else initTheme();
  // ?lang=tl shows the console in Tagalog.
  const language = new URLSearchParams(window.location.search).get('lang') === 'tl' ? 'tl' : 'en';

  // ?open=0..4 opens that fictional incident's detail, for screenshots of the
  // detail page (A23 to A28): the same event a ringing alarm's "Open" sends.
  // ?review presses the first overlap alert's Review on Incidents (A27).
  if (new URLSearchParams(window.location.search).has('review')) {
    let tries = 0;
    const timer = setInterval(() => {
      tries += 1;
      const button = document.querySelector('.rpl-overlap-alert button');
      if (button || tries > 40) {
        clearInterval(timer);
        button?.click();
      }
    }, 150);
  }

  const openIndex = new URLSearchParams(window.location.search).get('open');
  const opening = openIndex === null ? null : [...fixtures.incidents, ...fixtures.past][Number(openIndex)];
  if (opening) {
    let tries = 0;
    const timer = setInterval(() => {
      tries += 1;
      if (document.querySelector('.rpl-incident') || tries > 40) {
        clearInterval(timer);
        return;
      }
      window.dispatchEvent(new CustomEvent('replit:open-incident', { detail: opening.id }));
    }, 150);
  }

  // ?startup=waking or failed shows the console opening (ADM-13) or not
  // reaching its server (ADM-14), instead of the console.
  const startup = new URLSearchParams(window.location.search).get('startup');
  const Opened = () => {
    if (startup === 'waking') return <StartupLoading />;
    if (startup === 'failed') {
      return <StartupError message={t('Check your connection, then try again.')} onRetry={() => {}} onSignOut={() => {}} />;
    }
    return <Dashboard />;
  };

  createRoot(document.getElementById('root')).render(
    <React.StrictMode>
      <AuthContext.Provider value={session}>
        <LanguageProvider accountLanguage={language} onSave={() => {}}>
          <Opened />
        </LanguageProvider>
      </AuthContext.Provider>
    </React.StrictMode>,
  );
}
