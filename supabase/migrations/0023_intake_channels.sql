-- AutoPrint V4 — 0023 orders that arrive from WhatsApp and other services (intake connectors)
--
-- Why (founder, 3 December 2026, decision H-24; design in docs/INTAKE_DESIGN.md): customers send a PDF to the shop's
-- WhatsApp number and it must reach the shop app as a job, exactly like a website order. Other services (an email
-- bot, Twilio, n8n, ...) must be able to plug in the same way. AutoPrint never replies.
--
-- What is added:
--   ap.intake_channels       one row ties a channel to a shop. kind 'whatsapp_cloud' holds the shop's Meta
--                            phone_number_id in external_id; kind 'generic' holds only the SHA-256 of its token.
--   ap.intake_messages       one row per message a channel delivered: its id, when, what became of it (accepted,
--                            ignored, or still being processed) and why. No body, no phone number. The primary key
--                            (channel, message id) is what stops a retried webhook from making a second job.
--   ap.orders.source         'web' (every existing and every website order), 'whatsapp' or 'intake'
--   ap.orders.sender_label   what the shopkeeper sees about the sender: profile name (40 characters) and the last
--                            4 digits of the number, never the full number
--   ap.orders.sender_note    the message caption (200 characters), shown verbatim so a wrong reading is visible
--   ap.intake_claim(...)     records a message id once; false when it was seen before. A claim left "processing"
--                            for over 5 minutes with no order (the process died before making one) is taken again
--   ap.intake_record(...)    writes what became of a message
--   ap.intake_release(...)   forgets a message still "processing" after a temporary failure, so the retry runs
--   ap.intake_create_order   ap.create_order plus the three new order fields; notes the order on the claim
--   ap.intake_channel_add / _list / _disable   the founder's commands (scripts/ap_admin.py locally,
--                            scripts/ap_remote.py through the API); no secret is ever returned by them
--   ap.agent_poll            each job also says "source", "sender_label" and "note" (the text of 0020 plus three values)
--
-- Order of deployment: apply this BEFORE the API that uses it (the poll's answer model accepts the three new values
-- with defaults, so an older API keeps working against this database; the new intake routes need the tables).
-- Safe to run twice (IF NOT EXISTS, CREATE OR REPLACE) and on a database with existing rows: new columns have defaults.

