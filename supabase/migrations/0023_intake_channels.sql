-- AutoPrint V4 — 0023 orders that arrive from WhatsApp and other services (intake connectors)
--
-- Why (founder, 3 December 2026, decision H-24; design in docs/INTAKE_DESIGN.md): customers send a PDF to the shop's
-- WhatsApp number and it must reach the shop app as a job, exactly like a website order. Other services (an email
-- bot, Twilio, n8n, ...) must be able to plug in the same way. H-26 (3 December 2026): AutoPrint replies on WhatsApp and
-- a WhatsApp PDF becomes a job only after the sender taps Confirm (ap.intake_drafts); other channels never get replies.
--
-- What is added:
--   ap.intake_channels       one row per channel. kind 'whatsapp_cloud' holds the Meta phone_number_id in
--                            external_id; kind 'generic' holds only the SHA-256 of its token. shop_id set: the channel
--                            belongs to that shop and ignores shop codes. shop_id NULL (H-25, G-46): AutoPrint's own
--                            number, which routes each file by the shop code in its caption or the sender's last text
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
--   ap.intake_held           (H-25, G-46) a PDF that came with no usable shop code: stored like an upload, no order
--                            yet, for 1 hour. Released to a shop when the sender sends a valid code in that hour, else
--                            deleted by the cleanup (app/intake.py expire_held) and recorded as expired_no_code.
--                            Kept: keyed hash of the sender, label, caption without the code. No number, no text.
--   ap.intake_sender_shop    (H-25, G-46) a sender's current shop on a shop-less channel, set by a text containing
--                            exactly one valid code, for 1 hour. Keyed by channel and the sender's keyed hash only.
--   ap.intake_drafts         (H-26, G-47) a WhatsApp PDF waiting for the sender's Confirm: file, settings, state
--                            pending | changing | confirmed | cancelled | expired, the order once confirmed. Deleted
--                            (object first) 1 hour after the last prompt, at most 24 hours after arrival.
--   ap.intake_draft_begin / _stored   used by app/intake.py
--   ap.intake_hold_begin / _stored, ap.intake_sender_shop_set / _get   used by app/intake.py
--   ap.intake_channel_add / _list / _disable   the founder's commands (scripts/ap_admin.py locally,
--                            scripts/ap_remote.py through the API); no secret is ever returned by them
--   ap.agent_poll            each job also says "source", "sender_label" and "note" (the text of 0020 plus three values)
--
-- Order of deployment: apply this BEFORE the API that uses it (the poll's answer model accepts the three new values
-- with defaults, so an older API keeps working against this database; the new intake routes need the tables).
-- Safe to run twice (IF NOT EXISTS, CREATE OR REPLACE) and on a database with existing rows: new columns have defaults.

