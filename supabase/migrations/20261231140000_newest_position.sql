-- =============================================================================
-- RepLiT :: where each crew is now, by the server's own clock (v1.12.74)
-- =============================================================================
-- The newest position was the one with the latest time on the phone, so a clock
-- that ran ahead kept a truck in one place for its whole run. The server's time
-- decides now (app/services/tracking.py), and this finds it at once.

create index if not exists idx_responder_locations_newest
    on public.responder_locations (area_id, responder_id, created_at desc);
