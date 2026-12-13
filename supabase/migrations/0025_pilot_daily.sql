-- AutoPrint V4 — 0025 pilot numbers that outlive the raw rows (decision G-50)
--
-- The pilot is judged on numbers, but the raw rows behind them do not last: WhatsApp drafts and intake messages are
-- deleted after 30 days, files at once, and a 4-week pilot plus its analysis is longer than that. So once a day the
-- day before is summed into one small row per shop, kept for good. The rows hold counts and times only: no names, no
-- numbers, no file names, no order codes, nothing that points at a customer.
--
--   ap.pilot_counters            live counters for things no table records (today: UPI pay link taps)
--   ap.pilot_daily               one row per India day and scope: a shop code, or 'whatsapp' for the shared number
--   ap.pilot_rollup_state        the last day summed (one row)
--   ap.pilot_count_order(id, k)  +1 on counter k for the shop of that order (a pay link tap)
--   ap.pilot_rollup(force_from)  sums every finished day not yet summed (or from force_from again); cheap no-op
--                                when there is nothing to do, so the shop app's check-in sweep can call it
--   ap.pilot_days(from, to)      the rows, for the founder's report
--
-- A day (India time) counts as finished at 03:00 the next morning, so a late-night job has settled.
-- Safe to run twice. Nothing in use before this file changes.

CREATE TABLE IF NOT EXISTS ap.pilot_counters (
  shop_id  uuid NOT NULL REFERENCES ap.shops(id),
  day      date NOT NULL,
  key      text NOT NULL CHECK (key ~ '^[a-z_]{1,40}$'),
  n        integer NOT NULL DEFAULT 0 CHECK (n >= 0),
  PRIMARY KEY (shop_id, day, key)
);

CREATE TABLE IF NOT EXISTS ap.pilot_daily (
  day          date NOT NULL,
  scope        text NOT NULL CHECK (scope ~ '^([A-Z]{3}[0-9]{3}|whatsapp)$'),
  metrics      jsonb NOT NULL,
  computed_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (day, scope)
);

CREATE TABLE IF NOT EXISTS ap.pilot_rollup_state (
  one       boolean PRIMARY KEY DEFAULT true CHECK (one),
  last_day  date
);
INSERT INTO ap.pilot_rollup_state (one, last_day) VALUES (true, NULL) ON CONFLICT DO NOTHING;

DO $$
DECLARE r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      EXECUTE format('REVOKE ALL ON ap.pilot_counters, ap.pilot_daily, ap.pilot_rollup_state FROM %I', r);
    END IF;
  END LOOP;
END $$;

CREATE OR REPLACE FUNCTION ap.pilot_today() RETURNS date LANGUAGE sql STABLE AS $$
  SELECT (now() AT TIME ZONE 'Asia/Kolkata')::date
$$;

CREATE OR REPLACE FUNCTION ap.pilot_count_order(p_order_id uuid, p_key text) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE shop uuid;
BEGIN
  SELECT shop_id INTO shop FROM ap.orders WHERE id = p_order_id;
  IF shop IS NULL OR p_key !~ '^[a-z_]{1,40}$' THEN RETURN jsonb_build_object('result', 'order_not_found'); END IF;
  INSERT INTO ap.pilot_counters (shop_id, day, key, n) VALUES (shop, ap.pilot_today(), p_key, 1)
  ON CONFLICT (shop_id, day, key) DO UPDATE SET n = ap.pilot_counters.n + 1;
  RETURN jsonb_build_object('result', 'ok');
END $$;

-- One shop, one India day. Each number says what it counts; times are in seconds.
CREATE OR REPLACE FUNCTION ap.pilot_shop_day(p_shop uuid, p_day date) RETURNS jsonb LANGUAGE sql STABLE AS $$
WITH b AS (
  SELECT (p_day::timestamp AT TIME ZONE 'Asia/Kolkata') AS t0, ((p_day + 1)::timestamp AT TIME ZONE 'Asia/Kolkata') AS t1),
o AS (                                                           -- orders sent to the shop that day
  SELECT o.id, o.source, o.submitted_at FROM ap.orders o, b
   WHERE o.shop_id = p_shop AND o.submitted_at >= b.t0 AND o.submitted_at < b.t1),
j AS (                                                           -- their print requests (one per file)
  SELECT j.id, j.status::text AS status, j.created_at, o.source, qi.copies, qi.color, qi.duplex, qi.selected_pages,
         qi.printed_sides, qi.amount_paise
    FROM ap.jobs j JOIN o ON o.id = j.order_id JOIN ap.quote_items qi ON qi.id = j.quote_item_id),
