"""Aggregate API router."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.routes import (
    admin,
    admin_accounts,
    admin_responders,
    affiliate_admin,
    affiliate_standing,
    affiliates,
    ai,
    alarm_requests,
    app_updates,
    areas,
    audit,
    auth,
    ciar,
    devices,
    equipment,
    field_requests,
    fire_codes,
    health,
    hydrant_ops,
    incident_reports,
    incidents,
    map_layer_requests,
    map_layers,
    map_layers_admin,
    notifications,
    org_accounts,
    organizations,
    password_reset,
    post_incident_reports,
    report_strikes,
    reports,
    staff_email,
    team,
    under_control,
    verification,
    ws,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(password_reset.router)
api_router.include_router(staff_email.router)
api_router.include_router(verification.router)
api_router.include_router(admin.router)
api_router.include_router(devices.router)
# "New Update!" now, when the app's release workflow asks (v1.12.32).
api_router.include_router(app_updates.router)
api_router.include_router(reports.router)
api_router.include_router(areas.router)
api_router.include_router(notifications.router)
api_router.include_router(incidents.router)
api_router.include_router(field_requests.router)
api_router.include_router(post_incident_reports.router)
api_router.include_router(ciar.router)
api_router.include_router(ws.router)
api_router.include_router(ai.router)
api_router.include_router(ai.summaries_router)
api_router.include_router(equipment.router)
api_router.include_router(affiliates.router)
api_router.include_router(affiliate_admin.router)
api_router.include_router(affiliate_standing.router)
api_router.include_router(organizations.router)
api_router.include_router(org_accounts.router)
api_router.include_router(admin_responders.router)
api_router.include_router(admin_accounts.router)
api_router.include_router(team.router)
api_router.include_router(map_layers.router)
api_router.include_router(map_layers_admin.router)
api_router.include_router(hydrant_ops.router)
api_router.include_router(map_layer_requests.router)
api_router.include_router(fire_codes.router)
api_router.include_router(alarm_requests.router)
api_router.include_router(under_control.router)
api_router.include_router(audit.router)
api_router.include_router(incident_reports.router)
api_router.include_router(report_strikes.router)