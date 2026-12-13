"""Founder: the pilot's daily numbers, one line per day, and a CSV to keep (migration 0025, decision G-50).

  PY scripts/ap_pilot.py                    every shop, last 35 days
  PY scripts/ap_pilot.py ABC123 --days 28   one shop
  PY scripts/ap_pilot.py --recompute        sum the days again first (after a fix)

The server sums each finished India day by itself (at the first shop check-in after 03:00 IST), so this script only
reads. The CSV goes to dist/pilot/ (git-ignored): keep it, the raw WhatsApp rows behind some numbers last 30 days.
Reads AUTOPRINT_V4_MAINTENANCE_TOKEN from .env and never prints it. Counts and times only; no customer data."""
import argparse
import csv
import sys
from datetime import date
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://autoprint-v4.vercel.app"
HTTP = httpx                        # tests swap this for a test client
TARGET_WHATSAPP_ORDERS_PER_DAY = 20   # pilot goal by week 3 (brief, section 8)

COLUMNS = [  # (metric, short heading)
    ("wa_files", "WA PDFs"), ("wa_confirmed", "WA conf"), ("wa_abandoned", "WA drop"), ("orders_whatsapp", "WA ord"),
    ("orders_web", "QR ord"), ("jobs_completed", "printed"), ("jobs_rejected", "reject"), ("jobs_expired", "no answer"),
    ("jobs_needed_person", "attn"), ("pages_completed", "pages"), ("paise_completed", "Rs"), ("approve_wait_p50_s", "wait p50"),
    ("wa_customers", "WA cust"), ("wa_customers_returning", "return"), ("upi_link_taps", "UPI taps"), ("shop_app_away", "PC away"),
]


def token() -> str:
    env = dict(l.split("=", 1) for l in (ROOT / ".env").read_text().splitlines() if l and not l.startswith("#") and "=" in l)
    return env["AUTOPRINT_V4_MAINTENANCE_TOKEN"]


def fetch(days: int, recompute: bool) -> list[dict]:
    r = HTTP.get(BASE + "/v1/internal/pilot", params={"days": days, "recompute": str(recompute).lower()},
                 headers={"X-Maintenance-Token": token()}, timeout=120)
    if r.status_code != 200:
        raise SystemExit(f"could not get the pilot numbers ({r.status_code}): {r.text[:200]}")
    return r.json()["days"]


def cell(key: str, v) -> str:
    if v is None:
        return "-"
    if key == "paise_completed":
        return f"{v / 100:.0f}"
    if key.endswith("_s"):
        return f"{v // 60}m{v % 60:02d}" if v >= 60 else f"{v}s"
    return str(v)


def table(rows: list[dict]) -> str:
    head = ["day"] + [h for _, h in COLUMNS]
    body = [[r["day"][5:]] + [cell(k, r["metrics"].get(k)) for k, _ in COLUMNS] for r in rows]
    widths = [max(len(x) for x in col) for col in zip(head, *body)]
    fmt = lambda cells: "  ".join(c.rjust(w) for c, w in zip(cells, widths))
    return "\n".join([fmt(head)] + [fmt(b) for b in body])


def summary(rows: list[dict]) -> str:
    if not rows:
        return "No days yet."
    m = [r["metrics"] for r in rows]
    s = lambda k: sum(x.get(k, 0) or 0 for x in m)
    active = [x for x in m if x.get("orders", 0)]
    last7 = m[-7:]
    wa7 = sum(x.get("orders_whatsapp", 0) for x in last7) / max(1, len(last7))
    files = s("wa_files")
    lines = [
        f"{len(rows)} days, {len(active)} with orders. Orders: {s('orders')} ({s('orders_whatsapp')} WhatsApp, {s('orders_web')} QR/web).",
        f"WhatsApp orders a day, last 7 days: {wa7:.1f} (goal {TARGET_WHATSAPP_ORDERS_PER_DAY} by week 3).",
        f"WhatsApp PDFs that became orders: {s('wa_confirmed')} of {files}" + (f" ({100 * s('wa_confirmed') / files:.0f}%)" if files else "") +
        f"; dropped without Confirm: {s('wa_abandoned')}.",
        f"Printed: {s('jobs_completed')} requests, {s('pages_completed')} pages, Rs {s('paise_completed') / 100:.0f}. "
        f"Rejected {s('jobs_rejected')}, not answered in time {s('jobs_expired')}, needed a person {s('jobs_needed_person')}.",
        f"UPI pay link taps: {s('upi_link_taps')}. Shop computer came back after 15+ min away: {s('shop_app_away')} times.",
    ]
    return "\n".join(lines)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("shop", nargs="?", help="shop code, like ABC123 (default: every shop)")
    p.add_argument("--days", type=int, default=35)
    p.add_argument("--recompute", action="store_true")
    p.add_argument("--no-csv", action="store_true")
    a = p.parse_args(argv)
    rows = fetch(a.days, a.recompute)
    shops = sorted({r["scope"] for r in rows if r["scope"] != "whatsapp"})
    if a.shop:
        shops = [c for c in shops if c == a.shop.strip().upper()]
        if not shops:
            print(f"No numbers for {a.shop} yet.")
    for code in shops:
        mine = [r for r in rows if r["scope"] == code]
        if not any(r["metrics"].get("orders") or r["metrics"].get("wa_files") for r in mine):
            continue                                   # a shop with nothing in the window is left out
        print(f"\n== {code} ==\n{table(mine)}\n\n{summary(mine)}")
    wa = [r for r in rows if r["scope"] == "whatsapp"]
    totals: dict[str, int] = {}
    for r in wa:
        for k, v in r["metrics"].items():
            totals[k] = totals.get(k, 0) + v
    if totals:
        print("\n== WhatsApp number, messages by outcome ==")
        for k, v in sorted(totals.items(), key=lambda kv: -kv[1]):
            print(f"  {v:6d}  {k}")
    if not a.no_csv and rows:
        out = ROOT / "dist" / "pilot" / f"pilot_{date.today():%Y%m%d}.csv"
        out.parent.mkdir(parents=True, exist_ok=True)
        keys = sorted({k for r in rows for k in r["metrics"]})
        with out.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["day", "scope"] + keys)
            for r in rows:
                w.writerow([r["day"], r["scope"]] + [r["metrics"].get(k, "") for k in keys])
        print(f"\nSaved {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
