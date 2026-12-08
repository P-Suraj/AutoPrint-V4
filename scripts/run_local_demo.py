"""The whole of AutoPrint on this PC with payment by UPI, using the real FinFlow V2 service. No real money, nothing live.

Starts FinFlow V2 (F:\\Projects\\finflow-V2, port 8100), a scratch AutoPrint database (local PostgreSQL on port 55432),
the AutoPrint API (port 8000) talking to FinFlow, and the website (port 5173). Creates a shop "DEM001", gives it a
made-up UPI ID the way a shopkeeper would on the dashboard, and switches online payments on.
The live site, the live database and the installed Windows app are never touched.

  apps\\api\\.venv\\Scripts\\python.exe scripts\\run_local_demo.py          start everything and wait (Ctrl+C stops it)
  apps\\api\\.venv\\Scripts\\python.exe scripts\\run_local_demo.py check    no waiting: three orders through every step, then stop
  apps\\api\\.venv\\Scripts\\python.exe scripts\\run_local_demo.py phone [UPI_ID "NAME"]
                                                                          the same, reachable from a phone on the same Wi-Fi, for the
                                                                          phone app (apps\\mobile, Expo Go). With a UPI ID of your own
                                                                          the shop is paid there: REAL money moves if you pay.

The UPI ID is made up (demo.printshop@upi): the "Pay with a UPI app" button and the QR code are real, but do NOT pay,
the money would go nowhere useful. Press "I have paid" to carry on.
The shopkeeper's private dashboard link is written to dist\\LOCAL_DEMO.txt (git-ignored), not shown on screen.
"""
import hashlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import psycopg2

ROOT = Path(__file__).resolve().parent.parent
FINFLOW = ROOT.parent / "finflow-V2"
sys.path.insert(0, str(ROOT / "supabase" / "tests"))
sys.path.insert(0, str(ROOT / "apps" / "api" / "tests"))
from dbtools import build_database, drop_database  # noqa: E402
import pdfs  # noqa: E402

PY = sys.executable
API_PORT, WEB_PORT, FF_PORT = 8000, 5173, 8100
API, WEB, FF = f"http://127.0.0.1:{API_PORT}", f"http://127.0.0.1:{WEB_PORT}", f"http://127.0.0.1:{FF_PORT}"
MOBILE_ENV = ROOT / "apps" / "mobile" / ".env.local"          # git-ignored; tells the phone app which server to use
NPX = shutil.which("npx") or "npx"
SHOP = "DEM001"
DB_NAME = "v4_local_demo"
UPI_ID, PAYEE = "demo.printshop@upi", "Demo Print Shop"
RULES = {"bw": {"simplex": [{"from_sides": 1, "to_sides": None, "paise_per_side": 200}],
                "duplex": [{"from_sides": 1, "to_sides": None, "paise_per_side": 120}]},
         "color": {"simplex": [{"from_sides": 1, "to_sides": None, "paise_per_side": 1000}],
                   "duplex": [{"from_sides": 1, "to_sides": None, "paise_per_side": 800}]}}


def wait_port(port: int, name: str, seconds: int = 90) -> None:
    end = time.time() + seconds
    while time.time() < end:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
            return
        except OSError:
            time.sleep(0.5)
    raise SystemExit(f"{name} did not start on port {port}")


