"""The whole of AutoPrint on this PC, with online payments on and a pretend payment service. No real money, nothing live.

Starts a scratch database (local PostgreSQL on port 55432), the API with the pretend payment service
(AUTOPRINT_V4_FINFLOW_BACKEND=fake) and the website, creates a shop "DEM001" that takes payment online, and waits.
The live site, the live database and the installed Windows app are never touched.

  apps\\api\\.venv\\Scripts\\python.exe scripts\\run_local_demo.py            shopkeeper approves each paid request (MANUAL)
  apps\\api\\.venv\\Scripts\\python.exe scripts\\run_local_demo.py auto       a paid request prints by itself (AUTO)
  apps\\api\\.venv\\Scripts\\python.exe scripts\\run_local_demo.py check      no waiting: sends, pays, cancels, checks the refund, stops

The addresses to open are printed. The shopkeeper's private dashboard link is written to dist\\LOCAL_DEMO.txt
(git-ignored), not shown on screen. Stop with Ctrl+C; the scratch database is removed.
"""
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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "supabase" / "tests"))
sys.path.insert(0, str(ROOT / "apps" / "api" / "tests"))
from dbtools import build_database, drop_database  # noqa: E402
import pdfs  # noqa: E402

PY = sys.executable
API_PORT, WEB_PORT = 8000, 5173
WEB = f"http://127.0.0.1:{WEB_PORT}"
NPX = shutil.which("npx") or "npx"
SHOP = "DEM001"
DB_NAME = "v4_local_demo"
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


def founder(http: httpx.Client, token: str, path: str, body: dict) -> dict:
    r = http.post(f"http://127.0.0.1:{API_PORT}/v1/internal/{path}", json=body, headers={"X-Maintenance-Token": token})
    r.raise_for_status()
    return r.json()


def check(http: httpx.Client, pdf: bytes) -> None:
    """One order through the website's own address: send, pay on the test page, see it paid, cancel, see the refund."""
    def ok(r):
        assert r.status_code < 400, f"{r.request.method} {r.request.url.path} answered {r.status_code}: {r.text[:200]}"
        return r

    shop = ok(http.get(f"{WEB}/v1/shops/{SHOP}")).json()
    assert shop["online_payments"] is True, shop
    order = ok(http.post(f"{WEB}/v1/shops/{SHOP}/orders")).json()
    oid, h = order["order_id"], {"X-Order-Secret": order["order_secret"]}
    doc = ok(http.post(f"{WEB}/v1/orders/{oid}/documents", headers=h,
                       json={"file_name": "demo.pdf", "byte_size": len(pdf), "content_type": "application/pdf"})).json()
    ok(http.put(doc["upload_url"], content=pdf, headers=doc["upload_headers"]))
    ok(http.post(f"{WEB}/v1/orders/{oid}/documents/{doc['document_id']}/finalize", headers=h))
    quote = ok(http.post(f"{WEB}/v1/orders/{oid}/quote", headers=h,
                         json={"items": [{"document_id": doc["document_id"], "options": {"copies": 1}}]})).json()
    sent = ok(http.post(f"{WEB}/v1/orders/{oid}/submit", headers=h, json={"quote_id": quote["quote_id"]})).json()
    assert (sent["payment_mode"], sent["payment_status"]) == ("finflow", "pending"), sent
    view = ok(http.get(f"{WEB}/v1/orders/{oid}", headers=h)).json()
    assert view["jobs"][0]["status"] == "awaiting_payment" and view["pay_by"], view
    print(f"  sent: Rs {sent['amount_paise'] / 100:.2f}, waiting for payment")

    pay = ok(http.post(f"{WEB}/v1/orders/{oid}/pay", headers=h)).json()
    again = ok(http.post(f"{WEB}/v1/orders/{oid}/pay", headers=h)).json()
    assert pay["checkout_url"] == again["checkout_url"], "pressing Pay twice must continue the same payment"
    page = ok(http.get(pay["checkout_url"]))
    assert "TEST PAYMENT" in page.text.upper(), "the test payment page must say what it is"
    back = http.post(pay["checkout_url"].rstrip("/") + "/pay")
    assert back.status_code == 303 and back.headers["location"] == f"{WEB}/o/{oid}?from=payment", (back.status_code, back.headers.get("location"))
    view = ok(http.get(f"{WEB}/v1/orders/{oid}", headers=h)).json()
    assert view["payment_status"] == "paid" and view["pay_by"] is None, view
    mode = "approved" if view["jobs"][0]["status"] == "approved" else "awaiting_approval"
    assert view["jobs"][0]["status"] == mode
    print(f"  paid on the test page; the file is now '{mode}'")

    ok(http.post(f"{WEB}/v1/orders/{oid}/cancel", headers=h))
    for _ in range(40):
        view = ok(http.get(f"{WEB}/v1/orders/{oid}", headers=h)).json()
        if view["refund_status"] == "refunded":
            break
        time.sleep(0.5)
    assert view["refund_status"] == "refunded" and view["refund_paise"] == sent["amount_paise"], view
    print(f"  cancelled before printing; Rs {view['refund_paise'] / 100:.2f} refunded")