CREATE TABLE IF NOT EXISTS ap.intake_channels (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  shop_id      uuid NOT NULL REFERENCES ap.shops(id),
  kind         text NOT NULL CHECK (kind IN ('whatsapp_cloud', 'generic')),
  external_id  text CHECK (external_id IS NULL OR length(external_id) BETWEEN 1 AND 64),
  token_hash   text CHECK (token_hash IS NULL OR token_hash ~ '^[0-9a-f]{64}$'),
  label        text CHECK (label IS NULL OR length(label) <= 80),
  enabled      boolean NOT NULL DEFAULT true,
  created_at   timestamptz NOT NULL DEFAULT now(),
  CHECK ((kind = 'whatsapp_cloud' AND external_id IS NOT NULL) OR (kind = 'generic' AND token_hash IS NOT NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS intake_channels_external_idx ON ap.intake_channels (kind, external_id) WHERE external_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS intake_channels_token_idx ON ap.intake_channels (token_hash) WHERE token_hash IS NOT NULL;
CREATE INDEX IF NOT EXISTS intake_channels_shop_idx ON ap.intake_channels (shop_id);
ALTER TABLE ap.intake_channels ENABLE ROW LEVEL SECURITY;

CREATE TABLE IF NOT EXISTS ap.intake_messages (
  channel_id   uuid NOT NULL REFERENCES ap.intake_channels(id),
  message_id   text NOT NULL CHECK (length(message_id) BETWEEN 1 AND 200),
  received_at  timestamptz NOT NULL DEFAULT now(),
  result       text NOT NULL CHECK (result IN ('processing', 'accepted', 'ignored')),
  reason       text CHECK (reason IS NULL OR length(reason) <= 60),
  order_id     uuid REFERENCES ap.orders(id),
  PRIMARY KEY (channel_id, message_id)
);
CREATE INDEX IF NOT EXISTS intake_messages_received_idx ON ap.intake_messages (received_at);
ALTER TABLE ap.intake_messages ENABLE ROW LEVEL SECURITY;

ALTER TABLE ap.orders ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT 'web' CHECK (source IN ('web', 'whatsapp', 'intake'));
ALTER TABLE ap.orders ADD COLUMN IF NOT EXISTS sender_label text CHECK (sender_label IS NULL OR length(sender_label) <= 60);
ALTER TABLE ap.orders ADD COLUMN IF NOT EXISTS sender_note text CHECK (sender_note IS NULL OR length(sender_note) <= 200);

-- As 0001: the database is not exposed to browsers; remove the API roles' access anyway.
DO $$
DECLARE r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      EXECUTE format('REVOKE ALL ON ap.intake_channels, ap.intake_messages FROM %I', r);
    END IF;
  END LOOP;
END $$;

-- True when this message id is new for this channel (it is now "processing"); false when it was seen before.
-- Exception: a claim still "processing" after 5 minutes with no order noted on it was left by a process that died
-- before it made an order; it is taken again (its clock restarts), so the sender's retry is not lost. A claim with
-- an order is never taken again (the order may already be a job), nor is an accepted or ignored message.
-- Housekeeping: message ids older than 30 days are of no use (Meta retries a webhook for at most 7 days).
CREATE OR REPLACE FUNCTION ap.intake_claim(p_channel_id uuid, p_message_id text) RETURNS boolean LANGUAGE plpgsql AS $$
DECLARE n integer;
BEGIN
  INSERT INTO ap.intake_messages (channel_id, message_id, result) VALUES (p_channel_id, left(p_message_id, 200), 'processing')
  ON CONFLICT (channel_id, message_id) DO UPDATE SET received_at = now()
   WHERE ap.intake_messages.result = 'processing' AND ap.intake_messages.order_id IS NULL
     AND ap.intake_messages.received_at < now() - interval '5 minutes';
  GET DIAGNOSTICS n = ROW_COUNT;
  IF random() < 0.01 THEN
    DELETE FROM ap.intake_messages WHERE received_at < now() - interval '30 days';
  END IF;
  RETURN n = 1;
END $$;

CREATE OR REPLACE FUNCTION ap.intake_record(p_channel_id uuid, p_message_id text, p_result text, p_reason text, p_order_id uuid)
RETURNS void LANGUAGE sql AS $$
  INSERT INTO ap.intake_messages (channel_id, message_id, result, reason, order_id)
  VALUES (p_channel_id, left(p_message_id, 200), p_result, left(p_reason, 60), p_order_id)
  ON CONFLICT (channel_id, message_id) DO UPDATE SET result = EXCLUDED.result, reason = EXCLUDED.reason,
                                                     order_id = COALESCE(EXCLUDED.order_id, ap.intake_messages.order_id)
$$;

-- After a temporary failure (storage or database) the message is forgotten, so the sender's retry is processed.
-- Only while it is still "processing": an accepted message is never forgotten.
CREATE OR REPLACE FUNCTION ap.intake_release(p_channel_id uuid, p_message_id text) RETURNS void LANGUAGE sql AS $$
  DELETE FROM ap.intake_messages WHERE channel_id = p_channel_id AND message_id = left(p_message_id, 200) AND result = 'processing'
$$;

-- ap.create_order (0002) unchanged, then the source and sender fields are set and the order is noted on the
-- message's claim, all in the same transaction: from then on the claim is never taken again (see ap.intake_claim).
CREATE OR REPLACE FUNCTION ap.intake_create_order(p_shop_code text, p_secret_hash text, p_source text, p_sender_label text,
                                                  p_sender_note text, p_channel_id uuid, p_message_id text)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE res jsonb;
BEGIN
  res := ap.create_order(p_shop_code, p_secret_hash);
  IF res->>'result' = 'ok' THEN
    UPDATE ap.orders SET source = p_source, sender_label = NULLIF(left(btrim(p_sender_label), 60), ''),
                         sender_note = NULLIF(left(btrim(p_sender_note), 200), '')
     WHERE id = (res->>'order_id')::uuid;
    UPDATE ap.intake_messages SET order_id = (res->>'order_id')::uuid
     WHERE channel_id = p_channel_id AND message_id = left(p_message_id, 200);
  END IF;
  RETURN res;
END $$;

-- ---------------------------------------------------------------- founder commands
-- p_kind 'whatsapp_cloud' takes p_external_id (Meta's phone_number_id, digits); 'generic' takes p_token_hash (the
-- caller generates the token, shows it once and passes only its SHA-256).
CREATE OR REPLACE FUNCTION ap.intake_channel_add(p_shop_code text, p_kind text, p_external_id text, p_token_hash text, p_label text)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE shop uuid; new_id uuid;
BEGIN
  SELECT id INTO shop FROM ap.shops WHERE code = upper(btrim(p_shop_code));
  IF NOT FOUND THEN RETURN jsonb_build_object('result', 'shop_not_found'); END IF;
  IF p_kind = 'whatsapp_cloud' THEN
    IF p_external_id IS NULL OR p_external_id !~ '^[0-9]{1,40}$' THEN RETURN jsonb_build_object('result', 'invalid_items'); END IF;
    IF EXISTS (SELECT 1 FROM ap.intake_channels WHERE kind = 'whatsapp_cloud' AND external_id = p_external_id) THEN
      RETURN jsonb_build_object('result', 'channel_exists');
    END IF;
    INSERT INTO ap.intake_channels (shop_id, kind, external_id, label)
    VALUES (shop, p_kind, p_external_id, NULLIF(left(btrim(p_label), 80), '')) RETURNING id INTO new_id;
  ELSIF p_kind = 'generic' THEN
    IF p_token_hash IS NULL OR p_token_hash !~ '^[0-9a-f]{64}$' THEN RETURN jsonb_build_object('result', 'invalid_items'); END IF;
    INSERT INTO ap.intake_channels (shop_id, kind, token_hash, label)
    VALUES (shop, p_kind, p_token_hash, NULLIF(left(btrim(p_label), 80), '')) RETURNING id INTO new_id;
  ELSE
    RETURN jsonb_build_object('result', 'invalid_items');
  END IF;
  PERFORM ap.log_event('intake.channel_added', 'founder', NULL, shop, NULL, NULL, NULL, jsonb_build_object('channel_id', new_id, 'kind', p_kind));
  RETURN jsonb_build_object('result', 'ok', 'channel_id', new_id, 'shop_code', upper(btrim(p_shop_code)), 'kind', p_kind);
END $$;

-- Every channel (of one shop, or all when p_shop_code is NULL), without the token hash: id, shop, kind, the WhatsApp
-- phone_number_id (not a secret), label, on or off, created, and the last 7 days' accepted and ignored messages.
CREATE OR REPLACE FUNCTION ap.intake_channel_list(p_shop_code text) RETURNS jsonb LANGUAGE sql STABLE AS $$
  SELECT jsonb_build_object('result', 'ok', 'channels', COALESCE(jsonb_agg(jsonb_build_object(
           'channel_id', c.id, 'shop_code', s.code, 'kind', c.kind, 'phone_number_id', c.external_id, 'label', c.label,
           'enabled', c.enabled, 'created_at', c.created_at,
           'accepted_7d', (SELECT count(*) FROM ap.intake_messages m WHERE m.channel_id = c.id AND m.result = 'accepted'
                             AND m.received_at > now() - interval '7 days'),
           'ignored_7d', (SELECT count(*) FROM ap.intake_messages m WHERE m.channel_id = c.id AND m.result = 'ignored'
                            AND m.received_at > now() - interval '7 days'))
         ORDER BY s.code, c.created_at), '[]'::jsonb))
    FROM ap.intake_channels c JOIN ap.shops s ON s.id = c.shop_id
   WHERE p_shop_code IS NULL OR s.code = upper(btrim(p_shop_code))
$$;

CREATE OR REPLACE FUNCTION ap.intake_channel_disable(p_channel_id uuid) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE c ap.intake_channels%ROWTYPE;
BEGIN
  UPDATE ap.intake_channels SET enabled = false WHERE id = p_channel_id AND enabled RETURNING * INTO c;
  IF NOT FOUND THEN RETURN jsonb_build_object('result', 'channel_not_found'); END IF;
  PERFORM ap.log_event('intake.channel_disabled', 'founder', NULL, c.shop_id, NULL, NULL, NULL, jsonb_build_object('channel_id', c.id));
  RETURN jsonb_build_object('result', 'ok', 'channel_id', c.id);
END $$;

-- The text of 0020 plus three values per job: source, sender_label, note.
CREATE OR REPLACE FUNCTION ap.agent_poll(p_device_id uuid, p_credential_hash text, p_agent_version text DEFAULT NULL)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE d ap.devices%ROWTYPE; sh ap.shops%ROWTYPE; jobs jsonb; swept boolean := false;
BEGIN
  SELECT * INTO d FROM ap.devices WHERE id = p_device_id AND status = 'active';
  IF NOT FOUND OR d.credential_hash <> p_credential_hash THEN RETURN jsonb_build_object('result', 'unauthorized'); END IF;
  PERFORM ap.touch_device(d.id, p_agent_version);
  SELECT * INTO sh FROM ap.shops WHERE id = d.shop_id;

  IF pg_try_advisory_xact_lock(7001) THEN
    IF now() - (SELECT last_sweep_at FROM ap.system_state) > interval '60 seconds' THEN
      PERFORM ap.sweep();
      UPDATE ap.system_state SET last_sweep_at = now();
      swept := true;
    END IF;
  END IF;

  SELECT COALESCE(jsonb_agg(to_jsonb(r) - 'sort_group' - 'ord' ORDER BY r.sort_group, r.ord), '[]'::jsonb) INTO jobs FROM (
    SELECT j.id AS job_id, o.short_code AS order_short_code, doc.original_name AS document_name, doc.page_count,
           qi.copies, qi.color, qi.duplex, qi.page_range, qi.amount_paise, j.status, j.created_at,
           CASE WHEN j.status = 'awaiting_approval' THEN o.expires_at END AS approval_expires_at,
           j.attempt_count,
           (SELECT count(*) FROM ap.jobs oj WHERE oj.order_id = j.order_id) AS order_files,
           (SELECT q.total_paise FROM ap.quotes q WHERE q.id = qi.quote_id) AS order_total_paise,
           o.source, o.sender_label, o.sender_note AS note,
           pick.sort_group, pick.ord
      FROM (
            (SELECT x.id, 0 AS sort_group, row_number() OVER (ORDER BY x.created_at, x.id) AS ord
               FROM ap.jobs x
              WHERE x.shop_id = d.shop_id AND x.status IN ('awaiting_approval', 'approved', 'printing', 'needs_attention')
              ORDER BY x.created_at, x.id LIMIT 300)
            UNION ALL
            (SELECT x.id, 1 AS sort_group, row_number() OVER (ORDER BY x.updated_at DESC, x.id) AS ord
               FROM ap.jobs x
              WHERE x.shop_id = d.shop_id AND x.updated_at > now() - interval '24 hours'
                AND x.status NOT IN ('awaiting_approval', 'approved', 'printing', 'needs_attention')
              ORDER BY x.updated_at DESC, x.id LIMIT 40)
           ) pick
      JOIN ap.jobs j ON j.id = pick.id
      JOIN ap.orders o ON o.id = j.order_id
      JOIN ap.documents doc ON doc.id = j.document_id
      JOIN ap.quote_items qi ON qi.id = j.quote_item_id) r;

  RETURN jsonb_build_object('result', 'ok', 'device_id', d.id, 'shop_code', sh.code, 'shop_name', sh.name,
                            'jobs', jobs, 'swept', swept);
END $$;
