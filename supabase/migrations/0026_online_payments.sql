-- AutoPrint V4 — 0026 online payments and print mode (decisions P-1 to P-4, design in docs/PAYMENTS_DESIGN.md)
--
-- Every shop keeps working exactly as before until its "online payments" setting is switched on, and that is only
-- possible once the founder has linked the shop's own payment account (finflow_merchant_id). All shops start OFF.
--
-- The three ways a shop can work:
--   payments OFF            send -> shopkeeper approves -> prints            (unchanged)
--   payments ON, MANUAL     send -> customer pays -> shopkeeper approves -> prints
--   payments ON, AUTO       send -> customer pays -> prints with no approval
--
-- Rules that keep the promises:
--   1. PRINT GATE. A job can be approved, claimed or printed again only while its order's payment is "not_required"
--      or "paid" AND no refund has been asked for that job (ap.print_gate_open). Once money is on its way back,
--      nothing prints.
--   2. ONE CONFIRMATION, ONE AUTHORISATION. A confirmed payment moves jobs out of "awaiting_payment" once. A second,
--      late or repeated confirmation changes nothing, or (money arrived for an order that can no longer use it) asks
--      for that money to be sent back. Claiming is unchanged: one attempt per approval, a second attempt always needs
--      a person.
--   3. REFUND ONLY WHEN PRINTING IS IMPOSSIBLE OR A PERSON DECIDED. A refund is asked for when a paid job is
--      rejected, cancelled, expires unapproved, is resolved as "did not print" by a person, or has stood as failed
--      for one hour with nobody pressing "Print again". A job that is printing or needs attention is never refunded
--      automatically.
--
-- AutoPrint holds no money and talks to no payment provider (F-10, P-2): this file only records what the payment
-- service (FinFlow) confirmed, and which refunds the API must ask it for. The API verifies every confirmation
-- before calling these functions.
--
-- Timers: 20 minutes to pay after sending; 1 hour for the shopkeeper to approve, counted from the payment; an AUTO
-- job nobody picked up for 15 minutes falls back to needing approval; a failed paid job is refunded after 1 hour.
--
-- Two ways the money can reach the shop (the "rail", a shop setting copied onto each payment):
--   upi_direct   the customer pays the shop's own UPI ID from a UPI app. Nobody but the shopkeeper can see that money
--                arrive, so the customer's "I have paid" only puts the request in front of the shopkeeper
--                (ap.payment_claimed), and HIS approval is the confirmation (ap.approve_job marks the payment paid).
--                MANUAL only: nothing prints by itself on this rail. Money owed back is returned by the shopkeeper.
--   verified     a payment service confirms the money by itself (ap.payment_captured). AUTO is possible.
--
-- Safe to run twice. Order of deployment: the API in use before this file keeps working (the two functions whose
-- arguments grew have defaults for the new ones).

-- ---------------------------------------------------------------- settings and records
ALTER TABLE ap.shops ADD COLUMN IF NOT EXISTS online_payments boolean NOT NULL DEFAULT false;
ALTER TABLE ap.shops ADD COLUMN IF NOT EXISTS print_mode text NOT NULL DEFAULT 'manual';
ALTER TABLE ap.shops ADD COLUMN IF NOT EXISTS finflow_merchant_id text;
ALTER TABLE ap.shops ADD COLUMN IF NOT EXISTS payment_rail text;
ALTER TABLE ap.shops ADD COLUMN IF NOT EXISTS upi_vpa text;                 -- shown back to the shopkeeper; the payment service holds the one that is used
ALTER TABLE ap.shops ADD COLUMN IF NOT EXISTS upi_payee_name text;
ALTER TABLE ap.shops DROP CONSTRAINT IF EXISTS shops_payment_rail_check;
ALTER TABLE ap.shops ADD CONSTRAINT shops_payment_rail_check CHECK (payment_rail IN ('upi_direct', 'verified'));
ALTER TABLE ap.shops DROP CONSTRAINT IF EXISTS shops_print_mode_check;
ALTER TABLE ap.shops ADD CONSTRAINT shops_print_mode_check
  CHECK (print_mode IN ('manual', 'auto') AND (print_mode = 'manual' OR (online_payments AND payment_rail = 'verified')));
ALTER TABLE ap.shops DROP CONSTRAINT IF EXISTS shops_online_payments_check;
ALTER TABLE ap.shops ADD CONSTRAINT shops_online_payments_check
  CHECK (NOT online_payments OR (length(btrim(finflow_merchant_id)) BETWEEN 1 AND 100 AND payment_rail IS NOT NULL));

-- what the shop's settings were when the order was sent: a later change never alters an order on its way
ALTER TABLE ap.orders ADD COLUMN IF NOT EXISTS print_mode text NOT NULL DEFAULT 'manual';

ALTER TABLE ap.payments ADD COLUMN IF NOT EXISTS merchant_id text;
ALTER TABLE ap.payments ADD COLUMN IF NOT EXISTS attempt integer NOT NULL DEFAULT 0;
ALTER TABLE ap.payments ADD COLUMN IF NOT EXISTS paid_at timestamptz;
ALTER TABLE ap.payments ADD COLUMN IF NOT EXISTS failed_at timestamptz;
ALTER TABLE ap.payments ADD COLUMN IF NOT EXISTS rail text;                 -- the shop's rail when the order was sent
ALTER TABLE ap.payments ADD COLUMN IF NOT EXISTS claimed_at timestamptz;    -- upi_direct: the customer said "I have paid"
CREATE INDEX IF NOT EXISTS payments_paid_idx ON ap.payments (paid_at) WHERE mode = 'finflow' AND paid_at IS NOT NULL;

-- true while a job was approved by a confirmed payment and not by a person
ALTER TABLE ap.jobs ADD COLUMN IF NOT EXISTS auto_approved boolean NOT NULL DEFAULT false;
CREATE INDEX IF NOT EXISTS jobs_auto_approved_idx ON ap.jobs (approved_at) WHERE auto_approved;