def main() -> int:
    arg = sys.argv[1] if len(sys.argv) > 1 else "manual"
    if arg not in {"manual", "auto", "check"}:
        raise SystemExit(__doc__)
    for port in (API_PORT, WEB_PORT):
        s = socket.socket()
        if s.connect_ex(("127.0.0.1", port)) == 0:
            raise SystemExit(f"port {port} is already in use; stop whatever is using it first")
        s.close()
    drop_database(DB_NAME)
    url = build_database(DB_NAME)
    tmp = Path(tempfile.mkdtemp(prefix="ap_demo_"))
    token = secrets.token_hex(24)
    env = dict(os.environ, AUTOPRINT_V4_DATABASE_URL=url, AUTOPRINT_V4_STORAGE_BACKEND="local",
               AUTOPRINT_V4_LOCAL_STORAGE_DIR=str(tmp / "files"), AUTOPRINT_V4_SIGNING_KEY=secrets.token_hex(32),
               AUTOPRINT_V4_PUBLIC_BASE_URL=WEB, AUTOPRINT_V4_WEB_BASE_URL=WEB,      # everything through the website's address
               AUTOPRINT_V4_FINFLOW_BACKEND="fake", AUTOPRINT_V4_FINFLOW_ENVIRONMENT="sandbox",
               AUTOPRINT_V4_MAINTENANCE_TOKEN=token, AUTOPRINT_V4_ENVIRONMENT="development")
    procs = []
    try:
        procs.append(subprocess.Popen([PY, "-m", "uvicorn", "app.asgi:app", "--port", str(API_PORT), "--log-level", "warning"],
                                      cwd=ROOT / "apps" / "api", env=env))
        procs.append(subprocess.Popen([NPX, "vite", "--port", str(WEB_PORT), "--strictPort", "--host", "127.0.0.1"],
                                      cwd=ROOT / "apps" / "web", env=env, shell=os.name == "nt"))
        wait_port(API_PORT, "API"); wait_port(WEB_PORT, "website")
        with httpx.Client(timeout=30) as http:
            founder(http, token, "shop", {"code": SHOP, "name": "Demo Print Shop", "rules": RULES})
            founder(http, token, "shop-update", {"code": SHOP, "finflow_merchant_id": "m_demo", "online_payments": True,
                                                 "print_mode": "auto" if arg == "auto" else "manual"})
            key = founder(http, token, "shop-login", {"shop_code": SHOP, "label": "local-demo"})["key"]
            if arg == "check":
                print("Checking one order through the local website address:")
                check(http, pdfs.blank(3))
                print("PASS")
                return 0
        note = ROOT / "dist" / "LOCAL_DEMO.txt"
        note.parent.mkdir(exist_ok=True)
        note.write_text(f"Local demo only. This link stops working when the demo is stopped.\n{WEB}/shop#key={key}\n", encoding="utf-8")
        print(json.dumps({
            "customer_page": f"{WEB}/s/{SHOP}",
            "shopkeeper_dashboard_link_is_in": str(note),
            "print_mode": "auto" if arg == "auto" else "manual",
            "windows_app_test_copy": [
                '$env:AUTOPRINT_DATA_DIR = "F:\\ap-local-data"',
                f'$env:AUTOPRINT_API_URL  = "http://127.0.0.1:{API_PORT}"',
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


if __name__ == "__main__":
    sys.exit(main())
