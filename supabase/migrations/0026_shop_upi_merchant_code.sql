-- AutoPrint V4 — 0026 the shop's UPI merchant code next to its UPI ID (decision H-35)
--
-- UPI apps block or warn on a payment that starts from a link to a personal UPI ID (NPCI, since April 2024); a link to
-- a merchant UPI ID is allowed, and carries the merchant category code ("mc") from the shop's business QR. So the shop
-- (or the founder for it) may paste the text of its business QR (upi://pay?pa=...&mc=...) instead of a bare UPI ID;
-- the API takes pa as the UPI ID and mc as the merchant code, and the pay link then carries mc (and a tr reference).
--
--   ap.shops.upi_mc               4-digit merchant category code, or NULL (a bare UPI ID, as before)
--   ap.shop_upi_update(4 args)    as the 3-argument one, plus the code: whenever a UPI ID is given, the code is
--                                 replaced with p_mc ('' or NULL = none); with no UPI ID given, the code is kept
--   ap.shop_upi_update(3 args)    unchanged arguments: a new UPI ID through it clears the code
--   ap.shop_settings, ap.order_pay_info   also return upi_mc
--
-- Safe to run twice. The API in use before this file keeps working (no function it calls changes its arguments).

ALTER TABLE ap.shops ADD COLUMN IF NOT EXISTS upi_mc text;
ALTER TABLE ap.shops DROP CONSTRAINT IF EXISTS shops_upi_mc_check;
ALTER TABLE ap.shops ADD CONSTRAINT shops_upi_mc_check CHECK (upi_mc IS NULL OR (upi_mc ~ '^[0-9]{4}$' AND upi_id IS NOT NULL));

CREATE OR REPLACE FUNCTION ap.shop_settings(p_credential_hash text) RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE who jsonb; s ap.shops%ROWTYPE; rc ap.rate_cards%ROWTYPE;
BEGIN
  who := ap.shop_login_resolve(p_credential_hash);
  IF who->>'result' <> 'ok' THEN RETURN who; END IF;
  SELECT * INTO s FROM ap.shops WHERE code = who->>'shop_code';
  SELECT * INTO rc FROM ap.rate_cards WHERE shop_id = s.id AND retired_at IS NULL;
  RETURN jsonb_build_object('result', 'ok', 'shop_code', s.code, 'shop_name', s.name, 'color_enabled', s.color_enabled,
                            'rate_card_version', rc.version, 'rules', rc.rules,
                            'upi_id', s.upi_id, 'upi_link_enabled', s.upi_link_enabled, 'upi_mc', s.upi_mc);
END $$;

CREATE OR REPLACE FUNCTION ap.shop_upi_update(p_credential_hash text, p_upi_id text, p_enabled boolean, p_mc text)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE who jsonb; s ap.shops%ROWTYPE; new_id text; new_on boolean; new_mc text;
BEGIN
  who := ap.shop_login_resolve(p_credential_hash);
  IF who->>'result' <> 'ok' THEN RETURN who; END IF;
  SELECT * INTO s FROM ap.shops WHERE code = who->>'shop_code' FOR UPDATE;
  new_id := CASE WHEN p_upi_id IS NULL THEN s.upi_id ELSE NULLIF(lower(btrim(p_upi_id)), '') END;
  new_mc := CASE WHEN p_upi_id IS NULL THEN s.upi_mc ELSE NULLIF(btrim(p_mc), '') END;
  IF new_id IS NULL THEN new_mc := NULL; END IF;
  new_on := COALESCE(p_enabled, s.upi_link_enabled) AND new_id IS NOT NULL;
  IF p_enabled AND new_id IS NULL THEN RETURN jsonb_build_object('result', 'invalid_request'); END IF;
  IF new_id IS NOT NULL AND new_id !~ '^[a-z0-9][a-z0-9._-]{1,255}@[a-z][a-z0-9]{1,63}$' THEN
    RETURN jsonb_build_object('result', 'invalid_request');
  END IF;
  IF new_mc IS NOT NULL AND new_mc !~ '^[0-9]{4}$' THEN RETURN jsonb_build_object('result', 'invalid_request'); END IF;
  IF new_id IS DISTINCT FROM s.upi_id OR new_on <> s.upi_link_enabled OR new_mc IS DISTINCT FROM s.upi_mc THEN
    UPDATE ap.shops SET upi_id = new_id, upi_link_enabled = new_on, upi_mc = new_mc WHERE id = s.id;
    PERFORM ap.log_event('shop.settings_changed', 'shop', (who->>'login_id')::uuid, s.id, NULL, NULL, NULL,
                         jsonb_build_object('upi_id_changed', new_id IS DISTINCT FROM s.upi_id, 'upi_link_enabled', new_on,
                                            'upi_mc_changed', new_mc IS DISTINCT FROM s.upi_mc));
  END IF;
  RETURN ap.shop_settings(p_credential_hash);
END $$;

CREATE OR REPLACE FUNCTION ap.shop_upi_update(p_credential_hash text, p_upi_id text, p_enabled boolean)
RETURNS jsonb LANGUAGE sql AS $$ SELECT ap.shop_upi_update(p_credential_hash, p_upi_id, p_enabled, NULL) $$;

CREATE OR REPLACE FUNCTION ap.order_pay_info(p_order_id uuid) RETURNS jsonb LANGUAGE plpgsql STABLE AS $$
DECLARE r record;
BEGIN
  SELECT o.short_code, o.status::text AS status, s.name, s.upi_id, s.upi_mc, s.upi_link_enabled, q.total_paise
    INTO r
    FROM ap.orders o JOIN ap.shops s ON s.id = o.shop_id
    LEFT JOIN ap.quotes q ON q.order_id = o.id AND q.accepted_at IS NOT NULL
   WHERE o.id = p_order_id;
  IF NOT FOUND THEN RETURN jsonb_build_object('result', 'order_not_found'); END IF;
  RETURN jsonb_build_object('result', 'ok', 'pickup_code', r.short_code, 'shop_name', r.name,
                            'open', r.status NOT IN ('draft', 'cancelled', 'expired') AND r.total_paise IS NOT NULL,
                            'upi_id', CASE WHEN r.upi_link_enabled THEN r.upi_id END,
                            'upi_mc', CASE WHEN r.upi_link_enabled THEN r.upi_mc END,
                            'total_paise', r.total_paise);
END $$;

REVOKE ALL ON FUNCTION ap.shop_upi_update(text, text, boolean, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION ap.shop_upi_update(text, text, boolean) FROM PUBLIC;
REVOKE ALL ON FUNCTION ap.order_pay_info(uuid) FROM PUBLIC;