CREATE TABLE IF NOT EXISTS ap.intake_channels (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  shop_id      uuid REFERENCES ap.shops(id),          -- NULL: routes by shop code (H-25)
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
-- A database that ran the first draft of this file (development and tests only; never applied live).
ALTER TABLE ap.intake_channels ALTER COLUMN shop_id DROP NOT NULL;
ALTER TABLE ap.intake_channels ENABLE ROW LEVEL SECURITY;

CREATE TABLE IF NOT EXISTS ap.intake_messages (
  channel_id   uuid NOT NULL REFERENCES ap.intake_channels(id),
  message_id   text NOT NULL CHECK (length(message_id) BETWEEN 1 AND 200),
  received_at  timestamptz NOT NULL DEFAULT now(),
  result       text NOT NULL CHECK (result IN ('processing', 'accepted', 'ignored', 'held')),
  reason       text CHECK (reason IS NULL OR length(reason) <= 60),
  order_id     uuid REFERENCES ap.orders(id),
  PRIMARY KEY (channel_id, message_id)
);
CREATE INDEX IF NOT EXISTS intake_messages_received_idx ON ap.intake_messages (received_at);
ALTER TABLE ap.intake_messages ENABLE ROW LEVEL SECURITY;
-- 'held' (H-25): a file waiting for its shop code. A held file that is routed later becomes 'accepted' with reason
-- 'routed_after_hold'; one that expires becomes 'ignored' with reason 'expired_no_code'.
ALTER TABLE ap.intake_messages DROP CONSTRAINT IF EXISTS intake_messages_result_check;
ALTER TABLE ap.intake_messages ADD CONSTRAINT intake_messages_result_check
  CHECK (result IN ('processing', 'accepted', 'ignored', 'held', 'draft', 'reply'));
-- 'draft' (H-26): a WhatsApp PDF waiting for the sender's Confirm (ap.intake_drafts); it becomes 'accepted' with the
-- order when confirmed and stays 'draft' when cancelled or expired (the draft row says which). 'reply': a message that
-- answered AutoPrint (a Confirm / Change / Cancel tap, or settings typed after Change).

-- A file with no usable shop code. stored = false while the file is being written to storage: such a row is never
-- released, and the cleanup deletes its object (if any) when it expires, so no object is ever left behind. A row is
-- removed in the same transaction that turns it into a job (its object then belongs to the new document), or by the
-- cleanup after expires_at, which deletes the object first.
CREATE TABLE IF NOT EXISTS ap.intake_held (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  channel_id   uuid NOT NULL REFERENCES ap.intake_channels(id),
  message_id   text NOT NULL CHECK (length(message_id) BETWEEN 1 AND 200),
  sender_hash  text NOT NULL CHECK (sender_hash ~ '^[0-9a-f]{64}$'),
  sender_label text CHECK (sender_label IS NULL OR length(sender_label) <= 60),
  note         text CHECK (note IS NULL OR length(note) <= 200),
  file_name    text CHECK (file_name IS NULL OR length(file_name) <= 255),
  source       text NOT NULL CHECK (source IN ('whatsapp', 'intake')),
  object_key   text NOT NULL UNIQUE,
  byte_size    bigint NOT NULL CHECK (byte_size > 0),
  page_count   integer NOT NULL CHECK (page_count > 0),
  sha256       text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  stored       boolean NOT NULL DEFAULT false,
  received_at  timestamptz NOT NULL DEFAULT now(),
  expires_at   timestamptz NOT NULL DEFAULT now() + interval '1 hour'
);
CREATE INDEX IF NOT EXISTS intake_held_sender_idx ON ap.intake_held (channel_id, sender_hash, received_at);
CREATE INDEX IF NOT EXISTS intake_held_expires_idx ON ap.intake_held (expires_at);
CREATE UNIQUE INDEX IF NOT EXISTS intake_held_message_idx ON ap.intake_held (channel_id, message_id) WHERE stored;
ALTER TABLE ap.intake_held ENABLE ROW LEVEL SECURITY;

-- A WhatsApp PDF waiting for the sender's Confirm (H-26, G-47). The shop gets nothing until Confirm. stored = false
-- while the file is being written (never confirmed; the cleanup deletes its object, if any, when it expires).
-- expires_at = min(prompt_at + 1 hour, created_at + 24 hours): an unconfirmed file is deleted 1 hour after the last prompt
-- about it, never later than 24 hours after it arrived. A confirmed draft's object belongs to the order's document.
-- Rows in a final state are kept 30 days for the founder's counts, then removed by the cleanup.
CREATE TABLE IF NOT EXISTS ap.intake_drafts (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  channel_id   uuid NOT NULL REFERENCES ap.intake_channels(id),
  message_id   text NOT NULL CHECK (length(message_id) BETWEEN 1 AND 200),
  sender_hash  text NOT NULL CHECK (sender_hash ~ '^[0-9a-f]{64}$'),
  sender_label text CHECK (sender_label IS NULL OR length(sender_label) <= 60),
  shop_id      uuid NOT NULL REFERENCES ap.shops(id),
  source       text NOT NULL DEFAULT 'whatsapp' CHECK (source IN ('whatsapp', 'intake')),
  object_key   text NOT NULL UNIQUE,
  file_name    text CHECK (file_name IS NULL OR length(file_name) <= 255),
  byte_size    bigint NOT NULL CHECK (byte_size > 0),
  page_count   integer NOT NULL CHECK (page_count > 0),
  sha256       text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  copies       integer NOT NULL DEFAULT 1 CHECK (copies BETWEEN 1 AND 100),
  color        boolean NOT NULL DEFAULT false,
  duplex       boolean NOT NULL DEFAULT false,
  page_range   text CHECK (page_range IS NULL OR length(page_range) <= 200),
  note         text CHECK (note IS NULL OR length(note) <= 200),
  state        text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'changing', 'confirmed', 'cancelled', 'expired')),
  stored       boolean NOT NULL DEFAULT false,
  order_id     uuid REFERENCES ap.orders(id),
  created_at   timestamptz NOT NULL DEFAULT now(),
  prompt_at    timestamptz NOT NULL DEFAULT now(),
  expires_at   timestamptz NOT NULL DEFAULT now() + interval '1 hour',
  CHECK (expires_at <= created_at + interval '24 hours')
);
CREATE INDEX IF NOT EXISTS intake_drafts_sender_idx ON ap.intake_drafts (channel_id, sender_hash, state, prompt_at);
CREATE INDEX IF NOT EXISTS intake_drafts_open_expires_idx ON ap.intake_drafts (expires_at) WHERE state IN ('pending', 'changing');
CREATE INDEX IF NOT EXISTS intake_drafts_created_idx ON ap.intake_drafts (channel_id, created_at);
CREATE INDEX IF NOT EXISTS intake_drafts_order_idx ON ap.intake_drafts (order_id) WHERE order_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS intake_drafts_message_idx ON ap.intake_drafts (channel_id, message_id) WHERE stored;
ALTER TABLE ap.intake_drafts ENABLE ROW LEVEL SECURITY;

