"""Razorpay TEST-mode run on a Vercel PREVIEW deployment of the Razorpay branch (founder's plan, 8 Dec 2026;
docs/RAZORPAY_TEST_MODE.md "Vercel PREVIEW test"). Talks ONLY to the preview: it refuses the live site's address.

  PY scripts\\razorpay_preview.py check        /health and /health/ready of the preview
  PY scripts\\razorpay_preview.py migrate      check (and apply any newer) migrations on the preview's own database.
                                              A NEW empty database is set up ONCE first: paste supabase\\_combined.sql
                                              (made by scripts\\combine_migrations.py) into Supabase > SQL Editor > Run
  PY scripts\\razorpay_preview.py setup        test shop TST001 with prices, "Customers pay online first" ON, and one
                                              test shop computer (paired the way the Windows app pairs)
  PY scripts\\razorpay_preview.py webhook      the webhook URL to give Razorpay (the bypass secret is NOT printed)
  PY scripts\\razorpay_preview.py status       TST001's jobs as the shop computer sees them, and the payments report
  PY scripts\\razorpay_preview.py reject       the shop computer rejects every TST001 job waiting for approval
  PY scripts\\razorpay_preview.py maintenance  run maintenance once (sends due refunds; a preview has no scheduler)

(PY = apps\\api\\.venv\\Scripts\\python.exe)

Reads from the git-ignored .env (never printed):
  AUTOPRINT_V4_PREVIEW_URL                 the preview's branch address, https://...vercel.app
  AUTOPRINT_V4_PREVIEW_MAINTENANCE_TOKEN   the preview's own maintenance token (not the live one)
  VERCEL_AUTOMATION_BYPASS_SECRET          Vercel > Deployment Protection > Protection Bypass for Automation
The test shop computer's id and secret are kept in %TEMP%\\ap_razorpay_preview\\state.json, never printed.
"""
import json
import re
import secrets
import sys
import tempfile
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
SHOP = "TST001"
LIVE = ("autoprint-v4.vercel.app",)
RULES = {"bw": {"simplex": [{"from_sides": 1, "to_sides": None, "paise_per_side": 200}],
                "duplex": [{"from_sides": 1, "to_sides": None, "paise_per_side": 150}]},
         "color": {"simplex": [{"from_sides": 1, "to_sides": None, "paise_per_side": 1000}],
                   "duplex": [{"from_sides": 1, "to_sides": None, "paise_per_side": 800}]}}
EVENTS = ["payment_link.paid", "payment_link.expired", "payment_link.cancelled", "refund.processed", "refund.failed"]
STATE = Path(tempfile.gettempdir()) / "ap_razorpay_preview" / "state.json"


def dotenv() -> dict:
    out = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line and not line.lstrip().startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def config() -> tuple[str, dict]:
    e = dotenv()
    url = e.get("AUTOPRINT_V4_PREVIEW_URL", "").rstrip("/")
    m = re.fullmatch(r"https://([a-z0-9-]+)\.vercel\.app", url)
    if not m or f"{m.group(1)}.vercel.app" in LIVE:
        raise SystemExit("AUTOPRINT_V4_PREVIEW_URL in .env must be the PREVIEW's https://...vercel.app address "
                         "(never the live site). Nothing was sent.")
    token = e.get("AUTOPRINT_V4_PREVIEW_MAINTENANCE_TOKEN", "")
    if len(token) < 32:
        raise SystemExit("AUTOPRINT_V4_PREVIEW_MAINTENANCE_TOKEN is missing in .env. Nothing was sent.")
    headers = {"X-Maintenance-Token": token}
    if e.get("VERCEL_AUTOMATION_BYPASS_SECRET"):
        headers["x-vercel-protection-bypass"] = e["VERCEL_AUTOMATION_BYPASS_SECRET"]
    return url, headers


def client() -> httpx.Client:
    url, headers = config()
    return httpx.Client(base_url=url, headers=headers, timeout=60, follow_redirects=False)


def ok(r: httpx.Response, what: str) -> dict:
    if r.status_code >= 300:
        code = ""
        try:
            code = (r.json().get("error") or {}).get("code") or r.json().get("detail") or ""
        except ValueError:
            code = "(not JSON: Vercel's login page? check VERCEL_AUTOMATION_BYPASS_SECRET)" if r.status_code in (401, 403) else ""
        raise SystemExit(f"{what}: HTTP {r.status_code} {code}")
    return r.json() if r.content else {}


def state() -> dict:
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}


def device_headers() -> dict:
    st = state()
    if "device_id" not in st:
        raise SystemExit("no test shop computer yet: run  scripts\\razorpay_preview.py setup")
    return {"X-Device-Id": st["device_id"], "X-Device-Secret": st["device_secret"]}


def check() -> int:
    with client() as c:
        for path in ("/health", "/health/ready"):
            r = c.get(path)
            print(f"{path}: HTTP {r.status_code}")
    return 0