def wifi_address() -> str:
    """This PC's address on the local network (what a phone on the same Wi-Fi must use). Nothing is sent."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        raise SystemExit("This PC does not seem to be on a network. Connect it to the same Wi-Fi as the phone first.")
    finally:
        s.close()


def ok(r: httpx.Response) -> httpx.Response:
    assert r.status_code < 400, f"{r.request.method} {r.request.url.path} answered {r.status_code}: {r.text[:300]}"
    return r


def founder(http: httpx.Client, token: str, path: str, body: dict) -> dict:
    return ok(http.post(f"{API}/v1/internal/{path}", json=body, headers={"X-Maintenance-Token": token})).json()


def send_order(http: httpx.Client, files: int) -> tuple[str, dict, dict]:
    """A customer sends an order with this many files through the website's own address. Returns (id, headers, answer)."""
    order = ok(http.post(f"{WEB}/v1/shops/{SHOP}/orders")).json()
    oid, h = order["order_id"], {"X-Order-Secret": order["order_secret"]}
    items = []
    for i in range(files):
        pdf = pdfs.blank(2 + i)
        doc = ok(http.post(f"{WEB}/v1/orders/{oid}/documents", headers=h,
                           json={"file_name": f"demo{i + 1}.pdf", "byte_size": len(pdf), "content_type": "application/pdf"})).json()
        ok(http.put(doc["upload_url"], content=pdf, headers=doc["upload_headers"]))
        ok(http.post(f"{WEB}/v1/orders/{oid}/documents/{doc['document_id']}/finalize", headers=h))
        items.append({"document_id": doc["document_id"], "options": {"copies": 1}})
    quote = ok(http.post(f"{WEB}/v1/orders/{oid}/quote", headers=h, json={"items": items})).json()
    sent = ok(http.post(f"{WEB}/v1/orders/{oid}/submit", headers=h, json={"quote_id": quote["quote_id"]})).json()
    return oid, h, sent


def a_shop_computer(http: httpx.Client, database_url: str) -> dict:
    """Connects a pretend shop computer the way the founder's enrolment code does. Returns its two headers."""
    code = secrets.token_hex(8).upper()
    conn = psycopg2.connect(database_url)
    try:
        conn.autocommit = True
        conn.cursor().execute("SELECT ap.issue_enrollment_code(%s, %s, 30)", (SHOP, hashlib.sha256(code.encode()).hexdigest()))
    finally:
        conn.close()
    dev = ok(http.post(f"{API}/v1/agent/enroll", json={"enrollment_code": code, "display_name": "DEMO-CHECK-PC"})).json()
    return {"X-Device-Id": dev["device_id"], "X-Device-Secret": dev["device_secret"]}