ev AS (
  SELECT e.job_id,
         min(e.at) FILTER (WHERE e.type IN ('job.approved', 'job.rejected')) AS decided,
         min(e.at) FILTER (WHERE e.type = 'attempt.sent_to_spooler') AS to_printer,
         count(*) FILTER (WHERE e.type IN ('attempt.uncertain', 'attempt.lease_expired')) AS uncertain
    FROM ap.events e, b
   WHERE e.shop_id = p_shop AND e.at >= b.t0 AND e.at < b.t1 + interval '1 day' AND e.job_id IN (SELECT id FROM j)
   GROUP BY e.job_id),
jt AS (
  SELECT j.*, extract(epoch FROM ev.decided - j.created_at) AS wait_s, extract(epoch FROM ev.to_printer - j.created_at) AS to_printer_s,
         COALESCE(ev.uncertain, 0) AS uncertain
    FROM j LEFT JOIN ev ON ev.job_id = j.id),
d AS (                                                           -- WhatsApp files that reached this shop that day
  SELECT d.state, d.sender_hash, d.created_at, d.order_id FROM ap.intake_drafts d, b
   WHERE d.shop_id = p_shop AND d.created_at >= b.t0 AND d.created_at < b.t1),
dc AS (
  SELECT extract(epoch FROM o2.created_at - d.created_at) AS s FROM d JOIN ap.orders o2 ON o2.id = d.order_id),
snd AS (
  SELECT DISTINCT d.sender_hash,
         EXISTS (SELECT 1 FROM ap.intake_drafts p, b WHERE p.shop_id = p_shop AND p.sender_hash = d.sender_hash
                    AND p.created_at < b.t0) AS seen_before
    FROM d),
away AS (
  SELECT count(*) AS n FROM ap.events e, b
   WHERE e.shop_id = p_shop AND e.type = 'device.back_online' AND e.at >= b.t0 AND e.at < b.t1),
hours AS (                                                       -- busiest hour of the day (India time) by orders
  SELECT extract(hour FROM o.submitted_at AT TIME ZONE 'Asia/Kolkata')::int AS h, count(*) AS n
    FROM o GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 1)
SELECT jsonb_strip_nulls(jsonb_build_object(
  'orders',               (SELECT count(*) FROM o),
  'orders_whatsapp',      (SELECT count(*) FROM o WHERE source = 'whatsapp'),
  'orders_web',           (SELECT count(*) FROM o WHERE source = 'web'),
  'orders_other',         (SELECT count(*) FROM o WHERE source NOT IN ('whatsapp', 'web')),
  'jobs',                 (SELECT count(*) FROM jt),
  'jobs_completed',       (SELECT count(*) FROM jt WHERE status = 'completed'),
  'jobs_rejected',        (SELECT count(*) FROM jt WHERE status = 'rejected'),
  'jobs_expired',         (SELECT count(*) FROM jt WHERE status = 'expired'),          -- shop did not answer in time
  'jobs_cancelled',       (SELECT count(*) FROM jt WHERE status = 'cancelled'),
  'jobs_failed',          (SELECT count(*) FROM jt WHERE status = 'failed'),
  'jobs_open',            (SELECT count(*) FROM jt WHERE status IN ('awaiting_approval', 'approved', 'printing', 'needs_attention')),
  'jobs_needed_person',   (SELECT count(*) FROM jt WHERE uncertain > 0),               -- "Needs your attention" cards
  'jobs_colour',          (SELECT count(*) FROM jt WHERE color),
  'jobs_two_sided',       (SELECT count(*) FROM jt WHERE duplex),
  'pages_completed',      (SELECT COALESCE(sum(selected_pages * copies), 0) FROM jt WHERE status = 'completed'),
  'sides_completed',      (SELECT COALESCE(sum(printed_sides), 0) FROM jt WHERE status = 'completed'),
  'paise_completed',      (SELECT COALESCE(sum(amount_paise), 0) FROM jt WHERE status = 'completed'),
  'paise_completed_whatsapp', (SELECT COALESCE(sum(amount_paise), 0) FROM jt WHERE status = 'completed' AND source = 'whatsapp'),
  'approve_wait_p50_s',   (SELECT round(percentile_cont(0.5) WITHIN GROUP (ORDER BY wait_s))::int FROM jt WHERE wait_s IS NOT NULL),
  'approve_wait_p90_s',   (SELECT round(percentile_cont(0.9) WITHIN GROUP (ORDER BY wait_s))::int FROM jt WHERE wait_s IS NOT NULL),
  'to_printer_p50_s',     (SELECT round(percentile_cont(0.5) WITHIN GROUP (ORDER BY to_printer_s))::int FROM jt WHERE to_printer_s IS NOT NULL),
  'wa_files',             (SELECT count(*) FROM d),
  'wa_confirmed',         (SELECT count(*) FROM d WHERE state = 'confirmed'),
  'wa_cancelled',         (SELECT count(*) FROM d WHERE state = 'cancelled'),
  'wa_abandoned',         (SELECT count(*) FROM d WHERE state = 'expired'),            -- sent a PDF, never tapped Confirm
  'wa_confirm_p50_s',     (SELECT round(percentile_cont(0.5) WITHIN GROUP (ORDER BY s))::int FROM dc),
  'wa_customers',         (SELECT count(*) FROM snd),
  'wa_customers_returning', (SELECT count(*) FROM snd WHERE seen_before),                -- sent to this shop on an earlier day (drafts are kept 30 days)
  'upi_link_taps',        (SELECT COALESCE(sum(n), 0) FROM ap.pilot_counters c WHERE c.shop_id = p_shop AND c.day = p_day AND c.key = 'upi_link_open'),
  'shop_app_away',        (SELECT n FROM away),                                        -- times a shop computer came back after 15+ min away
  'busiest_hour',         (SELECT h FROM hours)
))
$$;