def migrate() -> int:
    with client() as c:
        res = ok(c.post("/v1/internal/migrate", json={}), "migrate")
    print("applied now:", len(res.get("applied_now", [])), "| newest:", (res.get("applied_total") or ["-"])[-1])
    return 0


def setup() -> int:
    with client() as c:
        ok(c.post("/v1/internal/shop", json={"code": SHOP, "name": "AutoPrint Test Shop", "rules": RULES}), "create shop")
        # ROUTE: 'razorpay' stands for AutoPrint's own (test) account until Route gives each shop a linked account
        ok(c.post("/v1/internal/shop-update", json={"code": SHOP, "finflow_merchant_id": "razorpay",
                                                          "payment_rail": "verified", "online_payments": True,
                                                          "print_mode": "manual"}), "switch online payments on")
        shop = ok(c.get(f"/v1/shops/{SHOP}"), "read shop")
        print(f"Test shop {SHOP}: customers pay online first = {shop.get('online_payments')}")
        if "device_id" in state():
            print("Test shop computer: already paired")
            return 0
        key = ok(c.post("/v1/internal/shop-login", json={"shop_code": SHOP, "label": "razorpay-preview"}), "shop login")["key"]
        poll_token, device_secret = secrets.token_hex(32), secrets.token_hex(32)
        start = ok(c.post("/v1/agent/pair/start", json={"display_name": "Razorpay test PC", "poll_token": poll_token,
                                                         "device_secret": device_secret}), "pair start")
        approved = ok(c.post("/v1/shop/pair/approve", headers={"X-Shop-Key": key}, json={"pair_code": start["pair_code"]}),
                      "pair approve")
        polled = ok(c.post("/v1/agent/pair/poll", json={"poll_token": poll_token}), "pair poll")
        if polled.get("status") != "approved":
            raise SystemExit(f"pairing not approved: {polled.get('status')}")
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps({"device_id": approved["device_id"], "device_secret": device_secret}), encoding="utf-8")
        ok(c.post("/v1/internal/shop-login", json={"shop_code": SHOP, "revoke_label": "razorpay-preview"}), "revoke login")
        print("Test shop computer: paired (its id and secret are in the temp state file, not printed)")
    return 0


def webhook() -> int:
    url, headers = config()
    print(f"Webhook URL:  {url}/v1/webhooks/razorpay?x-vercel-protection-bypass=<your bypass secret>")
    print("              (put your Vercel 'Protection Bypass for Automation' secret in place of <your bypass secret>)")
    print("Events:       " + ", ".join(EVENTS))
    print(f"Customer page: {url}/s/{SHOP}   (open it in the browser where you are signed in to Vercel)")
    if "x-vercel-protection-bypass" not in headers:
        print("NOTE: VERCEL_AUTOMATION_BYPASS_SECRET is not in .env, so this script itself may be stopped by Vercel's login.")
    return 0


def status() -> int:
    with client() as c:
        jobs = ok(c.get("/v1/agent/jobs", headers=device_headers()), "shop computer poll")["jobs"]
        report = ok(c.get(f"/v1/internal/report/{SHOP}"), "report")
    print(f"Jobs the shop computer is given: {len(jobs)}")
    for j in jobs:
        print(f"  {j.get('order_short_code', '?')}: {j['status']} | payment {j.get('payment_status')} | refund {j.get('refund_status')}")
    print("Online payments report:", json.dumps(report.get("online_payments", {}), sort_keys=True))
    return 0


def reject() -> int:
    with client() as c:
        dev = device_headers()
        jobs = [j for j in ok(c.get("/v1/agent/jobs", headers=dev), "poll")["jobs"] if j["status"] == "awaiting_approval"]
        if not jobs:
            print("No job waiting for approval (a job reaches the shop only after the signed payment webhook).")
            return 1
        for j in jobs:
            r = c.post(f"/v1/agent/jobs/{j['job_id']}/reject", headers=dev, json={})
            print(f"Rejected {j.get('order_short_code', j['job_id'][:8])}: HTTP {r.status_code}")
        out = ok(c.post("/v1/internal/maintenance"), "maintenance")
        print("Refunds sent to Razorpay now:", out.get("refunds_sent"), "| failed:", out.get("refunds_failed"))
    return status()


def maintenance() -> int:
    with client() as c:
        out = ok(c.post("/v1/internal/maintenance"), "maintenance")
    print({k: v for k, v in out.items() if isinstance(v, (int, float, bool))})
    return 0


if __name__ == "__main__":
    cmds = {"check": check, "migrate": migrate, "setup": setup, "webhook": webhook, "status": status, "reject": reject,
            "maintenance": maintenance}
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd not in cmds:
        print(__doc__)
        sys.exit(2)
    sys.exit(cmds[cmd]())
