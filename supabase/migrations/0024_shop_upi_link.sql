-- AutoPrint V4 — 0024 optional "Pay ₹X" UPI link to the shop's own UPI ID (decision H-33)
--
-- A shop may save its UPI ID and switch the link on. Then, after a WhatsApp Confirm, the customer also gets a link to
-- a page that opens their UPI app with the shop's UPI ID, the amount and the pickup code filled in. Paying that way is
-- optional: the job never waits for it, AutoPrint never sees or records the payment, and paying at the counter stays
-- the default. Every shop starts OFF with no UPI ID.
--
--   ap.shops.upi_id             the shop's UPI ID (name@bank), or NULL
--   ap.shops.upi_link_enabled   false by default; can only be true while upi_id is set
--   ap.shop_settings(...)       the 0020 text plus the two values
--   ap.shop_upi_update(...)     the shopkeeper saves the UPI ID and/or switches the link (NULL = leave as it is,
--                               '' = remove the UPI ID, which also switches the link off)
--   ap.order_pay_info(id)       what the pay page shows for one order
--
-- Safe to run twice. The API in use before this file keeps working (no function it calls changes its arguments).

ALTER TABLE ap.shops ADD COLUMN IF NOT EXISTS upi_id text;
ALTER TABLE ap.shops ADD COLUMN IF NOT EXISTS upi_link_enabled boolean NOT NULL DEFAULT false;
ALTER TABLE ap.shops DROP CONSTRAINT IF EXISTS shops_upi_id_check;
ALTER TABLE ap.shops ADD CONSTRAINT shops_upi_id_check
  CHECK (upi_id IS NULL OR upi_id ~ '^[A-Za-z0-9][A-Za-z0-9._-]{1,255}@[A-Za-z][A-Za-z0-9]{1,63}$');
ALTER TABLE ap.shops DROP CONSTRAINT IF EXISTS shops_upi_link_check;
ALTER TABLE ap.shops ADD CONSTRAINT shops_upi_link_check CHECK (NOT upi_link_enabled OR upi_id IS NOT NULL);

CREATE OR REPLACE FUNCTION ap.shop_settings(p_credential_hash text) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE who jsonb; s ap.shops%ROWTYPE; rc ap.rate_cards%ROWTYPE;
BEGIN
  who := ap.shop_login_resolve(p_credential_hash);
  IF who->>'result' <> 'ok' THEN RETURN who; END IF;
  SELECT * INTO s FROM ap.shops WHERE code = who->>'shop_code';
  SELECT * INTO rc FROM ap.rate_cards WHERE shop_id = s.id AND retired_at IS NULL;
  RETURN jsonb_build_object('result', 'ok', 'shop_code', s.code, 'shop_name', s.name, 'color_enabled', s.color_enabled,
                            'rate_card_version', rc.version, 'rules', rc.rules,
                            'upi_id', s.upi_id, 'upi_link_enabled', s.upi_link_enabled);
END $$;

CREATE OR REPLACE FUNCTION ap.shop_upi_update(p_credential_hash text, p_upi_id text, p_enabled boolean)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE who jsonb; s ap.shops%ROWTYPE; new_id text; new_on boolean;
BEGIN
  who := ap.shop_login_resolve(p_credential_hash);
  IF who->>'result' <> 'ok' THEN RETURN who; END IF;
  SELECT * INTO s FROM ap.shops WHERE code = who->>'shop_code' FOR UPDATE;
  new_id := CASE WHEN p_upi_id IS NULL THEN s.upi_id ELSE NULLIF(lower(btrim(p_upi_id)), '') END;
  new_on := COALESCE(p_enabled, s.upi_link_enabled) AND new_id IS NOT NULL;
  IF p_enabled AND new_id IS NULL THEN RETURN jsonb_build_object('result', 'invalid_request'); END IF;
  IF new_id IS NOT NULL AND new_id !~ '^[a-z0-9][a-z0-9._-]{1,255}@[a-z][a-z0-9]{1,63}$' THEN
    RETURN jsonb_build_object('result', 'invalid_request');
  END IF;
  IF new_id IS DISTINCT FROM s.upi_id OR new_on <> s.upi_link_enabled THEN
    UPDATE ap.shops SET upi_id = new_id, upi_link_enabled = new_on WHERE id = s.id;
    PERFORM ap.log_event('shop.settings_changed', 'shop', (who->>'login_id')::uuid, s.id, NULL, NULL, NULL,
                         jsonb_build_object('upi_id_changed', new_id IS DISTINCT FROM s.upi_id, 'upi_link_enabled', new_on));
  END IF;
  RETURN ap.shop_settings(p_credential_hash);
END $$;

-- The pay page: the shop's name and UPI ID, the accepted total and the pickup code of one sent order, and whether
-- the link may be shown (shop switched it on, order still open). Answers 'order_not_found' for an unknown order.
CREATE OR REPLACE FUNCTION ap.order_pay_info(p_order_id uuid) RETURNS jsonb LANGUAGE plpgsql STABLE AS $$
DECLARE r record;
BEGIN
  SELECT o.short_code, o.status::text AS status, s.name, s.upi_id, s.upi_link_enabled, q.total_paise
    INTO r
    FROM ap.orders o JOIN ap.shops s ON s.id = o.shop_id
    LEFT JOIN ap.quotes q ON q.order_id = o.id AND q.accepted_at IS NOT NULL
   WHERE o.id = p_order_id;
  IF NOT FOUND THEN RETURN jsonb_build_object('result', 'order_not_found'); END IF;
  RETURN jsonb_build_object('result', 'ok', 'pickup_code', r.short_code, 'shop_name', r.name,
                            'open', r.status NOT IN ('draft', 'cancelled', 'expired') AND r.total_paise IS NOT NULL,
                            'upi_id', CASE WHEN r.upi_link_enabled THEN r.upi_id END,
                            'total_paise', r.total_paise);
END $$;

REVOKE ALL ON FUNCTION ap.shop_upi_update(text, text, boolean) FROM PUBLIC;
REVOKE ALL ON FUNCTION ap.order_pay_info(uuid) FROM PUBLIC;