-- The shared WhatsApp number, one India day: what people sent that did not become a shop's file, by reason code.
CREATE OR REPLACE FUNCTION ap.pilot_whatsapp_day(p_day date) RETURNS jsonb LANGUAGE sql STABLE AS $$
  SELECT COALESCE(jsonb_object_agg(k, n), '{}'::jsonb) FROM (
    SELECT m.result || ':' || COALESCE(m.reason, '-') AS k, count(*) AS n
      FROM ap.intake_messages m
     WHERE m.received_at >= (p_day::timestamp AT TIME ZONE 'Asia/Kolkata')
       AND m.received_at <  ((p_day + 1)::timestamp AT TIME ZONE 'Asia/Kolkata')
     GROUP BY 1) x
$$;

CREATE OR REPLACE FUNCTION ap.pilot_rollup(p_force_from date DEFAULT NULL) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
  last_done date;
  target date := ((now() AT TIME ZONE 'Asia/Kolkata') - interval '3 hours')::date - 1;   -- newest finished day
  d date; s record; n int := 0;
BEGIN
  SELECT last_day INTO last_done FROM ap.pilot_rollup_state;
  IF p_force_from IS NULL AND last_done IS NOT NULL AND last_done >= target THEN
    RETURN jsonb_build_object('result', 'ok', 'days', 0);                                -- the usual case: one row read
  END IF;
  IF NOT pg_try_advisory_xact_lock(hashtext('ap.pilot_rollup')) THEN
    RETURN jsonb_build_object('result', 'ok', 'days', 0, 'busy', true);                  -- another caller is on it
  END IF;
  d := COALESCE(p_force_from, last_done + 1, target - 13);
  d := greatest(d, target - 89);                                                         -- never more than 90 days at once
  WHILE d <= target LOOP
    FOR s IN SELECT id, code FROM ap.shops LOOP
      INSERT INTO ap.pilot_daily (day, scope, metrics) VALUES (d, s.code, ap.pilot_shop_day(s.id, d))
      ON CONFLICT (day, scope) DO UPDATE SET metrics = EXCLUDED.metrics, computed_at = now();
    END LOOP;
    INSERT INTO ap.pilot_daily (day, scope, metrics) VALUES (d, 'whatsapp', ap.pilot_whatsapp_day(d))
    ON CONFLICT (day, scope) DO UPDATE SET metrics = EXCLUDED.metrics, computed_at = now();
    n := n + 1; d := d + 1;
  END LOOP;
  UPDATE ap.pilot_rollup_state SET last_day = greatest(COALESCE(last_day, target), target);
  DELETE FROM ap.pilot_counters WHERE day < target - 120;
  RETURN jsonb_build_object('result', 'ok', 'days', n);
END $$;

CREATE OR REPLACE FUNCTION ap.pilot_days(p_from date, p_to date) RETURNS jsonb LANGUAGE sql STABLE AS $$
  SELECT jsonb_build_object('result', 'ok', 'days', COALESCE(jsonb_agg(jsonb_build_object(
           'day', day, 'scope', scope, 'metrics', metrics) ORDER BY day, scope), '[]'::jsonb))
    FROM ap.pilot_daily WHERE day BETWEEN p_from AND p_to
$$;