def check(http: httpx.Client, database_url: str, ff_key: str) -> None:
    """Two orders through every step of paying by UPI, with the real FinFlow V2 in the middle."""
    ff = {"X-Service-Key": ff_key, "X-Service-Environment": "sandbox"}
    device = a_shop_computer(http, database_url)
    jobs = lambda: {j["job_id"]: j for j in ok(http.get(f"{API}/v1/agent/jobs", headers=device)).json()["jobs"]}  # noqa: E731
    view = lambda oid, h: ok(http.get(f"{WEB}/v1/orders/{oid}", headers=h)).json()  # noqa: E731

    shop = ok(http.get(f"{WEB}/v1/shops/{SHOP}")).json()
    assert shop["online_payments"] is True, shop

    print("Order 1: one file. Pay, 'I have paid', the shopkeeper approves.")
    oid, h, sent = send_order(http, 1)
    assert (sent["payment_mode"], sent["payment_status"]) == ("finflow", "pending"), sent
    v = view(oid, h)
    assert v["jobs"][0]["status"] == "awaiting_payment" and v["pay_by"] and v["payment_rail"] == "upi_direct", v
    assert jobs() == {}, "the shop must not see a request nobody has paid for"
    pay = ok(http.post(f"{WEB}/v1/orders/{oid}/pay", headers=h)).json()
    assert ok(http.post(f"{WEB}/v1/orders/{oid}/pay", headers=h)).json()["checkout_url"] == pay["checkout_url"], "Pay twice must be one payment"
    assert pay["checkout_url"].startswith(FF + "/pay/"), "the pay page must be FinFlow's"
    page = ok(http.get(pay["checkout_url"])).text
    rupees = f"{sent['amount_paise'] // 100}.{sent['amount_paise'] % 100:02d}"
    assert f"pa={UPI_ID}" in page and f"am={rupees}" in page and "I have paid" in page, "the pay page must carry the shop's UPI ID and the amount"
    assert v["short_code"] in page, "the pay page must name the order"
    print(f"  sent Rs {rupees}; FinFlow's pay page shows the shop's UPI ID, the amount and order {v['short_code']}")
    back = http.post(pay["checkout_url"].rstrip("/") + "/claimed")
    assert back.status_code == 303 and back.headers["location"] == f"{WEB}/o/{oid}?from=payment", (back.status_code, back.headers.get("location"))
    for _ in range(20):                                       # FinFlow tells AutoPrint; normally at once
        v = view(oid, h)
        if v["payment_claimed"]:
            break
        time.sleep(0.25)
    assert v["payment_claimed"] is True and v["payment_status"] == "pending" and v["jobs"][0]["status"] == "awaiting_approval", v
    seen = jobs()
    job_id = v["jobs"][0]["job_id"]
    assert seen[job_id]["payment_status"] == "pending" and seen[job_id]["payment_rail"] == "upi_direct", seen
    assert ok(http.post(f"{API}/v1/agent/claim", headers=device)).json()["status"] == "no_job", "'I have paid' must not print anything"
    print("  'I have paid': the shop now sees it as 'customer says paid'; nothing can print yet")
    ok(http.post(f"{API}/v1/agent/jobs/{job_id}/approve", headers=device))
    v = view(oid, h)
    assert v["payment_status"] == "paid" and v["jobs"][0]["status"] == "approved", v
    intent_id = None
    for _ in range(20):                                       # AutoPrint tells FinFlow after it has answered the shop
        events = ok(http.get(f"{FF}/internal/v1/events?after=0&limit=200", headers=ff)).json()["events"]
        captured = [json.loads(e["body"]) for e in events if e["type"] == "payment.captured"]
        mine = [e for e in captured if e["payload"]["external_order_id"] == oid]
        if mine:
            intent_id = mine[0]["payload"]["payment_id"]
            break
        time.sleep(0.25)
    assert intent_id, "FinFlow was not told that the shopkeeper confirmed the payment"
    assert ok(http.get(f"{FF}/internal/v1/payment-intents/{intent_id}", headers=ff)).json()["status"] == "captured"
    assert ok(http.post(f"{API}/v1/agent/claim", headers=device)).json()["status"] == "claimed", "an approved, paid job must be printable"
    print("  the shopkeeper approved: payment 'paid' in AutoPrint and 'captured' in FinFlow; the job went to the printer queue")

    print("Order 2: two files. The shopkeeper confirms with one file and rejects the other.")
    oid, h, sent = send_order(http, 2)
    pay = ok(http.post(f"{WEB}/v1/orders/{oid}/pay", headers=h)).json()
    http.post(pay["checkout_url"].rstrip("/") + "/claimed")
    for _ in range(20):
        v = view(oid, h)
        if v["payment_claimed"]:
            break
        time.sleep(0.25)
    first, second = v["jobs"][0], v["jobs"][1]
    ok(http.post(f"{API}/v1/agent/jobs/{first['job_id']}/approve", headers=device))
    ok(http.post(f"{API}/v1/agent/jobs/{second['job_id']}/reject", headers=device, json={"reason": "demo"}))
    for _ in range(40):                                       # the refund is asked for after the answer has gone out
        v = view(oid, h)
        if v["refund_status"] == "failed":
            break
        time.sleep(0.5)
    owed = [j for j in v["jobs"] if j["job_id"] == second["job_id"]][0]
    assert v["refund_status"] == "failed" and v["refund_paise"] == owed["amount_paise"] and owed["refund_status"] == "failed", v
    assert jobs()[second["job_id"]]["refund_status"] == "failed"
    print(f"  one file approved, one rejected: the shop owes Rs {v['refund_paise'] / 100:.2f} back, shown to both sides")

    print("Order 3: the shopkeeper says the money did not arrive.")
    oid, h, sent = send_order(http, 1)
    pay = ok(http.post(f"{WEB}/v1/orders/{oid}/pay", headers=h)).json()
    http.post(pay["checkout_url"].rstrip("/") + "/claimed")
    for _ in range(20):
        v = view(oid, h)
        if v["payment_claimed"]:
            break
        time.sleep(0.25)
    ok(http.post(f"{API}/v1/agent/jobs/{v['jobs'][0]['job_id']}/reject", headers=device, json={"reason": "demo"}))
    v = view(oid, h)
    assert v["payment_status"] == "failed" and v["refund_status"] is None and v["status"] == "closed", v
    print("  rejected: the order is closed unpaid and nothing is owed")


