-- AutoPrint V4 — 0022 the shop app checks in every few minutes, not every 10 seconds
--
-- Why: the 10-second poll used up the free Vercel CPU allowance (account paused 2 Nov 2026). The shop app now
-- listens for a wake signal (Supabase Realtime, apps/api/app/wake.py) and otherwise checks in every 5 minutes
-- (every minute when it cannot listen). 0011 logged "device.back_online" whenever the previous check-in was more
-- than 120 seconds old, which would now be every check-in. The gap that counts as "was away" becomes 15 minutes:
-- three missed 5-minute check-ins in a row.
--
-- Only ap.touch_device changes; it is otherwise as in 0011. Safe to run twice (CREATE OR REPLACE).

CREATE OR REPLACE FUNCTION ap.touch_device(p_device_id uuid, p_agent_version text) RETURNS void LANGUAGE plpgsql AS $$
DECLARE prev timestamptz; shop uuid;
BEGIN
  UPDATE ap.devices x SET last_seen_at = now(), agent_version = COALESCE(left(p_agent_version, 40), x.agent_version)
    FROM (SELECT id, last_seen_at FROM ap.devices WHERE id = p_device_id FOR UPDATE) old
   WHERE x.id = old.id
  RETURNING old.last_seen_at, x.shop_id INTO prev, shop;
  IF prev IS NOT NULL AND prev < now() - interval '15 minutes' THEN
    PERFORM ap.log_event('device.back_online', 'device', p_device_id, shop, NULL, NULL, NULL,
                         jsonb_build_object('offline_seconds', floor(extract(epoch FROM now() - prev))::int, 'last_seen_at', prev));
  END IF;
END $$;
