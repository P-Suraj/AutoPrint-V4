-- AutoPrint V4 — 0027 Razorpay prepaid orders, test mode first (H-35, H-36, H-37; docs/RAZORPAY_TEST_MODE.md)
--
-- 0026 keeps the payment rules (a job waits in "awaiting_payment", the print gate, one confirmation acts once,
-- refunds by rule). This file adds only what Razorpay needs on top:
--   1. ap.razorpay_payments: which Razorpay payment (pay_...) paid which Payment Link (plink_..., our external_ref),
--      and how much was taken including the online-payment fee, so a refund can be sent to the right payment and
--      never for more than was paid. No card, UPI or bank detail is ever stored: ids and amounts only.
--   2. ap.prepaid_contacts: for a prepaid WhatsApp order only (H-37), the customer's number ENCRYPTED by the API
--      (AES-GCM; the key is not in the database), so the API can tell the customer "paid", "link expired" or
--      "refunded" without waiting for them to write. Erased when the order is over, and never kept past erase_after
--      (at most 23 h 50 min after the order, inside WhatsApp's reply window).
--
-- Never applied live. Safe to run twice.

CREATE TABLE IF NOT EXISTS ap.razorpay_payments (
  link_id      text PRIMARY KEY CHECK (length(link_id) BETWEEN 1 AND 100),     -- plink_...: ap.payments.external_ref
  payment_id   text NOT NULL UNIQUE CHECK (length(payment_id) BETWEEN 1 AND 100),
  amount_paise integer NOT NULL CHECK (amount_paise > 0),                       -- what the customer paid (price + fee)
  base_paise   integer NOT NULL CHECK (base_paise > 0 AND base_paise <= amount_paise),   -- the shop's price
  captured_at  timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE ap.razorpay_payments ENABLE ROW LEVEL SECURITY;

CREATE TABLE IF NOT EXISTS ap.prepaid_contacts (
  order_id        uuid PRIMARY KEY REFERENCES ap.orders(id),
  phone_number_id text NOT NULL CHECK (phone_number_id ~ '^[0-9]{1,40}$'),     -- AutoPrint's own WhatsApp number id
  number_enc      text NOT NULL CHECK (length(number_enc) BETWEEN 20 AND 400), -- encrypted by the API, never plain
  told            text[] NOT NULL DEFAULT '{}',                                -- messages already sent
  created_at      timestamptz NOT NULL DEFAULT now(),
  erase_after     timestamptz NOT NULL DEFAULT now() + interval '23 hours 50 minutes'
);
CREATE INDEX IF NOT EXISTS prepaid_contacts_erase_idx ON ap.prepaid_contacts (erase_after);
ALTER TABLE ap.prepaid_contacts ENABLE ROW LEVEL SECURITY;

DO $$
DECLARE r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      EXECUTE format('REVOKE ALL ON ap.razorpay_payments, ap.prepaid_contacts FROM %I', r);
    END IF;
  END LOOP;
END $$;

-- What each prepaid contact should be told now. One row per contact; "say" is NULL when there is nothing new.
-- "erase" is true when the order is over and nothing more will be said (or time is up): the API deletes the row.
CREATE OR REPLACE FUNCTION ap.prepaid_contacts_due(p_limit integer DEFAULT 20)
RETURNS TABLE (order_id uuid, phone_number_id text, number_enc text, say text, shop_name text, short_code text,
               amount_paise integer, erase boolean)
LANGUAGE sql STABLE AS $$
  WITH c AS (
    SELECT c.*, o.status AS order_status, o.short_code AS code, s.name AS shop, p.status AS pay_status,
           (SELECT rp.amount_paise FROM ap.razorpay_payments rp WHERE rp.link_id = p.external_ref) AS paid_paise,
           (SELECT count(*) FROM ap.refunds rf WHERE rf.order_id = o.id) AS refunds,
           (SELECT count(*) FROM ap.refunds rf WHERE rf.order_id = o.id AND rf.status IN ('requested', 'sent')) AS refunds_open,
           (SELECT count(*) FROM ap.refunds rf WHERE rf.order_id = o.id AND rf.status = 'failed') AS refunds_failed
      FROM ap.prepaid_contacts c JOIN ap.orders o ON o.id = c.order_id JOIN ap.shops s ON s.id = o.shop_id
      LEFT JOIN ap.payments p ON p.order_id = o.id
  ), d AS (
    SELECT c.*,
           CASE
             WHEN c.erase_after <= now() THEN NULL
             WHEN c.refunds > 0 AND c.refunds_open = 0 AND c.refunds_failed > 0 AND NOT 'refund_failed' = ANY(c.told) THEN 'refund_failed'
             WHEN c.refunds > 0 AND c.refunds_open = 0 AND c.refunds_failed = 0 AND NOT 'refunded' = ANY(c.told) THEN 'refunded'
             WHEN c.pay_status = 'paid' AND NOT 'paid' = ANY(c.told) THEN 'paid'
             -- not paid in time: the sweep closes the order and expires every job (0026)
             WHEN c.pay_status IN ('pending', 'failed') AND c.order_status IN ('closed', 'expired')
                  AND NOT 'paid' = ANY(c.told) AND NOT 'expired' = ANY(c.told)
                  AND EXISTS (SELECT 1 FROM ap.jobs j WHERE j.order_id = c.order_id)
                  AND NOT EXISTS (SELECT 1 FROM ap.jobs j WHERE j.order_id = c.order_id AND j.status <> 'expired') THEN 'expired'
           END AS next_say
      FROM c
  )
  SELECT d.order_id, d.phone_number_id, d.number_enc, d.next_say, d.shop, d.code,
         COALESCE(d.paid_paise, (SELECT p.amount_paise FROM ap.payments p WHERE p.order_id = d.order_id)),
         d.erase_after <= now()
           OR (d.next_say IS NULL AND d.order_status IN ('closed', 'cancelled', 'expired') AND d.refunds_open = 0
               AND NOT EXISTS (SELECT 1 FROM ap.refunds rf WHERE rf.order_id = d.order_id
                               AND ((rf.status = 'succeeded' AND NOT 'refunded' = ANY(d.told))
                                    OR (rf.status = 'failed' AND NOT 'refund_failed' = ANY(d.told)))))
    FROM d
   WHERE d.next_say IS NOT NULL OR d.erase_after <= now() OR d.order_status IN ('closed', 'cancelled', 'expired')
   ORDER BY d.created_at
   LIMIT p_limit
$$;