def main() -> int:
    arg = sys.argv[1] if len(sys.argv) > 1 else "run"
    if arg not in {"run", "check", "phone"}:
        raise SystemExit(__doc__)
    phone = arg == "phone"
    upi_id, payee = (sys.argv[2], sys.argv[3]) if phone and len(sys.argv) >= 4 else (UPI_ID, PAYEE)
    # In phone mode every address a phone is given (uploads, the pay page, the way back) is this PC's Wi-Fi address,
    # and the three services listen on the network instead of on this PC only. Only for a trial on a trusted Wi-Fi.
    host = wifi_address() if phone else "127.0.0.1"
    bind = "0.0.0.0" if phone else "127.0.0.1"
    api_out, web_out, ff_out = f"http://{host}:{API_PORT}", f"http://{host}:{WEB_PORT}", f"http://{host}:{FF_PORT}"
    if not (FINFLOW / "scripts" / "run_local.py").exists():
        raise SystemExit(f"FinFlow V2 was not found at {FINFLOW}")
    for port in (API_PORT, WEB_PORT, FF_PORT):
        s = socket.socket()
        if s.connect_ex(("127.0.0.1", port)) == 0:
            raise SystemExit(f"port {port} is already in use; stop whatever is using it first")
        s.close()
    drop_database(DB_NAME)
    url = build_database(DB_NAME)
    tmp = Path(tempfile.mkdtemp(prefix="ap_demo_"))
    token, ff_key, ff_secret = secrets.token_hex(24), secrets.token_hex(24), secrets.token_hex(24)
    ff_env = dict(os.environ, FINFLOW_SERVICE_KEY=ff_key, FINFLOW_SIGNING_SECRET=ff_secret, FINFLOW_ENVIRONMENT="sandbox",
                  FINFLOW_PORT=str(FF_PORT), FINFLOW_PUBLIC_BASE_URL=ff_out, FINFLOW_HOST=bind,
                  FINFLOW_AUTOPRINT_WEBHOOK_URL=f"{API}/v1/webhooks/finflow")
    env = dict(os.environ, AUTOPRINT_V4_DATABASE_URL=url, AUTOPRINT_V4_STORAGE_BACKEND="local",
               AUTOPRINT_V4_LOCAL_STORAGE_DIR=str(tmp / "files"), AUTOPRINT_V4_SIGNING_KEY=secrets.token_hex(32),
               # the website reaches the API through its own address; a phone app is given the API's address itself
               AUTOPRINT_V4_PUBLIC_BASE_URL=api_out if phone else WEB, AUTOPRINT_V4_WEB_BASE_URL=web_out,
               AUTOPRINT_V4_FINFLOW_BACKEND="http", AUTOPRINT_V4_FINFLOW_URL=FF, AUTOPRINT_V4_FINFLOW_SERVICE_KEY=ff_key,
               AUTOPRINT_V4_FINFLOW_WEBHOOK_SECRET=ff_secret, AUTOPRINT_V4_FINFLOW_ENVIRONMENT="sandbox",
               AUTOPRINT_V4_MAINTENANCE_TOKEN=token, AUTOPRINT_V4_ENVIRONMENT="development")
    procs = []
    try:
        procs.append(subprocess.Popen([str(FINFLOW / ".venv" / "Scripts" / "python.exe"), "scripts/run_local.py"], cwd=FINFLOW,
                                      env=ff_env, stdout=subprocess.DEVNULL))
        procs.append(subprocess.Popen([PY, "-m", "uvicorn", "app.asgi:app", "--host", bind, "--port", str(API_PORT), "--log-level", "warning"],
                                      cwd=ROOT / "apps" / "api", env=env))
        procs.append(subprocess.Popen([NPX, "vite", "--port", str(WEB_PORT), "--strictPort", "--host", bind],
                                      cwd=ROOT / "apps" / "web", env=env, shell=os.name == "nt", stdout=subprocess.DEVNULL))
        wait_port(FF_PORT, "FinFlow V2"); wait_port(API_PORT, "API"); wait_port(WEB_PORT, "website")
        with httpx.Client(timeout=30) as http:
            founder(http, token, "shop", {"code": SHOP, "name": "Demo Print Shop", "rules": RULES})
            key = founder(http, token, "shop-login", {"shop_code": SHOP, "label": "local-demo"})["key"]
            # what the shopkeeper does on the dashboard: type the UPI ID, then switch online payments on
            saved = ok(http.post(f"{API}/v1/shop/payments/upi", headers={"X-Shop-Key": key}, json={"upi_id": upi_id, "payee_name": payee})).json()
            assert saved["payments_available"] and saved["payment_rail"] == "upi_direct" and not saved["auto_available"], saved
            on = ok(http.post(f"{API}/v1/shop/settings", headers={"X-Shop-Key": key}, json={"online_payments": True})).json()
            assert on["online_payments"] is True, on
            if arg == "check":
                check(http, url, ff_key)
                print("PASS", flush=True)
                return 0
        note = ROOT / "dist" / "LOCAL_DEMO.txt"
        note.parent.mkdir(exist_ok=True)
        note.write_text(f"Local demo only. This link stops working when the demo is stopped.\n{WEB}/shop#key={key}\n", encoding="utf-8")
        if phone:
            MOBILE_ENV.write_text(f"EXPO_PUBLIC_API_URL={api_out}\n", encoding="utf-8")
        print(json.dumps({
            "customer_page": f"{web_out}/s/{SHOP}",
            "shopkeeper_dashboard_link_is_in": str(note),
            "shop_upi_id": (f"{upi_id}: made up, do not really pay" if upi_id == UPI_ID
                            else f"{upi_id}: REAL. Paying sends real money to this UPI ID"),
            **({"phone_app": [
                "In a NEW PowerShell window:",
                "cd F:\\Projects\\AutoPrint-V4\\apps\\mobile",
                "npx expo start --clear",
                "then scan the QR code it shows with the Expo Go app; in the app type the shop code " + SHOP,
                "If the phone cannot connect: allow Python and Node through Windows Firewall on private networks (ports 8000, 8100, 8081).",
            ]} if phone else {}),
            "windows_app_test_copy": [
                '$env:AUTOPRINT_DATA_DIR = "F:\\ap-local-data"',
                f'$env:AUTOPRINT_API_URL  = "{API}"',
                '& "C:\\Program Files\\dotnet\\dotnet.exe" run --project F:\\Projects\\AutoPrint-V4\\apps\\desktop\\src\\AutoPrint.Desktop',
            ],
            "stop": "Ctrl+C",
        }, indent=2), flush=True)
        while all(p.poll() is None for p in procs):
            time.sleep(1)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        for p in procs:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True) if os.name == "nt" else p.terminate()
        time.sleep(1)
        try:
            drop_database(DB_NAME)
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)
        if phone:
            MOBILE_ENV.unlink(missing_ok=True)                # the phone app goes back to its default server


if __name__ == "__main__":
    sys.exit(main())