CREATE TABLE IF NOT EXISTS ap.intake_sender_shop (
  channel_id   uuid NOT NULL REFERENCES ap.intake_channels(id),
  sender_hash  text NOT NULL CHECK (sender_hash ~ '^[0-9a-f]{64}$'),
  shop_id      uuid NOT NULL REFERENCES ap.shops(id),
  expires_at   timestamptz NOT NULL,
  PRIMARY KEY (channel_id, sender_hash)
);
CREATE INDEX IF NOT EXISTS intake_sender_shop_expires_idx ON ap.intake_sender_shop (expires_at);
ALTER TABLE ap.intake_sender_shop ENABLE ROW LEVEL SECURITY;

ALTER TABLE ap.orders ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT 'web' CHECK (source IN ('web', 'whatsapp', 'intake'));
ALTER TABLE ap.orders ADD COLUMN IF NOT EXISTS sender_label text CHECK (sender_label IS NULL OR length(sender_label) <= 60);
ALTER TABLE ap.orders ADD COLUMN IF NOT EXISTS sender_note text CHECK (sender_note IS NULL OR length(sender_note) <= 200);

-- As 0001: the database is not exposed to browsers; remove the API roles' access anyway.
DO $$
DECLARE r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      EXECUTE format('REVOKE ALL ON ap.intake_channels, ap.intake_messages, ap.intake_held, ap.intake_sender_shop, ap.intake_drafts FROM %I', r);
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

-- ---------------------------------------------------------------- held files and a sender's current shop (H-25)
-- Starts holding a file: a row with stored = false, before the file is written. 'held_full' when this sender already
-- has p_cap files held on this channel (so held storage cannot be flooded). The per-sender lock makes the count exact.
CREATE OR REPLACE FUNCTION ap.intake_hold_begin(p_channel_id uuid, p_message_id text, p_sender_hash text, p_sender_label text,
                                                p_note text, p_file_name text, p_source text, p_object_key text,
                                                p_bytes bigint, p_pages integer, p_sha256 text, p_cap integer)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE new_id uuid;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended('intake-held|' || p_channel_id::text || '|' || p_sender_hash, 0));
  IF (SELECT count(*) FROM ap.intake_held WHERE channel_id = p_channel_id AND sender_hash = p_sender_hash
        AND expires_at > now()) >= p_cap THEN
    RETURN jsonb_build_object('result', 'held_full');
  END IF;
  INSERT INTO ap.intake_held (channel_id, message_id, sender_hash, sender_label, note, file_name, source, object_key,
                              byte_size, page_count, sha256)
  VALUES (p_channel_id, left(p_message_id, 200), p_sender_hash, NULLIF(left(btrim(p_sender_label), 60), ''),
          NULLIF(left(btrim(p_note), 200), ''), NULLIF(left(btrim(p_file_name), 255), ''), p_source, p_object_key,
          p_bytes, p_pages, p_sha256)
  RETURNING id INTO new_id;
  RETURN jsonb_build_object('result', 'ok', 'held_id', new_id);
END $$;