-- every payment reference the payment service gave us for an order (a customer may try again after a failure)
CREATE TABLE IF NOT EXISTS ap.payment_attempts (
  external_ref text PRIMARY KEY CHECK (length(external_ref) BETWEEN 1 AND 100),
  payment_id   uuid NOT NULL REFERENCES ap.payments(id),
  attempt      integer NOT NULL,
  created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS payment_attempts_payment_idx ON ap.payment_attempts (payment_id);
ALTER TABLE ap.payment_attempts ENABLE ROW LEVEL SECURITY;

-- one row per confirmation that was acted on, so the same one is never acted on twice. No body is kept.
CREATE TABLE IF NOT EXISTS ap.payment_events (
  event_id    text PRIMARY KEY CHECK (length(event_id) BETWEEN 1 AND 200),
  type        text NOT NULL,
  outcome     text NOT NULL,
  received_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE ap.payment_events ENABLE ROW LEVEL SECURITY;

-- money that must go back. job_id set: the price of that one file. job_id NULL: a whole payment that arrived for an
-- order that could not use it (too late, or paid twice); payment_ref says which payment.
CREATE TABLE IF NOT EXISTS ap.refunds (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  payment_id    uuid NOT NULL REFERENCES ap.payments(id),
  order_id      uuid NOT NULL REFERENCES ap.orders(id),
  job_id        uuid REFERENCES ap.jobs(id),
  payment_ref   text NOT NULL,
  amount_paise  integer NOT NULL CHECK (amount_paise > 0),
  reason        text NOT NULL,
  status        text NOT NULL DEFAULT 'requested' CHECK (status IN ('requested', 'sent', 'succeeded', 'failed')),
  external_ref  text,
  send_tries    integer NOT NULL DEFAULT 0,
  requested_at  timestamptz NOT NULL DEFAULT now(),
  sent_at       timestamptz,
  finished_at   timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS refunds_one_per_job ON ap.refunds (job_id) WHERE job_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS refunds_one_per_stray_payment ON ap.refunds (payment_ref) WHERE job_id IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS refunds_external_ref ON ap.refunds (external_ref) WHERE external_ref IS NOT NULL;
CREATE INDEX IF NOT EXISTS refunds_order_idx ON ap.refunds (order_id);
CREATE INDEX IF NOT EXISTS refunds_to_send_idx ON ap.refunds (requested_at) WHERE status = 'requested';
ALTER TABLE ap.refunds ENABLE ROW LEVEL SECURITY;

DO $$
DECLARE r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      EXECUTE format('REVOKE ALL ON ap.payment_attempts, ap.payment_events, ap.refunds FROM %I', r);
    END IF;
  END LOOP;
END $$;

INSERT INTO ap.allowed_transitions (entity, from_status, to_status, actor) VALUES
  ('job', 'awaiting_payment', 'awaiting_approval', 'system'),   -- payment confirmed, shop approves (MANUAL)
  ('job', 'awaiting_payment', 'approved',          'system'),   -- payment confirmed, prints by itself (AUTO)
  ('job', 'awaiting_payment', 'cancelled',         'customer'),
  ('job', 'awaiting_payment', 'expired',           'system'),   -- not paid in time
  ('job', 'approved',         'awaiting_approval', 'system')    -- AUTO job nobody picked up: a person must approve
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------- the print gate and refunds
CREATE OR REPLACE FUNCTION ap.print_gate_open(p_order_id uuid, p_job_id uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT COALESCE((SELECT p.status IN ('not_required', 'paid') FROM ap.payments p WHERE p.order_id = p_order_id), true)
     AND NOT EXISTS (SELECT 1 FROM ap.refunds r WHERE r.job_id = p_job_id)
$$;

-- Asks for the price of one file to go back. Does nothing unless the order was paid online, and nothing the second
-- time. The API sends the request to the payment service afterwards (ap.refunds_to_send).
CREATE OR REPLACE FUNCTION ap.request_refund(p_job_id uuid, p_reason text) RETURNS void LANGUAGE plpgsql AS $$
DECLARE r ap.refunds%ROWTYPE; shop uuid;
BEGIN
  INSERT INTO ap.refunds (payment_id, order_id, job_id, payment_ref, amount_paise, reason)
  SELECT p.id, j.order_id, j.id, p.external_ref, qi.amount_paise, p_reason
    FROM ap.jobs j
    JOIN ap.payments p ON p.order_id = j.order_id
    JOIN ap.quote_items qi ON qi.id = j.quote_item_id
   WHERE j.id = p_job_id AND p.mode = 'finflow' AND p.status = 'paid' AND p.external_ref IS NOT NULL AND qi.amount_paise > 0
  ON CONFLICT DO NOTHING
  RETURNING * INTO r;
  IF r.id IS NULL THEN RETURN; END IF;
  SELECT shop_id INTO shop FROM ap.jobs WHERE id = p_job_id;
  PERFORM ap.log_event('refund.requested', 'system', NULL, shop, r.order_id, r.job_id, NULL,
                       jsonb_build_object('refund_id', r.id, 'amount_paise', r.amount_paise, 'reason', p_reason));
END $$;

CREATE OR REPLACE FUNCTION ap.jobs_refund_when_ended() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  PERFORM ap.request_refund(NEW.id, NEW.status::text);
  RETURN NULL;
END $$;

-- rejected, cancelled, expired: printing is impossible. needs_attention -> failed: a person said it did not print.
-- A job the shop computer reported as failed waits one hour for "Print again" first (ap.sweep).
DROP TRIGGER IF EXISTS jobs_refund_when_ended ON ap.jobs;
CREATE TRIGGER jobs_refund_when_ended AFTER UPDATE OF status ON ap.jobs FOR EACH ROW
  WHEN (OLD.status IS DISTINCT FROM NEW.status
        AND (NEW.status::text IN ('rejected', 'cancelled', 'expired')
             OR (NEW.status::text = 'failed' AND OLD.status::text = 'needs_attention')))
  EXECUTE FUNCTION ap.jobs_refund_when_ended();

CREATE OR REPLACE FUNCTION ap.refunds_to_send(p_limit integer DEFAULT 20)
RETURNS TABLE (refund_id uuid, payment_ref text, amount_paise integer, reason text) LANGUAGE sql STABLE AS $$
  SELECT id, payment_ref, amount_paise, reason FROM ap.refunds WHERE status = 'requested' ORDER BY requested_at, id LIMIT p_limit
$$;

-- The payment service accepted the refund request (p_external_ref is its reference), or could not be reached /
-- refused it (p_external_ref NULL). After 30 tries (about half an hour while a shop computer is on) it is marked
-- failed and a person has to settle it.
CREATE OR REPLACE FUNCTION ap.refund_sent(p_refund_id uuid, p_external_ref text) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE r ap.refunds%ROWTYPE; shop uuid;
BEGIN
  SELECT * INTO r FROM ap.refunds WHERE id = p_refund_id FOR UPDATE;
  IF NOT FOUND OR r.status <> 'requested' THEN RETURN jsonb_build_object('result', 'ok', 'idempotent', true); END IF;
  SELECT shop_id INTO shop FROM ap.orders WHERE id = r.order_id;
  IF p_external_ref IS NOT NULL THEN
    UPDATE ap.refunds SET status = 'sent', external_ref = left(p_external_ref, 100), sent_at = now(), send_tries = send_tries + 1 WHERE id = r.id;
    PERFORM ap.log_event('refund.sent', 'system', NULL, shop, r.order_id, r.job_id, NULL, jsonb_build_object('refund_id', r.id));
  ELSIF r.send_tries + 1 >= 30 THEN
    UPDATE ap.refunds SET status = 'failed', finished_at = now(), send_tries = send_tries + 1 WHERE id = r.id;
    PERFORM ap.log_event('refund.failed', 'system', NULL, shop, r.order_id, r.job_id, NULL,
                         jsonb_build_object('refund_id', r.id, 'reason', 'could_not_be_sent'));
  ELSE
    UPDATE ap.refunds SET send_tries = send_tries + 1 WHERE id = r.id;
  END IF;
  RETURN jsonb_build_object('result', 'ok');
END $$;

-- The payment service says a refund reached the customer, or failed. Found by its reference or by our own id.
CREATE OR REPLACE FUNCTION ap.refund_result(p_event_id text, p_external_ref text, p_refund_id uuid, p_succeeded boolean)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE r ap.refunds%ROWTYPE; p ap.payments%ROWTYPE; shop uuid; ord uuid;
BEGIN
  IF EXISTS (SELECT 1 FROM ap.payment_events WHERE event_id = p_event_id) THEN
    RETURN jsonb_build_object('result', 'ok', 'idempotent', true);
  END IF;
  SELECT order_id INTO ord FROM ap.refunds WHERE (p_external_ref IS NOT NULL AND external_ref = p_external_ref) OR id = p_refund_id LIMIT 1;
  IF NOT FOUND THEN RETURN jsonb_build_object('result', 'try_again'); END IF;   -- not recorded: it may be sent again
  PERFORM 1 FROM ap.orders WHERE id = ord FOR UPDATE;
  SELECT * INTO r FROM ap.refunds WHERE (p_external_ref IS NOT NULL AND external_ref = p_external_ref) OR id = p_refund_id LIMIT 1 FOR UPDATE;
  INSERT INTO ap.payment_events (event_id, type, outcome)
  VALUES (p_event_id, CASE WHEN p_succeeded THEN 'refund.succeeded' ELSE 'refund.failed' END, 'applied') ON CONFLICT DO NOTHING;
  IF r.status IN ('succeeded', 'failed') THEN RETURN jsonb_build_object('result', 'ok', 'idempotent', true); END IF;
  SELECT shop_id INTO shop FROM ap.orders WHERE id = r.order_id;
  UPDATE ap.refunds SET status = CASE WHEN p_succeeded THEN 'succeeded' ELSE 'failed' END, finished_at = now() WHERE id = r.id;
  PERFORM ap.log_event(CASE WHEN p_succeeded THEN 'refund.succeeded' ELSE 'refund.failed' END, 'system', NULL, shop,
                       r.order_id, r.job_id, NULL, jsonb_build_object('refund_id', r.id, 'amount_paise', r.amount_paise));
  -- every file's price has gone back: the payment as a whole is refunded
  SELECT * INTO p FROM ap.payments WHERE id = r.payment_id FOR UPDATE;
  IF p_succeeded AND p.status = 'paid' AND p.amount_paise <= COALESCE(
       (SELECT sum(x.amount_paise) FROM ap.refunds x WHERE x.payment_id = p.id AND x.job_id IS NOT NULL AND x.status = 'succeeded'), 0) THEN
    UPDATE ap.payments SET status = 'refunded', updated_at = now() WHERE id = p.id;
  END IF;
  RETURN jsonb_build_object('result', 'ok');
END $$;

-- ---------------------------------------------------------------- sending an order
-- The text of 0019, plus: a shop with online payments on (and a total above zero) gets jobs that wait for the
-- payment, a payment in state "pending", and 20 minutes to pay instead of the 1 hour to approve.
CREATE OR REPLACE FUNCTION ap.submit_order(p_order_id uuid, p_quote_id uuid) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE o ap.orders%ROWTYPE; q ap.quotes%ROWTYPE; sh ap.shops%ROWTYPE; job_ids jsonb; waiting integer; adding integer;
        pay ap.payments%ROWTYPE; online boolean;
        max_waiting constant integer := 150;
BEGIN
  SELECT * INTO o FROM ap.orders WHERE id = p_order_id FOR UPDATE;
  IF NOT FOUND OR o.access_until <= now() THEN RETURN jsonb_build_object('result', 'order_not_found'); END IF;
  SELECT * INTO q FROM ap.quotes WHERE id = p_quote_id AND order_id = o.id FOR UPDATE;
  IF NOT FOUND THEN RETURN jsonb_build_object('result', 'quote_not_found'); END IF;
  IF o.status = 'submitted' AND q.accepted_at IS NOT NULL THEN
    SELECT jsonb_agg(id ORDER BY created_at, id) INTO job_ids FROM ap.jobs WHERE order_id = o.id;
    SELECT * INTO pay FROM ap.payments WHERE order_id = o.id;
    RETURN jsonb_build_object('result', 'ok', 'idempotent', true, 'job_ids', job_ids, 'expires_at', o.expires_at,
                              'payment_mode', pay.mode, 'payment_status', pay.status, 'amount_paise', pay.amount_paise);
  END IF;
  IF o.status <> 'draft' THEN RETURN jsonb_build_object('result', 'order_not_draft', 'status', o.status); END IF;
  IF o.expires_at <= now() THEN RETURN jsonb_build_object('result', 'order_expired'); END IF;

  SELECT count(*) INTO adding FROM ap.quote_items WHERE quote_id = q.id;
  SELECT count(*) INTO waiting FROM ap.jobs WHERE shop_id = o.shop_id AND status = 'awaiting_approval';
  IF waiting + adding > max_waiting THEN
    RETURN jsonb_build_object('result', 'shop_not_accepting', 'reason', 'queue_full');
  END IF;

  SELECT * INTO sh FROM ap.shops WHERE id = o.shop_id;
  online := sh.online_payments AND sh.finflow_merchant_id IS NOT NULL AND sh.payment_rail IS NOT NULL AND q.total_paise > 0;

  UPDATE ap.quotes SET accepted_at = now() WHERE id = q.id;
  IF online THEN
    INSERT INTO ap.jobs (order_id, shop_id, document_id, quote_item_id, status)
    SELECT o.id, o.shop_id, qi.document_id, qi.id, 'awaiting_payment' FROM ap.quote_items qi WHERE qi.quote_id = q.id;
    INSERT INTO ap.payments (order_id, amount_paise, mode, status, merchant_id, rail)
    VALUES (o.id, q.total_paise, 'finflow', 'pending', sh.finflow_merchant_id, sh.payment_rail) RETURNING * INTO pay;
    UPDATE ap.orders SET status = 'submitted', submitted_at = now(), expires_at = now() + interval '20 minutes',
           print_mode = sh.print_mode, updated_at = now()
    WHERE id = o.id RETURNING * INTO o;
  ELSE
    INSERT INTO ap.jobs (order_id, shop_id, document_id, quote_item_id)
    SELECT o.id, o.shop_id, qi.document_id, qi.id FROM ap.quote_items qi WHERE qi.quote_id = q.id;
    INSERT INTO ap.payments (order_id, amount_paise) VALUES (o.id, q.total_paise) RETURNING * INTO pay;
    UPDATE ap.orders SET status = 'submitted', submitted_at = now(), expires_at = now() + interval '1 hour', updated_at = now()
    WHERE id = o.id RETURNING * INTO o;
  END IF;
  PERFORM ap.refresh_retention(o.id);
  SELECT jsonb_agg(id ORDER BY created_at, id) INTO job_ids FROM ap.jobs WHERE order_id = o.id;
  PERFORM ap.log_event('order.submitted', 'customer', NULL, o.shop_id, o.id, NULL, NULL,
                       jsonb_build_object('quote_id', q.id, 'jobs', jsonb_array_length(job_ids), 'total_paise', q.total_paise,
                                          'online_payment', online));
  RETURN jsonb_build_object('result', 'ok', 'job_ids', job_ids, 'expires_at', o.expires_at,
                            'payment_mode', pay.mode, 'payment_status', pay.status, 'amount_paise', pay.amount_paise);
END $$;

-- ---------------------------------------------------------------- paying
-- The customer pressed "Pay". Answers with what the API needs to open (or continue) a payment at the payment
-- service. Safe to call again: the same attempt number is given until that attempt has failed, so the payment
-- service returns the same payment and never makes a second one.
CREATE OR REPLACE FUNCTION ap.payment_start(p_order_id uuid, p_online_seconds integer DEFAULT 45) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE o ap.orders%ROWTYPE; p ap.payments%ROWTYPE; q ap.quotes%ROWTYPE; items jsonb;
BEGIN
  SELECT * INTO o FROM ap.orders WHERE id = p_order_id FOR UPDATE;
  IF NOT FOUND OR o.access_until <= now() THEN RETURN jsonb_build_object('result', 'order_not_found'); END IF;
  SELECT * INTO p FROM ap.payments WHERE order_id = o.id FOR UPDATE;
  IF NOT FOUND OR p.mode <> 'finflow' OR p.status IN ('paid', 'refunded') THEN
    RETURN jsonb_build_object('result', 'payment_not_needed');
  END IF;
  IF o.status <> 'submitted' OR o.expires_at IS NULL OR o.expires_at <= now()
     OR NOT EXISTS (SELECT 1 FROM ap.jobs WHERE order_id = o.id AND status = 'awaiting_payment') THEN
    RETURN jsonb_build_object('result', 'payment_too_late');
  END IF;
  -- AUTO prints with nobody approving: do not take money while no shop computer is on
  IF o.print_mode = 'auto' AND NOT EXISTS (SELECT 1 FROM ap.devices d WHERE d.shop_id = o.shop_id AND d.status = 'active'
                                              AND d.last_seen_at > now() - make_interval(secs => p_online_seconds)) THEN
    RETURN jsonb_build_object('result', 'shop_not_ready');
  END IF;
  IF p.status = 'failed' OR p.attempt = 0 THEN                -- first try, or a new try after a failed one
    UPDATE ap.payments SET status = 'pending', attempt = attempt + 1, external_ref = NULL, failed_at = NULL, updated_at = now()
     WHERE id = p.id RETURNING * INTO p;
  END IF;
  SELECT * INTO q FROM ap.quotes WHERE order_id = o.id AND accepted_at IS NOT NULL;
  SELECT jsonb_agg(jsonb_build_object('document_id', qi.document_id, 'copies', qi.copies, 'color', qi.color, 'duplex', qi.duplex,
                                      'page_range', qi.page_range, 'amount_paise', qi.amount_paise) ORDER BY qi.document_id)
    INTO items FROM ap.quote_items qi WHERE qi.quote_id = q.id;
  RETURN jsonb_build_object('result', 'ok', 'payment_id', p.id, 'attempt', p.attempt, 'amount_paise', p.amount_paise,
                            'merchant_id', p.merchant_id, 'quote_id', q.id, 'quote_items', items, 'pay_by', o.expires_at,
                            'external_ref', p.external_ref, 'short_code', o.short_code);
END $$;

-- Remembers the payment service's reference for this attempt, so its confirmation can be matched to the order.
CREATE OR REPLACE FUNCTION ap.payment_attach(p_order_id uuid, p_attempt integer, p_external_ref text) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE p ap.payments%ROWTYPE;
BEGIN
  PERFORM 1 FROM ap.orders WHERE id = p_order_id FOR UPDATE;
  SELECT * INTO p FROM ap.payments WHERE order_id = p_order_id FOR UPDATE;
  IF NOT FOUND OR p.mode <> 'finflow' THEN RETURN jsonb_build_object('result', 'payment_not_needed'); END IF;
  INSERT INTO ap.payment_attempts (external_ref, payment_id, attempt) VALUES (p_external_ref, p.id, p_attempt) ON CONFLICT DO NOTHING;
  UPDATE ap.payments SET external_ref = p_external_ref, updated_at = now()
   WHERE id = p.id AND status = 'pending' AND attempt = p_attempt AND external_ref IS NULL;
  RETURN jsonb_build_object('result', 'ok');
END $$;

-- upi_direct only: the customer pressed "I have paid" on the payment page. That proves nothing, so the payment stays
-- "pending" and nothing can print; the request is now shown to the shopkeeper, who has the usual hour to look at his
-- own UPI app and approve (which confirms the payment, see ap.approve_job) or reject.
CREATE OR REPLACE FUNCTION ap.payment_claimed(p_event_id text, p_external_ref text) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE pa ap.payment_attempts%ROWTYPE; p ap.payments%ROWTYPE; o ap.orders%ROWTYPE; moved integer;
BEGIN
  IF EXISTS (SELECT 1 FROM ap.payment_events WHERE event_id = p_event_id) THEN
    RETURN jsonb_build_object('result', 'ok', 'idempotent', true);
  END IF;
  SELECT * INTO pa FROM ap.payment_attempts WHERE external_ref = p_external_ref;
  IF NOT FOUND THEN RETURN jsonb_build_object('result', 'try_again'); END IF;
  SELECT * INTO o FROM ap.orders WHERE id = (SELECT order_id FROM ap.payments WHERE id = pa.payment_id) FOR UPDATE;
  SELECT * INTO p FROM ap.payments WHERE id = pa.payment_id FOR UPDATE;
  IF p.rail = 'upi_direct' AND p.status = 'pending' AND p.external_ref = p_external_ref AND p.claimed_at IS NULL
     AND o.status = 'submitted' AND EXISTS (SELECT 1 FROM ap.jobs WHERE order_id = o.id AND status = 'awaiting_payment') THEN
    UPDATE ap.payments SET claimed_at = now(), updated_at = now() WHERE id = p.id;
    UPDATE ap.jobs SET status = 'awaiting_approval', updated_at = now() WHERE order_id = o.id AND status = 'awaiting_payment';
    GET DIAGNOSTICS moved = ROW_COUNT;
    UPDATE ap.orders SET expires_at = now() + interval '1 hour', updated_at = now() WHERE id = o.id;
    INSERT INTO ap.payment_events (event_id, type, outcome) VALUES (p_event_id, 'payment.claimed', 'applied') ON CONFLICT DO NOTHING;
    PERFORM ap.log_event('payment.claimed', 'customer', NULL, o.shop_id, o.id, NULL, NULL, jsonb_build_object('jobs', moved));
    RETURN jsonb_build_object('result', 'ok', 'applied', true);
  END IF;
  INSERT INTO ap.payment_events (event_id, type, outcome) VALUES (p_event_id, 'payment.claimed', 'ignored') ON CONFLICT DO NOTHING;
  RETURN jsonb_build_object('result', 'ok', 'applied', false);
END $$;

-- The payment service confirmed that money was captured. The API has already verified where the message came from;
-- this function checks that it is the payment we asked for (order, quote, amount, currency, shop account) and then
-- makes the one legal move, or none. Answers "ok" for everything that must not be sent again, "try_again" only for
-- a reference we do not know yet (the confirmation overtook our own note of the reference).
CREATE OR REPLACE FUNCTION ap.payment_captured(p_event_id text, p_external_ref text, p_order_id uuid, p_quote_id uuid,
                                               p_amount_paise integer, p_currency text, p_merchant_id text)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE pa ap.payment_attempts%ROWTYPE; p ap.payments%ROWTYPE; o ap.orders%ROWTYPE; q_id uuid; moved integer; why text;
BEGIN
  IF EXISTS (SELECT 1 FROM ap.payment_events WHERE event_id = p_event_id) THEN
    RETURN jsonb_build_object('result', 'ok', 'idempotent', true);
  END IF;
  SELECT * INTO pa FROM ap.payment_attempts WHERE external_ref = p_external_ref;
  IF NOT FOUND THEN RETURN jsonb_build_object('result', 'try_again'); END IF;
  SELECT * INTO o FROM ap.orders WHERE id = (SELECT order_id FROM ap.payments WHERE id = pa.payment_id) FOR UPDATE;
  SELECT * INTO p FROM ap.payments WHERE id = pa.payment_id FOR UPDATE;
  IF EXISTS (SELECT 1 FROM ap.payment_events WHERE event_id = p_event_id) THEN      -- the same message, at the same moment
    RETURN jsonb_build_object('result', 'ok', 'idempotent', true);
  END IF;
  SELECT id INTO q_id FROM ap.quotes WHERE order_id = o.id AND accepted_at IS NOT NULL;

  IF p_order_id IS DISTINCT FROM o.id OR p_quote_id IS DISTINCT FROM q_id OR p_amount_paise IS DISTINCT FROM p.amount_paise
     OR p_currency IS DISTINCT FROM 'INR' OR p_merchant_id IS DISTINCT FROM p.merchant_id THEN
    INSERT INTO ap.payment_events (event_id, type, outcome) VALUES (p_event_id, 'payment.captured', 'mismatch');
    PERFORM ap.log_event('payment.mismatch', 'system', NULL, o.shop_id, o.id, NULL, NULL,
                         jsonb_build_object('order', p_order_id IS DISTINCT FROM o.id, 'quote', p_quote_id IS DISTINCT FROM q_id,
                                            'amount', p_amount_paise IS DISTINCT FROM p.amount_paise,
                                            'currency', p_currency IS DISTINCT FROM 'INR', 'merchant', p_merchant_id IS DISTINCT FROM p.merchant_id));
    RETURN jsonb_build_object('result', 'ok', 'applied', false, 'mismatch', true);
  END IF;

  IF p.status = 'paid' AND p.external_ref = p_external_ref THEN                      -- told twice, by two routes
    INSERT INTO ap.payment_events (event_id, type, outcome) VALUES (p_event_id, 'payment.captured', 'already_paid');
    RETURN jsonb_build_object('result', 'ok', 'idempotent', true);
  END IF;

  IF p.status IN ('pending', 'failed') AND o.status = 'submitted'
     AND EXISTS (SELECT 1 FROM ap.jobs WHERE order_id = o.id AND status = 'awaiting_payment') THEN
    UPDATE ap.payments SET status = 'paid', paid_at = now(), failed_at = NULL, external_ref = p_external_ref, updated_at = now() WHERE id = p.id;
    IF o.print_mode = 'auto' THEN
      UPDATE ap.jobs SET status = 'approved', approved_at = now(), auto_approved = true, updated_at = now()
       WHERE order_id = o.id AND status = 'awaiting_payment';
      GET DIAGNOSTICS moved = ROW_COUNT;
      UPDATE ap.orders SET expires_at = NULL, updated_at = now() WHERE id = o.id;
    ELSE
      UPDATE ap.jobs SET status = 'awaiting_approval', updated_at = now() WHERE order_id = o.id AND status = 'awaiting_payment';
      GET DIAGNOSTICS moved = ROW_COUNT;
      UPDATE ap.orders SET expires_at = now() + interval '1 hour', updated_at = now() WHERE id = o.id;
    END IF;
    INSERT INTO ap.payment_events (event_id, type, outcome) VALUES (p_event_id, 'payment.captured', 'applied');
    PERFORM ap.log_event('payment.paid', 'system', NULL, o.shop_id, o.id, NULL, NULL,
                         jsonb_build_object('amount_paise', p.amount_paise, 'print_mode', o.print_mode, 'jobs', moved));
    RETURN jsonb_build_object('result', 'ok', 'applied', true, 'print_mode', o.print_mode);
  END IF;

  -- Money arrived for an order that cannot use it: too late (not paid in time, cancelled) or a second payment.
  -- Nothing prints because of it; the whole amount goes back.
  why := CASE WHEN p.status IN ('paid', 'refunded') THEN 'duplicate_payment' ELSE 'late_payment' END;
  INSERT INTO ap.refunds (payment_id, order_id, job_id, payment_ref, amount_paise, reason)
  VALUES (p.id, o.id, NULL, p_external_ref, p_amount_paise, why) ON CONFLICT DO NOTHING;
  INSERT INTO ap.payment_events (event_id, type, outcome) VALUES (p_event_id, 'payment.captured', why);
  PERFORM ap.log_event('payment.' || why, 'system', NULL, o.shop_id, o.id, NULL, NULL, jsonb_build_object('amount_paise', p_amount_paise));
  RETURN jsonb_build_object('result', 'ok', 'applied', false, 'refund', why);
END $$;

-- The payment service says this attempt failed. The customer may try again until the time to pay runs out.
CREATE OR REPLACE FUNCTION ap.payment_failed(p_event_id text, p_external_ref text) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE pa ap.payment_attempts%ROWTYPE; p ap.payments%ROWTYPE; o ap.orders%ROWTYPE;
BEGIN
  IF EXISTS (SELECT 1 FROM ap.payment_events WHERE event_id = p_event_id) THEN
    RETURN jsonb_build_object('result', 'ok', 'idempotent', true);
  END IF;
  SELECT * INTO pa FROM ap.payment_attempts WHERE external_ref = p_external_ref;
  IF NOT FOUND THEN RETURN jsonb_build_object('result', 'try_again'); END IF;
  SELECT * INTO o FROM ap.orders WHERE id = (SELECT order_id FROM ap.payments WHERE id = pa.payment_id) FOR UPDATE;
  SELECT * INTO p FROM ap.payments WHERE id = pa.payment_id FOR UPDATE;
  INSERT INTO ap.payment_events (event_id, type, outcome)
  VALUES (p_event_id, 'payment.failed', CASE WHEN p.status = 'pending' AND p.external_ref = p_external_ref THEN 'applied' ELSE 'ignored' END)
  ON CONFLICT DO NOTHING;
  IF p.status = 'pending' AND p.external_ref = p_external_ref THEN
    UPDATE ap.payments SET status = 'failed', failed_at = now(), updated_at = now() WHERE id = p.id;
    PERFORM ap.log_event('payment.failed', 'system', NULL, o.shop_id, o.id, NULL, NULL, jsonb_build_object('attempt', p.attempt));
    RETURN jsonb_build_object('result', 'ok', 'applied', true);
  END IF;
  RETURN jsonb_build_object('result', 'ok', 'applied', false);
END $$;

-- ---------------------------------------------------------------- existing functions that must know about payment
-- 0002 plus "awaiting_payment" as a state that is still open.
CREATE OR REPLACE FUNCTION ap.close_order_if_done(p_order_id uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE o ap.orders%ROWTYPE; live integer; any_job integer;
BEGIN
  SELECT * INTO o FROM ap.orders WHERE id = p_order_id FOR UPDATE;
  IF NOT FOUND OR o.status <> 'submitted' THEN RETURN; END IF;
  SELECT count(*) FILTER (WHERE status IN ('awaiting_payment','awaiting_approval','approved','printing','needs_attention')),
         count(*) INTO live, any_job FROM ap.jobs WHERE order_id = p_order_id;
  IF any_job > 0 AND live = 0 THEN
    UPDATE ap.orders SET status = 'closed', closed_at = now(), expires_at = NULL, updated_at = now() WHERE id = p_order_id;
    -- a payment nobody confirmed (the shopkeeper rejected a "customer says paid" request) ends with the order
    UPDATE ap.payments SET status = 'failed', failed_at = now(), updated_at = now()
     WHERE order_id = p_order_id AND mode = 'finflow' AND status = 'pending';
    PERFORM ap.refresh_retention(p_order_id);
    PERFORM ap.log_event('order.closed', 'system', NULL, o.shop_id, o.id, NULL, NULL);
  END IF;
END $$;

-- 0002 plus: an order that waits for payment can be cancelled; a payment that was still open is closed, and the
-- answer carries its reference so the API can also close it at the payment service. Jobs of a PAID order that are
-- cancelled here get their refund from the trigger above.
CREATE OR REPLACE FUNCTION ap.cancel_order(p_order_id uuid) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE o ap.orders%ROWTYPE; started integer; void_ref text;
BEGIN
  SELECT * INTO o FROM ap.orders WHERE id = p_order_id FOR UPDATE;
  IF NOT FOUND OR o.access_until <= now() THEN RETURN jsonb_build_object('result', 'order_not_found'); END IF;
  IF o.status = 'cancelled' THEN RETURN jsonb_build_object('result', 'ok', 'idempotent', true); END IF;
  IF o.status NOT IN ('draft', 'submitted') THEN RETURN jsonb_build_object('result', 'order_not_cancellable', 'status', o.status); END IF;
  PERFORM 1 FROM ap.jobs WHERE order_id = o.id FOR UPDATE;
  SELECT count(*) INTO started FROM ap.jobs
   WHERE order_id = o.id AND status NOT IN ('awaiting_payment', 'awaiting_approval', 'approved', 'rejected', 'cancelled', 'expired');
  IF started > 0 OR EXISTS (SELECT 1 FROM ap.jobs WHERE order_id = o.id AND current_attempt_id IS NOT NULL) THEN
    RETURN jsonb_build_object('result', 'too_late');
  END IF;
  UPDATE ap.jobs SET status = 'cancelled', updated_at = now()
   WHERE order_id = o.id AND status IN ('awaiting_payment', 'awaiting_approval', 'approved');
  UPDATE ap.payments SET status = 'failed', failed_at = now(), updated_at = now()
   WHERE order_id = o.id AND mode = 'finflow' AND status = 'pending' RETURNING external_ref INTO void_ref;
  UPDATE ap.orders SET status = 'cancelled', closed_at = now(), expires_at = NULL, updated_at = now() WHERE id = o.id;
  PERFORM ap.refresh_retention(o.id);
  PERFORM ap.log_event('order.cancelled', 'customer', NULL, o.shop_id, o.id, NULL, NULL);
  RETURN jsonb_build_object('result', 'ok', 'void_ref', void_ref);
END $$;

-- 0002 plus the print gate. On the upi_direct rail the shopkeeper's approval of a "customer says paid" request IS the
-- confirmation that the money arrived: he is the only one who can see it. The payment becomes "paid" here, by his
-- word, and the answer carries its reference (confirm_ref) so the API can tell the payment service.
CREATE OR REPLACE FUNCTION ap.approve_job(p_job_id uuid, p_device_id uuid) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE d ap.devices%ROWTYPE; j ap.jobs%ROWTYPE; o ap.orders%ROWTYPE; confirm_ref text;
BEGIN
  SELECT * INTO d FROM ap.devices WHERE id = p_device_id AND status = 'active';
  IF NOT FOUND THEN RETURN jsonb_build_object('result', 'unauthorized'); END IF;
  SELECT * INTO o FROM ap.orders WHERE id = (SELECT order_id FROM ap.jobs WHERE id = p_job_id) FOR UPDATE;
  SELECT * INTO j FROM ap.jobs WHERE id = p_job_id FOR UPDATE;
  IF NOT FOUND OR j.shop_id <> d.shop_id THEN RETURN jsonb_build_object('result', 'job_not_found'); END IF;
  IF j.status = 'approved' THEN RETURN jsonb_build_object('result', 'ok', 'idempotent', true); END IF;
  IF j.status <> 'awaiting_approval' THEN RETURN jsonb_build_object('result', 'not_actionable', 'status', j.status); END IF;
  IF o.expires_at IS NOT NULL AND o.expires_at <= now() THEN RETURN jsonb_build_object('result', 'order_expired'); END IF;
  UPDATE ap.payments SET status = 'paid', paid_at = now(), updated_at = now()
   WHERE order_id = o.id AND mode = 'finflow' AND rail = 'upi_direct' AND status = 'pending' AND claimed_at IS NOT NULL
  RETURNING external_ref INTO confirm_ref;
  IF FOUND THEN
    PERFORM ap.log_event('payment.confirmed_by_shop', 'device', d.id, j.shop_id, j.order_id, NULL, NULL);
  END IF;
  IF NOT ap.print_gate_open(j.order_id, j.id) THEN RETURN jsonb_build_object('result', 'payment_required'); END IF;
  UPDATE ap.jobs SET status = 'approved', approved_at = now(), auto_approved = false, updated_at = now() WHERE id = j.id;
  IF NOT EXISTS (SELECT 1 FROM ap.jobs WHERE order_id = o.id AND status = 'awaiting_approval') THEN
    UPDATE ap.orders SET expires_at = NULL, updated_at = now() WHERE id = o.id;
  END IF;
  PERFORM ap.log_event('job.approved', 'device', d.id, j.shop_id, j.order_id, j.id, NULL);
  RETURN jsonb_build_object('result', 'ok', 'confirm_ref', confirm_ref);
END $$;

-- 0002 plus the print gate on "print again".
CREATE OR REPLACE FUNCTION ap.resolve_job(p_job_id uuid, p_device_id uuid, p_resolution text, p_note text DEFAULT NULL) RETURNS jsonb
LANGUAGE plpgsql AS $$
DECLARE d ap.devices%ROWTYPE; j ap.jobs%ROWTYPE; target ap.job_status;
BEGIN
  IF p_resolution NOT IN ('completed', 'failed', 'retry') THEN RETURN jsonb_build_object('result', 'invalid_resolution'); END IF;
  SELECT * INTO d FROM ap.devices WHERE id = p_device_id AND status = 'active';
  IF NOT FOUND THEN RETURN jsonb_build_object('result', 'unauthorized'); END IF;
  PERFORM 1 FROM ap.orders WHERE id = (SELECT order_id FROM ap.jobs WHERE id = p_job_id) FOR UPDATE;
  SELECT * INTO j FROM ap.jobs WHERE id = p_job_id FOR UPDATE;
  IF NOT FOUND OR j.shop_id <> d.shop_id THEN RETURN jsonb_build_object('result', 'job_not_found'); END IF;
  target := CASE p_resolution WHEN 'completed' THEN 'completed' WHEN 'failed' THEN 'failed' ELSE 'approved' END;
  IF NOT ap.transition_allowed('job', j.status::text, target::text, 'device') OR j.status = 'printing' THEN
    RETURN jsonb_build_object('result', 'not_actionable', 'status', j.status);
  END IF;
  IF target = 'approved' AND NOT ap.print_gate_open(j.order_id, j.id) THEN
    RETURN jsonb_build_object('result', 'payment_required');
  END IF;
  UPDATE ap.jobs SET status = target, current_attempt_id = CASE WHEN target = 'approved' THEN NULL ELSE current_attempt_id END,
         approved_at = CASE WHEN target = 'approved' THEN now() ELSE approved_at END,
         auto_approved = CASE WHEN target = 'approved' THEN false ELSE auto_approved END, updated_at = now() WHERE id = j.id;
  PERFORM ap.log_event('job.resolved', 'device', d.id, j.shop_id, j.order_id, j.id, j.current_attempt_id,
                       jsonb_build_object('resolution', p_resolution, 'from', j.status, 'note', left(COALESCE(p_note, ''), 200)));
  PERFORM ap.close_order_if_done(j.order_id);
  RETURN jsonb_build_object('result', 'ok', 'job_status', target);
END $$;

-- 0014 plus the print gate: a job whose money is not there, or is going back, is never handed to a printer.
CREATE OR REPLACE FUNCTION ap.claim_next_job(p_device_id uuid, p_lease_seconds integer DEFAULT 300) RETURNS jsonb
LANGUAGE plpgsql AS $$
DECLARE d ap.devices%ROWTYPE; j ap.jobs%ROWTYPE; doc ap.documents%ROWTYPE; qi ap.quote_items%ROWTYPE;
        a_id uuid; raw text; job_name text; lease timestamptz; cand_id uuid; cand_order uuid; looks integer := 0;
BEGIN
  SELECT * INTO d FROM ap.devices WHERE id = p_device_id AND status = 'active';
  IF NOT FOUND THEN RETURN jsonb_build_object('result', 'unauthorized'); END IF;
  IF p_lease_seconds NOT BETWEEN 30 AND 900 THEN RETURN jsonb_build_object('result', 'invalid_lease'); END IF;
  -- one print at a time per device keeps spooler correlation unambiguous
  IF EXISTS (SELECT 1 FROM ap.print_attempts WHERE device_id = d.id AND status IN ('claimed', 'sent_to_spooler') AND lease_expires_at > now()) THEN
    RETURN jsonb_build_object('result', 'busy');
  END IF;

  -- lock order: order -> job (the order first, like every other function)
  LOOP
    SELECT id, order_id INTO cand_id, cand_order FROM ap.jobs
     WHERE shop_id = d.shop_id AND status = 'approved' AND ap.print_gate_open(order_id, id)
     ORDER BY approved_at, id LIMIT 1;
    IF NOT FOUND THEN RETURN jsonb_build_object('result', 'no_job'); END IF;
    looks := looks + 1;
    IF looks = 1 THEN
      PERFORM 1 FROM ap.orders WHERE id = cand_order FOR UPDATE;
    ELSE
      PERFORM 1 FROM ap.orders WHERE id = cand_order FOR UPDATE SKIP LOCKED;
      IF NOT FOUND THEN RETURN jsonb_build_object('result', 'no_job'); END IF;
    END IF;
    SELECT * INTO j FROM ap.jobs WHERE id = cand_id AND status = 'approved' FOR UPDATE SKIP LOCKED;
    EXIT WHEN FOUND AND ap.print_gate_open(j.order_id, j.id);      -- checked again under the order lock
    IF looks >= 3 THEN RETURN jsonb_build_object('result', 'no_job'); END IF;
  END LOOP;

  SELECT * INTO doc FROM ap.documents WHERE id = j.document_id;
  IF doc.deleted_at IS NOT NULL OR doc.status <> 'validated' OR doc.delete_after <= now() THEN
    UPDATE ap.jobs SET status = 'failed', updated_at = now() WHERE id = j.id;
    PERFORM ap.log_event('job.failed', 'system', NULL, j.shop_id, j.order_id, j.id, NULL, jsonb_build_object('reason', 'document_unavailable'));
    PERFORM ap.close_order_if_done(j.order_id);
    RETURN jsonb_build_object('result', 'no_job');
  END IF;
  SELECT * INTO qi FROM ap.quote_items WHERE id = j.quote_item_id;
  raw := ap.new_secret();
  job_name := 'apjob_' || replace(gen_random_uuid()::text, '-', '');
  lease := now() + make_interval(secs => p_lease_seconds);
  INSERT INTO ap.print_attempts (job_id, device_id, attempt_token_hash, spooler_job_name, artifact_sha256, lease_expires_at)
  VALUES (j.id, d.id, ap.sha256_hex(raw), job_name, doc.sha256, lease) RETURNING id INTO a_id;
  UPDATE ap.jobs SET status = 'printing', current_attempt_id = a_id, attempt_count = attempt_count + 1, updated_at = now() WHERE id = j.id;
  PERFORM ap.log_event('job.claimed', 'device', d.id, j.shop_id, j.order_id, j.id, a_id);
  RETURN jsonb_build_object(
    'result', 'claimed', 'job_id', j.id, 'attempt_id', a_id, 'attempt_token', raw,
    'spooler_job_name', job_name, 'lease_expires_at', lease,
    'document', jsonb_build_object('object_key', doc.object_key, 'sha256', doc.sha256, 'bytes', doc.verified_bytes, 'pages', doc.page_count),
    'options', jsonb_build_object('copies', qi.copies, 'color', qi.color, 'duplex', qi.duplex, 'page_range', qi.page_range));
END $$;

-- 0002 plus three payment timers. Still idempotent, still never retries a print.
CREATE OR REPLACE FUNCTION ap.sweep() RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE r record; stale_attempts integer := 0; expired_jobs integer := 0; expired_orders integer := 0;
        lapsed integer := 0; refunds_asked integer := 0;
BEGIN
  -- attempts whose lease ran out: the outcome is unknown, so a human decides. Never auto-retry.
  FOR r IN SELECT a.id AS attempt_id, a.job_id, j.order_id, j.shop_id
             FROM ap.print_attempts a JOIN ap.jobs j ON j.id = a.job_id
            WHERE a.status IN ('claimed', 'sent_to_spooler') AND a.lease_expires_at <= now() AND j.status = 'printing'
            ORDER BY a.id FOR UPDATE OF a, j SKIP LOCKED LOOP
    UPDATE ap.print_attempts SET status = 'uncertain', finished_at = now(), updated_at = now(),
           evidence = evidence || '{"reason":"lease_expired"}'::jsonb WHERE id = r.attempt_id;
    UPDATE ap.jobs SET status = 'needs_attention', updated_at = now() WHERE id = r.job_id;
    PERFORM ap.log_event('attempt.lease_expired', 'system', NULL, r.shop_id, r.order_id, r.job_id, r.attempt_id);
    stale_attempts := stale_attempts + 1;
  END LOOP;

  -- orders past their deadline: not paid in 15 minutes, or not approved in 1 hour. A payment that was still open is
  -- closed; if money arrives for it later it is sent back (ap.payment_captured). Paid jobs that expire unapproved
  -- get their refund from the trigger.
  FOR r IN SELECT o.id AS order_id, o.shop_id, o.status FROM ap.orders o
            WHERE o.status IN ('draft', 'submitted') AND o.expires_at IS NOT NULL AND o.expires_at <= now()
            ORDER BY o.id FOR UPDATE SKIP LOCKED LOOP
    UPDATE ap.jobs SET status = 'expired', updated_at = now() WHERE order_id = r.order_id AND status IN ('awaiting_approval', 'awaiting_payment');
    GET DIAGNOSTICS expired_jobs = ROW_COUNT;
    IF r.status = 'draft' THEN
      UPDATE ap.orders SET status = 'expired', closed_at = now(), expires_at = NULL, updated_at = now() WHERE id = r.order_id;
      PERFORM ap.refresh_retention(r.order_id);
      PERFORM ap.log_event('order.expired', 'system', NULL, r.shop_id, r.order_id, NULL, NULL);
      expired_orders := expired_orders + 1;
    ELSE
      UPDATE ap.payments SET status = 'failed', failed_at = now(), updated_at = now()
       WHERE order_id = r.order_id AND mode = 'finflow' AND status = 'pending';
      UPDATE ap.orders SET expires_at = NULL, updated_at = now() WHERE id = r.order_id;
      PERFORM ap.log_event('order.approval_window_elapsed', 'system', NULL, r.shop_id, r.order_id, NULL, NULL);
      PERFORM ap.close_order_if_done(r.order_id);
      expired_orders := expired_orders + 1;
    END IF;
  END LOOP;

  -- AUTO jobs nobody picked up for 15 minutes (shop computer off, no printer chosen): they never print hours later
  -- by themselves. A person must approve them now, within the usual hour.
  FOR r IN SELECT j.id AS job_id, j.order_id, j.shop_id FROM ap.jobs j
            WHERE j.auto_approved AND j.status = 'approved' AND j.attempt_count = 0
              AND j.approved_at <= now() - interval '15 minutes' ORDER BY j.order_id, j.id LOOP
    PERFORM 1 FROM ap.orders WHERE id = r.order_id FOR UPDATE SKIP LOCKED;
    CONTINUE WHEN NOT FOUND;
    UPDATE ap.jobs SET status = 'awaiting_approval', auto_approved = false, approved_at = NULL, updated_at = now()
     WHERE id = r.job_id AND status = 'approved' AND auto_approved AND attempt_count = 0;
    CONTINUE WHEN NOT FOUND;
    UPDATE ap.orders SET expires_at = now() + interval '1 hour', updated_at = now() WHERE id = r.order_id;
    PERFORM ap.log_event('job.auto_lapsed', 'system', NULL, r.shop_id, r.order_id, r.job_id, NULL);
    lapsed := lapsed + 1;
  END LOOP;

  -- paid jobs that failed and stood for an hour with nobody pressing "Print again": the money goes back
  FOR r IN SELECT j.id AS job_id, j.order_id FROM ap.payments p JOIN ap.jobs j ON j.order_id = p.order_id
            WHERE p.mode = 'finflow' AND p.status = 'paid' AND p.paid_at > now() - interval '7 days'
              AND j.status = 'failed' AND j.updated_at <= now() - interval '1 hour'
              AND NOT EXISTS (SELECT 1 FROM ap.refunds x WHERE x.job_id = j.id) ORDER BY j.order_id, j.id LOOP
    PERFORM 1 FROM ap.orders WHERE id = r.order_id FOR UPDATE SKIP LOCKED;
    CONTINUE WHEN NOT FOUND;
    IF EXISTS (SELECT 1 FROM ap.jobs WHERE id = r.job_id AND status = 'failed') THEN
      PERFORM ap.request_refund(r.job_id, 'failed');
      refunds_asked := refunds_asked + 1;
    END IF;
  END LOOP;

  RETURN jsonb_build_object('stale_attempts', stale_attempts, 'orders_expired', expired_orders,
                            'auto_lapsed', lapsed, 'refunds_asked', refunds_asked);
END $$;

-- ---------------------------------------------------------------- what the customer sees
-- 0004 plus: the time to pay, each file's price and refund, the order's refunds taken together.
CREATE OR REPLACE FUNCTION ap.order_view(p_secret_hash text) RETURNS jsonb LANGUAGE plpgsql STABLE AS $$
DECLARE o ap.orders%ROWTYPE; shop_name text; pay ap.payments%ROWTYPE; jobs jsonb; can_cancel boolean;
        waiting_for_payment boolean; refund_paise integer; refund_status text;
BEGIN
  SELECT * INTO o FROM ap.orders WHERE secret_hash = p_secret_hash AND access_until > now();
  IF NOT FOUND THEN RETURN jsonb_build_object('result', 'order_not_found'); END IF;
  SELECT name INTO shop_name FROM ap.shops WHERE id = o.shop_id;
  SELECT * INTO pay FROM ap.payments WHERE order_id = o.id;
  SELECT COALESCE(jsonb_agg(jsonb_build_object(
           'job_id', j.id, 'document_name', d.original_name, 'status', j.status, 'amount_paise', qi.amount_paise,
           'refund_status', CASE r.status WHEN 'succeeded' THEN 'refunded' WHEN 'failed' THEN 'failed' WHEN 'requested' THEN 'pending' WHEN 'sent' THEN 'pending' END)
                            ORDER BY j.created_at, j.id), '[]'::jsonb)
    INTO jobs FROM ap.jobs j JOIN ap.documents d ON d.id = j.document_id JOIN ap.quote_items qi ON qi.id = j.quote_item_id
    LEFT JOIN ap.refunds r ON r.job_id = j.id WHERE j.order_id = o.id;
  can_cancel := o.status IN ('draft', 'submitted') AND NOT EXISTS (
    SELECT 1 FROM ap.jobs j WHERE j.order_id = o.id
       AND (j.status NOT IN ('awaiting_payment', 'awaiting_approval', 'approved') OR j.current_attempt_id IS NOT NULL));
  waiting_for_payment := o.status = 'submitted' AND pay.mode = 'finflow' AND pay.status IN ('pending', 'failed')
                         AND EXISTS (SELECT 1 FROM ap.jobs j WHERE j.order_id = o.id AND j.status = 'awaiting_payment');
  SELECT COALESCE(sum(x.amount_paise), 0),
         CASE WHEN count(*) = 0 THEN NULL WHEN bool_or(x.status = 'failed') THEN 'failed'
              WHEN bool_and(x.status = 'succeeded') THEN 'refunded' ELSE 'pending' END
    INTO refund_paise, refund_status FROM ap.refunds x WHERE x.order_id = o.id;
  RETURN jsonb_build_object(
    'result', 'ok', 'order_id', o.id, 'short_code', o.short_code, 'shop_name', shop_name, 'status', o.status,
    'approval_expires_at', CASE WHEN o.status = 'submitted' AND NOT waiting_for_payment THEN o.expires_at END,
    'pay_by', CASE WHEN waiting_for_payment THEN o.expires_at END,
    'payment_claimed', pay.claimed_at IS NOT NULL, 'payment_rail', pay.rail,
    'payment_mode', pay.mode, 'payment_status', pay.status, 'amount_paise', pay.amount_paise,
    'refund_status', refund_status, 'refund_paise', refund_paise,
    'can_cancel', can_cancel, 'jobs', jobs);
END $$;

-- ---------------------------------------------------------------- what the shop computer sees
-- 0020 plus: a job of an order that takes payment online is not shown at all until that order has been paid, or
-- (upi_direct) until the customer has said "I have paid": the shop has nothing to do with an unpaid request, and one
-- that was never paid never existed for the shop. Each job also says how its order's payment stands ("pending" here
-- always means "the customer says paid: check before you approve") and whether its own price is going back.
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
           (SELECT p.status FROM ap.payments p WHERE p.order_id = j.order_id) AS payment_status,
           (SELECT p.rail FROM ap.payments p WHERE p.order_id = j.order_id) AS payment_rail,
           (SELECT CASE rf.status WHEN 'succeeded' THEN 'refunded' WHEN 'failed' THEN 'failed' ELSE 'pending' END
              FROM ap.refunds rf WHERE rf.job_id = j.id) AS refund_status,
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
                AND NOT EXISTS (SELECT 1 FROM ap.payments up WHERE up.order_id = x.order_id AND up.mode = 'finflow'
                                 AND up.paid_at IS NULL AND up.claimed_at IS NULL)
              ORDER BY x.updated_at DESC, x.id LIMIT 40)
           ) pick
      JOIN ap.jobs j ON j.id = pick.id
      JOIN ap.orders o ON o.id = j.order_id
      JOIN ap.documents doc ON doc.id = j.document_id
      JOIN ap.quote_items qi ON qi.id = j.quote_item_id) r;

  RETURN jsonb_build_object('result', 'ok', 'device_id', d.id, 'shop_code', sh.code, 'shop_name', sh.name,
                            'jobs', jobs, 'swept', swept);
END $$;

-- ---------------------------------------------------------------- the shopkeeper's settings
-- 0020 plus: online payments on or off, and the print mode. Online payments can be switched on only once the shop
-- has a way to be paid: its own UPI ID (the shopkeeper types it on the dashboard, ap.shop_payment_setup) or a verified
-- payment account. "auto" needs online payments on the verified rail; switching payments off puts the mode back to
-- "manual".
CREATE OR REPLACE FUNCTION ap.shop_settings(p_credential_hash text) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE who jsonb; s ap.shops%ROWTYPE; rc ap.rate_cards%ROWTYPE;
BEGIN
  who := ap.shop_login_resolve(p_credential_hash);
  IF who->>'result' <> 'ok' THEN RETURN who; END IF;
  SELECT * INTO s FROM ap.shops WHERE code = who->>'shop_code';
  SELECT * INTO rc FROM ap.rate_cards WHERE shop_id = s.id AND retired_at IS NULL;
  RETURN jsonb_build_object('result', 'ok', 'shop_code', s.code, 'shop_name', s.name, 'color_enabled', s.color_enabled,
                            'rate_card_version', rc.version, 'rules', rc.rules,
                            'payments_available', s.finflow_merchant_id IS NOT NULL AND s.payment_rail IS NOT NULL,
                            'online_payments', s.online_payments, 'print_mode', s.print_mode,
                            'payment_rail', s.payment_rail, 'upi_vpa', s.upi_vpa, 'upi_payee_name', s.upi_payee_name,
                            'auto_available', COALESCE(s.payment_rail = 'verified', false), 'shop_id', s.id,
                            'upi_id', s.upi_id, 'upi_link_enabled', s.upi_link_enabled);
END $$;

-- The shopkeeper typed his UPI ID and the payment service accepted it (p_merchant_id is its name for the shop).
-- Changing the UPI ID later is the same call. Nothing prints by itself on this rail, so the mode goes to "manual".
CREATE OR REPLACE FUNCTION ap.shop_payment_setup(p_credential_hash text, p_merchant_id text, p_rail text, p_upi_vpa text, p_upi_payee_name text)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE who jsonb; s ap.shops%ROWTYPE;
BEGIN
  who := ap.shop_login_resolve(p_credential_hash);
  IF who->>'result' <> 'ok' THEN RETURN who; END IF;
  IF p_rail NOT IN ('upi_direct', 'verified') OR length(btrim(COALESCE(p_merchant_id, ''))) NOT BETWEEN 1 AND 100 THEN
    RETURN jsonb_build_object('result', 'invalid_items');
  END IF;
  SELECT * INTO s FROM ap.shops WHERE code = who->>'shop_code' FOR UPDATE;
  UPDATE ap.shops SET finflow_merchant_id = btrim(p_merchant_id), payment_rail = p_rail,
         upi_vpa = left(p_upi_vpa, 320), upi_payee_name = left(p_upi_payee_name, 60),
         print_mode = CASE WHEN p_rail = 'verified' THEN print_mode ELSE 'manual' END
   WHERE id = s.id;
  PERFORM ap.log_event('shop.payment_setup', 'shop', (who->>'login_id')::uuid, s.id, NULL, NULL, NULL,
                       jsonb_build_object('rail', p_rail, 'changed', s.finflow_merchant_id IS NOT NULL));
  RETURN ap.shop_settings(p_credential_hash);
END $$;

DROP FUNCTION IF EXISTS ap.shop_settings_update(text, text, boolean, jsonb);
CREATE OR REPLACE FUNCTION ap.shop_settings_update(p_credential_hash text, p_name text, p_color_enabled boolean, p_rules jsonb,
                                                   p_online_payments boolean DEFAULT NULL, p_print_mode text DEFAULT NULL)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE who jsonb; s ap.shops%ROWTYPE; rc ap.rate_cards%ROWTYPE; new_name text; new_color boolean; new_version integer;
        new_online boolean; new_mode text;
BEGIN
  who := ap.shop_login_resolve(p_credential_hash);
  IF who->>'result' <> 'ok' THEN RETURN who; END IF;
  SELECT * INTO s FROM ap.shops WHERE code = who->>'shop_code' FOR UPDATE;
  new_name := COALESCE(NULLIF(btrim(p_name), ''), s.name);
  new_color := COALESCE(p_color_enabled, s.color_enabled);
  new_online := COALESCE(p_online_payments, s.online_payments);
  new_mode := COALESCE(p_print_mode, CASE WHEN new_online THEN s.print_mode ELSE 'manual' END);
  IF length(new_name) > 80 THEN RETURN jsonb_build_object('result', 'invalid_items'); END IF;
  IF new_mode NOT IN ('manual', 'auto') OR (new_mode = 'auto' AND (NOT new_online OR s.payment_rail IS DISTINCT FROM 'verified'))
     OR (new_online AND (s.finflow_merchant_id IS NULL OR s.payment_rail IS NULL)) THEN
    RETURN jsonb_build_object('result', 'invalid_items');
  END IF;
  IF new_name <> s.name OR new_color <> s.color_enabled OR new_online <> s.online_payments OR new_mode <> s.print_mode THEN
    UPDATE ap.shops SET name = new_name, color_enabled = new_color, online_payments = new_online, print_mode = new_mode WHERE id = s.id;
  END IF;
  IF p_rules IS NOT NULL THEN
    SELECT * INTO rc FROM ap.rate_cards WHERE shop_id = s.id AND retired_at IS NULL;
    IF NOT FOUND OR rc.rules <> p_rules THEN
      SELECT COALESCE(max(version), 0) + 1 INTO new_version FROM ap.rate_cards WHERE shop_id = s.id;
      UPDATE ap.rate_cards SET retired_at = now() WHERE shop_id = s.id AND retired_at IS NULL;
      INSERT INTO ap.rate_cards (shop_id, version, rules) VALUES (s.id, new_version, p_rules);
    END IF;
  END IF;
  IF new_name <> s.name OR new_color <> s.color_enabled OR new_version IS NOT NULL
     OR new_online <> s.online_payments OR new_mode <> s.print_mode THEN
    PERFORM ap.log_event('shop.settings_changed', 'shop', (who->>'login_id')::uuid, s.id, NULL, NULL, NULL,
                         jsonb_build_object('renamed', new_name <> s.name, 'color_enabled', new_color, 'rate_card_version', new_version,
                                            'online_payments', new_online, 'print_mode', new_mode));
  END IF;
  RETURN ap.shop_settings(p_credential_hash);
END $$;
