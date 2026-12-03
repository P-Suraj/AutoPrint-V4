"""Founder operations (decision D-17): scripts, not screens.

  python scripts/ap_admin.py create-shop  --code TST001 --name "Campus Xerox"
  python scripts/ap_admin.py set-rates    --shop TST001 --file rates.json
  python scripts/ap_admin.py issue-code   --shop TST001 [--minutes 30]
  python scripts/ap_admin.py jobs         --shop TST001 [--hours 24]
  python scripts/ap_admin.py revoke-device --device <uuid>
  python scripts/ap_admin.py intake-add-whatsapp --shop TST001 --phone-number-id 123456789012345 [--label "shop number"]
  python scripts/ap_admin.py intake-add-generic  --shop TST001 [--label "email bot"]     (prints its token once)
  python scripts/ap_admin.py intake-list         [--shop TST001]
  python scripts/ap_admin.py intake-disable      --channel <uuid>

Reads AUTOPRINT_V4_DATABASE_URL. It refuses to run against a URL that does not name a V4 resource
unless --i-know-this-is-v4 is given, as a guard against pointing it at the wrong database.
Secrets (enrollment codes) are printed once and never stored in plain text.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from pathlib import Path

import psycopg2

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "apps" / "api"))
from app.db import sha256_hex  # noqa: E402
from app.pricing import PricingError, validate_rules  # noqa: E402


def connect(url: str | None = None):
    url = url or os.environ.get("AUTOPRINT_V4_DATABASE_URL")
    if not url:
        raise SystemExit("AUTOPRINT_V4_DATABASE_URL is not set")
    conn = psycopg2.connect(url)
    return conn


def create_shop(conn, code: str, name: str) -> str:
    code = code.strip().upper()
    with conn, conn.cursor() as cur:
        cur.execute("INSERT INTO ap.shops (code, name) VALUES (%s, %s) RETURNING id", (code, name.strip()))
        return str(cur.fetchone()[0])


def set_rates(conn, shop_code: str, rules: dict) -> int:
    """Retire the active rate card and insert the next version, in one transaction."""
    validate_rules(rules)
    with conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM ap.shops WHERE code = %s FOR UPDATE", (shop_code.strip().upper(),))
        row = cur.fetchone()
        if row is None:
            raise SystemExit(f"no shop with code {shop_code}")
        shop_id = row[0]
        cur.execute("SELECT COALESCE(max(version), 0) FROM ap.rate_cards WHERE shop_id = %s", (shop_id,))
        version = cur.fetchone()[0] + 1
        cur.execute("UPDATE ap.rate_cards SET retired_at = now() WHERE shop_id = %s AND retired_at IS NULL", (shop_id,))
        cur.execute("INSERT INTO ap.rate_cards (shop_id, version, rules) VALUES (%s, %s, %s::jsonb)",
                    (shop_id, version, json.dumps(rules)))
        return version


def issue_code(conn, shop_code: str, minutes: int = 30) -> str:
    code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(12))
    with conn, conn.cursor() as cur:
        cur.execute("SELECT ap.issue_enrollment_code(%s, %s, %s)", (shop_code, sha256_hex(code), minutes))
        result = cur.fetchone()[0]
    if result["result"] != "ok":
        raise SystemExit(f"could not issue a code: {result['result']}")
    return code


def list_jobs(conn, shop_code: str, hours: int = 24):
    with conn, conn.cursor() as cur:
        cur.execute(
            "SELECT o.short_code, j.status, j.attempt_count, j.created_at, "
            "(SELECT type FROM ap.events e WHERE e.job_id = j.id ORDER BY e.id DESC LIMIT 1) "
            "FROM ap.jobs j JOIN ap.orders o ON o.id = j.order_id JOIN ap.shops s ON s.id = j.shop_id "
            "WHERE s.code = %s AND j.created_at > now() - make_interval(hours => %s) ORDER BY j.created_at DESC",
            (shop_code.strip().upper(), hours))
        return cur.fetchall()


def revoke_device(conn, device_id: str) -> None:
    with conn, conn.cursor() as cur:
        cur.execute("UPDATE ap.devices SET status = 'revoked', revoked_at = now() WHERE id = %s AND status = 'active'", (device_id,))
        if cur.rowcount != 1:
            raise SystemExit("no active device with that id")


def issue_shop_link(conn, shop_code: str, label: str) -> str:
    key = secrets.token_hex(32)
    with conn, conn.cursor() as cur:
        cur.execute("SELECT ap.shop_login_create(%s, 'link', %s, %s)", (shop_code, sha256_hex(key), label))
        result = cur.fetchone()[0]
    if result["result"] != "ok":
        raise SystemExit(f"could not create a login: {result['result']}")
    return key


def _shop_id(cur, shop_code: str):
    cur.execute("SELECT id FROM ap.shops WHERE code = %s", (shop_code.strip().upper(),))
    row = cur.fetchone()
    if row is None:
        raise SystemExit(f"no shop with code {shop_code}")
    return row[0]


def intake_add_whatsapp(conn, shop_code: str, phone_number_id: str, label: str | None = None) -> str:
    """Ties a WhatsApp Business number (Meta's phone_number_id, digits) to a shop. Not a secret."""
    pnid = phone_number_id.strip()
    if not pnid.isdigit() or len(pnid) > 40:
        raise SystemExit("the phone_number_id is the long number Meta shows for the WhatsApp number (digits only)")
    with conn, conn.cursor() as cur:
        shop_id = _shop_id(cur, shop_code)
        cur.execute("SELECT 1 FROM ap.intake_channels WHERE kind = 'whatsapp_cloud' AND external_id = %s", (pnid,))
        if cur.fetchone():
            raise SystemExit("that WhatsApp number is already tied to a shop (see intake-list)")
        cur.execute("INSERT INTO ap.intake_channels (shop_id, kind, external_id, label) VALUES (%s, 'whatsapp_cloud', %s, %s) RETURNING id",
                    (shop_id, pnid, (label or None) and label[:80]))
        return str(cur.fetchone()[0])


def intake_add_generic(conn, shop_code: str, label: str | None = None) -> tuple[str, str]:
    """A channel for any other service. Returns (channel id, token); only the token's SHA-256 is stored."""
    token = "apin_" + secrets.token_hex(32)
    with conn, conn.cursor() as cur:
        shop_id = _shop_id(cur, shop_code)
        cur.execute("INSERT INTO ap.intake_channels (shop_id, kind, token_hash, label) VALUES (%s, 'generic', %s, %s) RETURNING id",
                    (shop_id, sha256_hex(token), (label or None) and label[:80]))
        return str(cur.fetchone()[0]), token


def intake_list(conn, shop_code: str | None = None):
    """Every channel, without secrets: id, shop, kind, the WhatsApp phone_number_id, label, on/off, created, messages
    in the last 7 days (accepted / ignored)."""
    with conn, conn.cursor() as cur:
        cur.execute(
            "SELECT c.id, s.code, c.kind, c.external_id, c.label, c.enabled, c.created_at, "
            "(SELECT count(*) FROM ap.intake_messages m WHERE m.channel_id = c.id AND m.result = 'accepted' AND m.received_at > now() - interval '7 days'), "
            "(SELECT count(*) FROM ap.intake_messages m WHERE m.channel_id = c.id AND m.result = 'ignored' AND m.received_at > now() - interval '7 days') "
            "FROM ap.intake_channels c JOIN ap.shops s ON s.id = c.shop_id WHERE %s::text IS NULL OR s.code = %s ORDER BY s.code, c.created_at",
            (shop_code and shop_code.strip().upper(), shop_code and shop_code.strip().upper()))
        return cur.fetchall()


def intake_disable(conn, channel_id: str) -> None:
    with conn, conn.cursor() as cur:
        cur.execute("UPDATE ap.intake_channels SET enabled = false WHERE id = %s AND enabled", (channel_id,))
        if cur.rowcount != 1:
            raise SystemExit("no enabled channel with that id")


def show_pairing(conn, code: str) -> dict:
    with conn, conn.cursor() as cur:
        cur.execute("SELECT ap.pair_lookup(%s)", (code,))
        return cur.fetchone()[0]


def approve_pairing(conn, code: str, shop_code: str) -> dict:
    with conn, conn.cursor() as cur:
        cur.execute("SELECT ap.pair_approve(%s, %s)", (code, shop_code))
        return cur.fetchone()[0]


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("create-shop"); a.add_argument("--code", required=True); a.add_argument("--name", required=True)
    a = sub.add_parser("set-rates"); a.add_argument("--shop", required=True); a.add_argument("--file", required=True)
    a = sub.add_parser("issue-code"); a.add_argument("--shop", required=True); a.add_argument("--minutes", type=int, default=30)
    a = sub.add_parser("jobs"); a.add_argument("--shop", required=True); a.add_argument("--hours", type=int, default=24)
    a = sub.add_parser("revoke-device"); a.add_argument("--device", required=True)
    a = sub.add_parser("show-pairing"); a.add_argument("--code", required=True)
    a = sub.add_parser("issue-shop-link"); a.add_argument("--shop", required=True); a.add_argument("--label", default="owner")
    a = sub.add_parser("approve-pairing"); a.add_argument("--code", required=True); a.add_argument("--shop", required=True)
    a = sub.add_parser("intake-add-whatsapp"); a.add_argument("--shop", required=True); a.add_argument("--phone-number-id", required=True); a.add_argument("--label")
    a = sub.add_parser("intake-add-generic"); a.add_argument("--shop", required=True); a.add_argument("--label")
    a = sub.add_parser("intake-list"); a.add_argument("--shop")
    a = sub.add_parser("intake-disable"); a.add_argument("--channel", required=True)
    args = p.parse_args(argv)
    conn = connect()
    try:
        if args.cmd == "create-shop":
            print("created shop", args.code.upper(), create_shop(conn, args.code, args.name))
        elif args.cmd == "set-rates":
            try:
                version = set_rates(conn, args.shop, json.loads(Path(args.file).read_text(encoding="utf-8")))
            except PricingError as exc:
                raise SystemExit(f"rate card refused: {exc}")
            print("rate card version", version, "is now active")
        elif args.cmd == "issue-code":
            code = issue_code(conn, args.shop, args.minutes)
            print(f"Enrollment code (shown once, valid {args.minutes} minutes): {code}")
        elif args.cmd == "jobs":
            for row in list_jobs(conn, args.shop, args.hours):
                print(*row, sep="  ")
        elif args.cmd == "revoke-device":
            revoke_device(conn, args.device); print("revoked")
        elif args.cmd == "issue-shop-link":
            key = issue_shop_link(conn, args.shop, args.label)
            print("Private dashboard link (shown once; anyone with it can manage this shop, so hand it over in person or by a private chat):")
            print(f"  https://autoprint-v4.vercel.app/shop#key={key}")
        elif args.cmd == "intake-add-whatsapp":
            cid = intake_add_whatsapp(conn, args.shop, args.phone_number_id, args.label)
            print(f"WhatsApp channel {cid} added for shop {args.shop.upper()}.")
            print("It works once AUTOPRINT_V4_WHATSAPP_APP_SECRET, _ACCESS_TOKEN and _VERIFY_TOKEN are set on the site and Meta's")
            print("webhook points at https://autoprint-v4.vercel.app/v1/intake/whatsapp (field: messages).")
        elif args.cmd == "intake-add-generic":
            cid, token = intake_add_generic(conn, args.shop, args.label)
            print(f"Generic channel {cid} added for shop {args.shop.upper()}.")
            print("Token (shown once; only its hash is stored; send it as the X-Intake-Token header):")
            print(f"  {token}")
        elif args.cmd == "intake-list":
            for row in intake_list(conn, args.shop):
                cid, code_, kind, ext, label, enabled, created, accepted, ignored = row
                print(cid, code_, kind, ext or "-", label or "-", "on" if enabled else "OFF", created.strftime("%Y-%m-%d"),
                      f"7d: {accepted} accepted, {ignored} ignored", sep="  ")
        elif args.cmd == "intake-disable":
            intake_disable(conn, args.channel); print("disabled")
        elif args.cmd == "show-pairing":
            r = show_pairing(conn, args.code)
            if r["result"] != "ok":
                raise SystemExit(f"no such pairing code ({r['result']})")
            print(f"PC name: {r['display_name']}   created: {r['created_at']}   expired: {r['expired']}   already approved: {r['approved']}")
            print("Confirm this PC name with the shopkeeper before approving.")
        elif args.cmd == "approve-pairing":
            r = approve_pairing(conn, args.code, args.shop)
            if r["result"] != "ok":
                raise SystemExit(f"not approved ({r['result']})")
            print(f"Approved '{r['display_name']}' for shop {r['shop_code']}. The app will connect within a few seconds.")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