-- The file is in storage: the row may now be released, and the message is recorded as held (one transaction).
CREATE OR REPLACE FUNCTION ap.intake_hold_stored(p_held_id uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE h ap.intake_held%ROWTYPE;
BEGIN
  UPDATE ap.intake_held SET stored = true WHERE id = p_held_id AND NOT stored RETURNING * INTO h;
  IF FOUND THEN
    PERFORM ap.intake_record(h.channel_id, h.message_id, 'held', 'no_code', NULL);
  END IF;
END $$;

-- ---------------------------------------------------------------- drafts (H-26, G-47)
-- Starts a draft: a row with stored = false, before the file is written. 'drafts_full' when this sender already has
-- p_cap open drafts on this channel; 'shop_not_found' when the shop is gone or switched off.
CREATE OR REPLACE FUNCTION ap.intake_draft_begin(p_channel_id uuid, p_message_id text, p_sender_hash text, p_sender_label text,
                                                 p_shop_code text, p_source text, p_object_key text, p_file_name text,
                                                 p_bytes bigint, p_pages integer, p_sha256 text, p_copies integer,
                                                 p_color boolean, p_duplex boolean, p_page_range text, p_note text, p_cap integer)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE shop uuid; new_id uuid;
BEGIN
  SELECT id INTO shop FROM ap.shops WHERE code = upper(btrim(p_shop_code)) AND is_active;
  IF NOT FOUND THEN RETURN jsonb_build_object('result', 'shop_not_found'); END IF;
  PERFORM pg_advisory_xact_lock(hashtextextended('intake-draft|' || p_channel_id::text || '|' || p_sender_hash, 0));
  IF (SELECT count(*) FROM ap.intake_drafts WHERE channel_id = p_channel_id AND sender_hash = p_sender_hash
        AND state IN ('pending', 'changing') AND expires_at > now()) >= p_cap THEN
    RETURN jsonb_build_object('result', 'drafts_full');
  END IF;
  INSERT INTO ap.intake_drafts (channel_id, message_id, sender_hash, sender_label, shop_id, source, object_key, file_name,
                                byte_size, page_count, sha256, copies, color, duplex, page_range, note)
  VALUES (p_channel_id, left(p_message_id, 200), p_sender_hash, NULLIF(left(btrim(p_sender_label), 60), ''), shop, p_source,
          p_object_key, NULLIF(left(btrim(p_file_name), 255), ''), p_bytes, p_pages, p_sha256, p_copies, p_color, p_duplex,
          p_page_range, NULLIF(left(btrim(p_note), 200), ''))
  RETURNING id INTO new_id;
  RETURN jsonb_build_object('result', 'ok', 'draft_id', new_id);
END $$;

-- The file is in storage: the draft may now be confirmed, and the message is recorded as 'draft' (one transaction).
CREATE OR REPLACE FUNCTION ap.intake_draft_stored(p_draft_id uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE d ap.intake_drafts%ROWTYPE;
BEGIN
  UPDATE ap.intake_drafts SET stored = true WHERE id = p_draft_id AND NOT stored RETURNING * INTO d;
  IF FOUND THEN
    PERFORM ap.intake_record(d.channel_id, d.message_id, 'draft', NULL, NULL);
  END IF;
END $$;

-- A text with exactly one valid code: that shop is the sender's current shop on this channel for 1 hour.
CREATE OR REPLACE FUNCTION ap.intake_sender_shop_set(p_channel_id uuid, p_sender_hash text, p_shop_code text)
RETURNS boolean LANGUAGE plpgsql AS $$
DECLARE shop uuid;
BEGIN
  SELECT id INTO shop FROM ap.shops WHERE code = upper(btrim(p_shop_code)) AND is_active;
  IF NOT FOUND THEN RETURN false; END IF;
  INSERT INTO ap.intake_sender_shop (channel_id, sender_hash, shop_id, expires_at)
  VALUES (p_channel_id, p_sender_hash, shop, now() + interval '1 hour')
  ON CONFLICT (channel_id, sender_hash) DO UPDATE SET shop_id = EXCLUDED.shop_id, expires_at = EXCLUDED.expires_at;
  RETURN true;
END $$;

-- Forget the sender's current shop: they asked for a shop code that cannot be used (unknown, inactive or two codes), so
-- their next files must not go to the shop they named before (G-46: never a guessed shop).
CREATE OR REPLACE FUNCTION ap.intake_sender_shop_clear(p_channel_id uuid, p_sender_hash text) RETURNS boolean LANGUAGE sql AS $$
  WITH d AS (DELETE FROM ap.intake_sender_shop WHERE channel_id = p_channel_id AND sender_hash = p_sender_hash RETURNING 1)
  SELECT EXISTS (SELECT 1 FROM d)
$$;

-- The sender's current shop code, or NULL (none, expired, or the shop no longer takes orders).
CREATE OR REPLACE FUNCTION ap.intake_sender_shop_get(p_channel_id uuid, p_sender_hash text) RETURNS text LANGUAGE sql STABLE AS $$
  SELECT s.code FROM ap.intake_sender_shop x JOIN ap.shops s ON s.id = x.shop_id
   WHERE x.channel_id = p_channel_id AND x.sender_hash = p_sender_hash AND x.expires_at > now() AND s.is_active
$$;

-- ---------------------------------------------------------------- founder commands
-- p_kind 'whatsapp_cloud' takes p_external_id (Meta's phone_number_id, digits); 'generic' takes p_token_hash (the
-- caller generates the token, shows it once and passes only its SHA-256). p_shop_code NULL or empty: a channel with no
-- shop, which routes each file by shop code (H-25).
CREATE OR REPLACE FUNCTION ap.intake_channel_add(p_shop_code text, p_kind text, p_external_id text, p_token_hash text, p_label text)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE shop uuid; new_id uuid;
BEGIN
  IF NULLIF(btrim(p_shop_code), '') IS NOT NULL THEN
    SELECT id INTO shop FROM ap.shops WHERE code = upper(btrim(p_shop_code));
    IF NOT FOUND THEN RETURN jsonb_build_object('result', 'shop_not_found'); END IF;
  END IF;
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
  RETURN jsonb_build_object('result', 'ok', 'channel_id', new_id,
                            'shop_code', CASE WHEN shop IS NULL THEN NULL ELSE upper(btrim(p_shop_code)) END, 'kind', p_kind);
END $$;

-- Every channel (of one shop, or all when p_shop_code is NULL; a shop-less channel only in the full list), without the
-- token hash: id, shop (NULL: routes by code), kind, the WhatsApp phone_number_id (not a secret), label, on or off,
-- created, and the last 7 days' messages: accepted (jobs made), routed after hold (held files that got their shop, as a
-- job or a WhatsApp draft), held (all files held, of which still waiting and expired with no code), code texts (texts
-- that set a sender's shop), ignored (the rest; taps and typed settings are not counted); and WhatsApp drafts (H-26):
-- made in 7 days, still open, confirmed, cancelled, expired.
CREATE OR REPLACE FUNCTION ap.intake_channel_list(p_shop_code text) RETURNS jsonb LANGUAGE sql STABLE AS $$
  SELECT jsonb_build_object('result', 'ok', 'channels', COALESCE(jsonb_agg(jsonb_build_object(
           'channel_id', c.id, 'shop_code', s.code, 'kind', c.kind, 'phone_number_id', c.external_id, 'label', c.label,
           'enabled', c.enabled, 'created_at', c.created_at,
           'accepted_7d', n.accepted, 'routed_after_hold_7d', n.routed, 'held_7d', n.routed + n.waiting + n.expired,
           'held_now', n.waiting, 'expired_no_code_7d', n.expired, 'code_texts_7d', n.code_texts, 'ignored_7d', n.ignored,
           'drafts_7d', dr.total, 'drafts_open', dr.open, 'drafts_confirmed_7d', dr.confirmed,
           'drafts_cancelled_7d', dr.cancelled, 'drafts_expired_7d', dr.expired)
         ORDER BY s.code NULLS FIRST, c.created_at), '[]'::jsonb))
    FROM ap.intake_channels c LEFT JOIN ap.shops s ON s.id = c.shop_id
    CROSS JOIN LATERAL (
      SELECT count(*) FILTER (WHERE m.result = 'accepted') AS accepted,
             count(*) FILTER (WHERE m.reason = 'routed_after_hold') AS routed,
             count(*) FILTER (WHERE m.result = 'held') AS waiting,
             count(*) FILTER (WHERE m.result = 'ignored' AND m.reason = 'expired_no_code') AS expired,
             count(*) FILTER (WHERE m.result = 'ignored' AND m.reason = 'shop_code') AS code_texts,
             count(*) FILTER (WHERE m.result = 'ignored' AND m.reason IS DISTINCT FROM 'expired_no_code'
                                AND m.reason IS DISTINCT FROM 'shop_code') AS ignored
        FROM ap.intake_messages m WHERE m.channel_id = c.id AND m.received_at > now() - interval '7 days') n
    CROSS JOIN LATERAL (
      SELECT count(*) AS total,
             count(*) FILTER (WHERE d.state IN ('pending', 'changing')) AS open,
             count(*) FILTER (WHERE d.state = 'confirmed') AS confirmed,
             count(*) FILTER (WHERE d.state = 'cancelled') AS cancelled,
             count(*) FILTER (WHERE d.state = 'expired') AS expired
        FROM ap.intake_drafts d WHERE d.channel_id = c.id AND d.stored AND d.created_at > now() - interval '7 days') dr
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
