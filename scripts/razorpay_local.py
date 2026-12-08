"""Razorpay prepaid orders, TEST MODE, on THIS PC: a local AutoPrint with a throwaway database and local file storage,
reachable by Razorpay's webhooks through a free Cloudflare quick tunnel. Never the live database, storage or site.

  PY scripts\\razorpay_local.py            (serve) build the throwaway database, start the API and the tunnel, check the
                                          tunnel, print the webhook URL and events, then keep watching. Ctrl+C stops
                                          everything and drops the database.
  The customer side is the local website, started too: http://127.0.0.1:5173/s/TST001 -> send a PDF -> Pay. After
  paying, Razorpay sends the browser back to that order's page on the local website.
  PY scripts\\razorpay_local.py status     the newest order: what the database and the shop's computer see
  PY scripts\\razorpay_local.py reject     the shop rejects the newest order's job (as the shop app would); refund sent
  PY scripts\\razorpay_local.py order      (no website) a 1-page order made here; the website cannot show it after
                                          paying, because only the browser that made an order holds its secret

(PY = apps\\api\\.venv\\Scripts\\python.exe)

Needs in the git-ignored .env (values are never printed): RAZORPAY_KEY_ID (rzp_test_... only), RAZORPAY_KEY_SECRET.
RAZORPAY_WEBHOOK_SECRET: added by the founder after creating the webhook; `serve` notices it in .env and restarts the
API with it (same address, same database). This script never creates a webhook and never uses an OTP.
"""
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "supabase" / "tests"))
sys.path.insert(0, str(ROOT / "apps" / "api" / "tests"))
sys.path.insert(0, str(ROOT / "apps" / "api"))

PORT = int(os.environ.get("AP_RZP_PORT", "8788"))
BASE = f"http://127.0.0.1:{PORT}"
WEB_PORT = int(os.environ.get("AP_RZP_WEB_PORT", "5173"))
WEB = f"http://127.0.0.1:{WEB_PORT}"        # the local website; Razorpay sends the customer back to its order page
NPX = shutil.which("npx") or "npx"
SHOP = "TST001"
RULES = {"bw": {"simplex": [{"from_sides": 1, "to_sides": None, "paise_per_side": 200}],
                "duplex": [{"from_sides": 1, "to_sides": None, "paise_per_side": 150}]},
         "color": {"simplex": [{"from_sides": 1, "to_sides": None, "paise_per_side": 1000}],
                   "duplex": [{"from_sides": 1, "to_sides": None, "paise_per_side": 800}]}}
EVENTS = ["payment_link.paid", "payment_link.expired", "payment_link.cancelled", "refund.processed", "refund.failed"]
STATE = Path(tempfile.gettempdir()) / "ap_razorpay_local" / "state.json"     # throwaway values of this run only
NO_TUNNEL = "Tunnel doesn't work on this network. Switch to your phone's hotspot and run it again."


def dotenv() -> dict:
    out = {}
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line and not line.lstrip().startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def say(text: str = "") -> None:
    print(text, flush=True)


REDACT = [(re.compile(r"https?://\S+"), "<url>"), (re.compile(r"\b[A-Za-z0-9_\-]{24,}\b"), "<redacted>")]


def safe(line: str) -> str:
    for rx, rep in REDACT:
        line = rx.sub(rep, line)
    return line


# ---------------------------------------------------------------- the API
def start_api(env: dict) -> subprocess.Popen:
    boot = ("import logging, uvicorn; logging.basicConfig(level=logging.INFO, format='%(levelname)s %(name)s: %(message)s'); "
            f"uvicorn.run('app.asgi:app', host='127.0.0.1', port={PORT}, log_level='info')")
    proc = subprocess.Popen([sys.executable, "-c", boot], cwd=ROOT / "apps" / "api", env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    threading.Thread(target=watch_api, args=(proc,), daemon=True).start()
    return proc


def wait_ready(proc: subprocess.Popen) -> None:
    end = time.time() + 60
    while time.time() < end:
        if proc.poll() is not None:
            raise SystemExit("the local API stopped while starting (see the [api] lines above)")
        try:
            if httpx.get(BASE + "/health/ready", timeout=2).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise SystemExit("the local API did not start")


def watch_api(proc: subprocess.Popen) -> None:
    """One line per Razorpay webhook (status only) and the app's own log lines, redacted."""
    access = re.compile(r'"(GET|POST|PUT|DELETE|HEAD) ([^ ?"]+)(?:\?[^ "]*)? HTTP/[0-9.]+" (\d{3})')
    noise = ("Started server process", "Waiting for application", "Application startup", "Uvicorn running",
             "Shutting down", "Finished server process", "Application shutdown", "autoprint.api: ")
    for line in proc.stdout:
        line = line.rstrip()
        m = access.search(line)
        if m:
            method, path, status = m.groups()
            if path == "/v1/webhooks/razorpay":
                meaning = {"200": "accepted", "401": "REFUSED: signature does not match RAZORPAY_WEBHOOK_SECRET",
                           "503": "not ready, Razorpay will retry"}.get(status, "")
                # any caller of the webhook address (Razorpay, or a check of ours); the payment event line says what it was
                say(f"  [{time.strftime('%H:%M:%S')}] call to the webhook address -> {status} {meaning}")
            continue
        if line and not any(n in line for n in noise):
            say("  [api] " + safe(line))


# ---------------------------------------------------------------- the tunnel
def find_cloudflared() -> str:
    found = shutil.which("cloudflared")
    for p in (found, r"C:\Program Files (x86)\cloudflared\cloudflared.exe", r"C:\Program Files\cloudflared\cloudflared.exe"):
        if p and Path(p).exists():
            return p
    raise SystemExit("cloudflared is not installed. Run:  winget install --id Cloudflare.cloudflared  then open a new terminal.")


def start_tunnel(exe: str) -> tuple[subprocess.Popen, str | None]:
    """IPv4 edge and http2, as the founder asked. Returns (process, public address or None within 60 s)."""
    proc = subprocess.Popen([exe, "tunnel", "--no-autoupdate", "--protocol", "http2", "--edge-ip-version", "4", "--url", BASE],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    found: list[str] = []
    proc.log = []

    def read():
        for line in proc.stdout:
            line = line.rstrip()
            proc.log = (proc.log + [safe(line)])[-10:]
            m = re.search(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com", line)
            if m and not found:
                found.append(m.group(0))
    threading.Thread(target=read, daemon=True).start()
    end = time.time() + 60
    while not found and time.time() < end and proc.poll() is None:
        time.sleep(0.3)
    return proc, (found[0] if found else None)


def doh_ipv4(host: str) -> str | None:
    """The tunnel name looked up with DNS over HTTPS (Cloudflare, then Google), the same method as
    scripts/whatsapp_local.py: some networks' own DNS cannot see new trycloudflare names although the internet can.
    Founder's OK, 8 Dec 2026: used ONLY for this PC's health check, never for anything else."""
    for url, headers in (("https://cloudflare-dns.com/dns-query", {"accept": "application/dns-json"}),
                         ("https://dns.google/resolve", {})):
        try:
            data = httpx.get(url, params={"name": host, "type": "A"}, headers=headers, timeout=8).json()
            for a in data.get("Answer", []):
                if a.get("type") == 1:
                    return a["data"]
        except (httpx.HTTPError, ValueError):
            continue
    return None


def tunnel_state(public: str) -> str:
    """'ok' only when /health/ready really answers 200 through the public tunnel address; otherwise a short reason.
    When this PC cannot look the name up, the address is found by DNS over HTTPS and the same request is sent to it
    with curl --resolve (the real name kept for TLS): still a real 200 through the tunnel, or not ok."""
    url = public + "/health/ready"
    try:
        code = httpx.get(url, timeout=10).status_code
    except httpx.ConnectError as exc:
        if not ("getaddrinfo" in str(exc) or "resolve" in str(exc).lower()):
            return "cannot connect"
        host = re.match(r"https://([^/]+)", public).group(1)
        ip = doh_ipv4(host)
        if not ip:
            return "DNS failure (also through Cloudflare's lookup)"
        curl = shutil.which("curl") or r"C:\Windows\System32\curl.exe"
        res = subprocess.run([curl, "-s", "-o", os.devnull, "-w", "%{http_code}", "-m", "10", "--resolve", f"{host}:443:{ip}", url],
                             capture_output=True, text=True)
        code = int(res.stdout) if res.stdout.strip().isdigit() else 0
        if code == 0:
            return "cannot connect (name found through Cloudflare's lookup)"
    except httpx.HTTPError as exc:
        return type(exc).__name__
    if code == 200:
        return "ok"
    return "HTTP 530 (Cloudflare error 1033)" if code == 530 else f"HTTP {code}"


# ---------------------------------------------------------------- watching the throwaway database
def watch_db(db_url: str, stop: threading.Event) -> None:
    import psycopg2
    seen_events: set = set()
    last: dict = {}
    while not stop.wait(2):
        try:
            with psycopg2.connect(db_url) as conn, conn.cursor() as cur:
                cur.execute("SELECT event_id, type, outcome FROM ap.payment_events ORDER BY received_at")
                for eid, typ, outcome in cur.fetchall():
                    if eid in seen_events:
                        continue
                    seen_events.add(eid)
                    source = ("Razorpay webhook" if eid.startswith("rzp:") else
                              "Razorpay's answer to the refund request" if eid.startswith("sent:") else "API")
                    say(f"  [{time.strftime('%H:%M:%S')}] payment event: {typ} -> {outcome}   (from: {source})")
                cur.execute("SELECT o.short_code, p.status, string_agg(DISTINCT j.status::text, ','), "
                            "coalesce((SELECT string_agg(r.status, ',') FROM ap.refunds r WHERE r.order_id = o.id), '-') "
                            "FROM ap.orders o JOIN ap.payments p ON p.order_id = o.id JOIN ap.jobs j ON j.order_id = o.id "
                            "GROUP BY o.id, o.short_code, p.status")
                for code, pay, jobs, refunds in cur.fetchall():
                    now = (pay, jobs, refunds)
                    if last.get(code) != now:
                        last[code] = now
                        say(f"  [{time.strftime('%H:%M:%S')}] order {code}: payment {pay}, job {jobs}, refund {refunds}")
        except Exception as exc:
            if not stop.is_set():
                say(f"  (database watch: {type(exc).__name__})")


# ---------------------------------------------------------------- serve
def serve() -> int:
    from dbtools import build_database, drop_database
    env_file = dotenv()
    if not env_file.get("RAZORPAY_KEY_ID", "").startswith("rzp_test_"):
        say("RAZORPAY_KEY_ID in .env must be a TEST key (rzp_test_...). Nothing started.")
        return 2
    if not env_file.get("RAZORPAY_KEY_SECRET"):
        say("RAZORPAY_KEY_SECRET is missing in .env. Nothing started.")
        return 2
    exe = find_cloudflared()
    s = socket.socket()
    if s.connect_ex(("127.0.0.1", PORT)) == 0:
        raise SystemExit(f"port {PORT} is already in use (another copy running?)")
    s.close()

    name = "v4_rzp_" + uuid.uuid4().hex[:8]
    db_url = build_database(name)                              # local PostgreSQL (port 55432), every migration
    tmp = Path(tempfile.mkdtemp(prefix="ap_rzp_"))
    token = secrets.token_hex(24)
    # No AUTOPRINT_V4_* or RAZORPAY_* from this shell at all: nothing live can leak in.
    base_env = {k: v for k, v in os.environ.items() if not k.startswith(("AUTOPRINT_V4_", "RAZORPAY_"))}

    def api_env(public: str, webhook_secret: str) -> dict:
        env = dict(base_env, AUTOPRINT_V4_DATABASE_URL=db_url, AUTOPRINT_V4_STORAGE_BACKEND="local",
                   AUTOPRINT_V4_LOCAL_STORAGE_DIR=str(tmp / "files"), AUTOPRINT_V4_MAINTENANCE_TOKEN=token,
                   # uploads and the return page go through the local website, as on the real site
                   AUTOPRINT_V4_SIGNING_KEY=signing_key, AUTOPRINT_V4_PUBLIC_BASE_URL=WEB,
                   AUTOPRINT_V4_WEB_BASE_URL=WEB, AUTOPRINT_V4_BACKGROUND_MAINTENANCE="true",
                   AUTOPRINT_V4_FINFLOW_BACKEND="razorpay", RAZORPAY_KEY_ID=env_file["RAZORPAY_KEY_ID"],
                   RAZORPAY_KEY_SECRET=env_file["RAZORPAY_KEY_SECRET"])
        if webhook_secret:
            env["RAZORPAY_WEBHOOK_SECRET"] = webhook_secret
        return env

    signing_key = secrets.token_hex(24)
    secret_now = env_file.get("RAZORPAY_WEBHOOK_SECRET", "")
    api = start_api(api_env(BASE, secret_now))
    web = subprocess.Popen([NPX, "vite", "--port", str(WEB_PORT), "--strictPort", "--host", "127.0.0.1"], cwd=ROOT / "apps" / "web",
                           env=dict(base_env, AP_API_PROXY=BASE), shell=os.name == "nt",
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    tunnel = None
    stop = threading.Event()
    try:
        wait_ready(api)
        h = {"X-Maintenance-Token": token}
        r = httpx.post(BASE + "/v1/internal/shop", headers=h, json={"code": SHOP, "name": "AutoPrint Test Shop", "rules": RULES}, timeout=30)
        if r.status_code != 200:
            raise SystemExit(f"could not create the test shop (HTTP {r.status_code})")
        import psycopg2
        with psycopg2.connect(db_url) as conn, conn.cursor() as cur:   # "Customers pay online first" ON, paid into
            cur.execute("UPDATE ap.shops SET finflow_merchant_id = 'razorpay', payment_rail = 'verified', "   # AutoPrint's
                        "online_payments = true, print_mode = 'manual' WHERE code = %s", (SHOP,))            # test account
            code = uuid.uuid4().hex[:12].upper()                       # the shop's computer: one enrolled device
            cur.execute("SELECT ap.issue_enrollment_code(%s, %s, 30)", (SHOP, hashlib.sha256(code.encode()).hexdigest()))
        r = httpx.post(BASE + "/v1/agent/enroll", json={"enrollment_code": code, "display_name": "Test counter PC"}, timeout=30)
        if r.status_code != 201:
            raise SystemExit(f"could not enrol the test shop computer (HTTP {r.status_code})")
        device = r.json()
        shop_view = httpx.get(BASE + f"/v1/shops/{SHOP}", timeout=10).json()
        say(f"Test shop {SHOP} ready: customers pay online first = {shop_view.get('online_payments')}")

        say("Starting the Cloudflare tunnel (IPv4, http2) on this network...")
        tunnel, public = start_tunnel(exe)
        state = "no address from cloudflared within 60 s" if not public else ""
        if public:
            say("Checking /health/ready through the tunnel (up to 60 s)...")
            end = time.time() + 60
            while time.time() < end:
                state = tunnel_state(public)
                if state == "ok":
                    break
                time.sleep(3)
        if state != "ok":
            say("\n" + "!" * 72)
            say(f"  ({state})")
            say("  " + NO_TUNNEL)
            say("!" * 72)
            return 3
        say("  Tunnel OK: /health/ready answered 200 through the tunnel.")
        end = time.time() + 60
        while time.time() < end:
            try:
                if httpx.get(WEB + f"/v1/shops/{SHOP}", timeout=3).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(1)
        else:
            raise SystemExit(f"the local website did not start on {WEB}")

        def restart(webhook_secret: str) -> subprocess.Popen:
            nonlocal api
            stop_process(api)
            time.sleep(1)
            api = start_api(api_env(BASE, webhook_secret))
            wait_ready(api)
            return api
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps({"base": BASE, "token": token, "device_id": device["device_id"],
                                     "device_secret": device["device_secret"], "db": db_url}), encoding="utf-8")
        say("\n" + "=" * 72)
        say(f"Webhook URL:  {public}/v1/webhooks/razorpay")
        say("Events:       " + ", ".join(EVENTS))
        say("Create it in Razorpay (Test mode) > Settings > Webhooks yourself, then put its secret in .env as")
        say("RAZORPAY_WEBHOOK_SECRET. This script notices it and restarts the API (same address, same database).")
        say("The address changes every time this script starts.")
        say(f"Customer side (local website): {WEB}/s/{SHOP}  -> send a PDF -> Pay")
        say("Webhook secret in .env now: " + ("yes (in use)" if secret_now else "not yet"))
        say("=" * 72 + "\n")
        threading.Thread(target=watch_db, args=(db_url, stop), daemon=True).start()

        down, next_check, next_env = False, time.time() + 30, time.time() + 3
        while tunnel.poll() is None:
            time.sleep(1)
            if api.poll() is not None:
                say("THE LOCAL API STOPPED (see the [api] lines above). Ctrl+C and start again.")
                return 1
            if time.time() >= next_env:                              # the founder adds the secret to .env
                next_env = time.time() + 3
                fresh = dotenv().get("RAZORPAY_WEBHOOK_SECRET", "")
                if fresh != secret_now:
                    secret_now = fresh
                    restart(secret_now)
                    say(f"  [{time.strftime('%H:%M:%S')}] RAZORPAY_WEBHOOK_SECRET " + ("found in .env: the API now checks "
                        "webhooks with it." if secret_now else "removed from .env: every webhook will be refused."))
            if time.time() < next_check:
                continue
            next_check = time.time() + 30
            st = tunnel_state(public)
            if st != "ok" and not down:
                say("\n" + "!" * 72)
                say(f"  TUNNEL DOWN ({st}). Razorpay cannot reach this PC; its webhooks will be retried later.")
                say("  If it does not come back: Ctrl+C, run this script again, and change the webhook URL in Razorpay.")
                say("!" * 72 + "\n")
                down = True
            elif st == "ok" and down:
                say(f"  [{time.strftime('%H:%M:%S')}] Tunnel is back up (same address).")
                down = False
        say("\n" + "!" * 72)
        say("  THE TUNNEL STOPPED. cloudflared said (last lines):")
        for line in tunnel.log[-6:]:
            say("    " + line)
        say("!" * 72)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        stop.set()
        for p in (tunnel, web, api):
            stop_process(p)
        time.sleep(1)
        STATE.unlink(missing_ok=True)
        drop_database(name)
        shutil.rmtree(tmp, ignore_errors=True)
        say("Stopped; the throwaway database and files are gone.")


def stop_process(p) -> None:
    if p and p.poll() is None:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
        else:
            p.terminate()


# ---------------------------------------------------------------- the walkthrough commands
def state() -> dict:
    if not STATE.exists():
        raise SystemExit("serve is not running (start: scripts\\razorpay_local.py)")
    return json.loads(STATE.read_text(encoding="utf-8"))


def save(st: dict) -> None:
    STATE.write_text(json.dumps(st), encoding="utf-8")


def rupees(paise) -> str:
    return "-" if paise is None else f"Rs {paise / 100:.2f}"


def order() -> int:
    import pdfs
    st = state()
    c = httpx.Client(base_url=st["base"], timeout=30)
    r = c.post(f"/v1/shops/{SHOP}/orders")
    r.raise_for_status()
    oid, secret = r.json()["order_id"], r.json()["order_secret"]
    h = {"X-Order-Secret": secret}
    data = pdfs.blank(1)
    reg = c.post(f"/v1/orders/{oid}/documents", headers=h, json={"file_name": "razorpay-test.pdf", "byte_size": len(data),
                                                                  "content_type": "application/pdf"}).json()
    httpx.put(reg["upload_url"], content=data, headers=reg["upload_headers"], timeout=30).raise_for_status()
    c.post(f"/v1/orders/{oid}/documents/{reg['document_id']}/finalize", headers=h).raise_for_status()
    q = c.post(f"/v1/orders/{oid}/quote", headers=h, json={"items": [{"document_id": reg["document_id"], "options": {}}]})
    q.raise_for_status()
    sub = c.post(f"/v1/orders/{oid}/submit", headers=h, json={"quote_id": q.json()["quote_id"]})
    sub.raise_for_status()
    pay = c.post(f"/v1/orders/{oid}/pay", headers=h)
    if pay.status_code != 200:
        say(f"Pay refused: HTTP {pay.status_code} {pay.json().get('error', {}).get('code')}")
        return 1
    view = c.get(f"/v1/orders/{oid}", headers=h).json()
    st.update(order_id=oid, order_secret=secret)
    save(st)
    import psycopg2
    with psycopg2.connect(st["db"]) as conn, conn.cursor() as cur:
        cur.execute("SELECT o.short_code, p.amount_paise, p.status, o.expires_at FROM ap.orders o "
                    "JOIN ap.payments p ON p.order_id = o.id WHERE o.id = %s", (oid,))
        code, base, status, until = cur.fetchone()
    from app.razorpay import with_fee
    say(f"Order {code} sent to {SHOP}. Shop's price {rupees(base)}; to pay with the fee: {rupees(with_fee(base, 236))}.")
    say(f"Job status now: {', '.join(j['status'] for j in view['jobs'])}; payment: {status}; pay by {until:%H:%M:%S}.")
    say(f"Pay link (Razorpay test mode): {pay.json()['checkout_url']}")
    return 0


def newest(cur) -> tuple:
    cur.execute("SELECT id, short_code FROM ap.orders WHERE status <> 'draft' ORDER BY created_at DESC LIMIT 1")
    row = cur.fetchone()
    if row is None:
        raise SystemExit(f"no order yet: send a PDF at {WEB}/s/{SHOP} (or run  scripts\razorpay_local.py order)")
    return row


def status() -> int:
    import psycopg2
    st = state()
    with psycopg2.connect(st["db"]) as conn, conn.cursor() as cur:
        oid, code = newest(cur)
        cur.execute("SELECT id::text, status::text FROM ap.jobs WHERE order_id = %s ORDER BY created_at", (oid,))
        jobs = cur.fetchall()
        cur.execute("SELECT p.status, p.amount_paise, rp.amount_paise, rp.payment_id IS NOT NULL FROM ap.payments p "
                    "LEFT JOIN ap.razorpay_payments rp ON rp.link_id = p.external_ref WHERE p.order_id = %s", (oid,))
        pay, base, paid, have_pay = cur.fetchone()
        cur.execute("SELECT status, amount_paise, external_ref IS NOT NULL FROM ap.refunds WHERE order_id = %s", (oid,))
        refunds = cur.fetchall()
        cur.execute("SELECT type, outcome, left(event_id, 4) FROM ap.payment_events ORDER BY received_at")   # this run only
        events = cur.fetchall()
    dev = {"X-Device-Id": st["device_id"], "X-Device-Secret": st["device_secret"]}
    ids = {j[0] for j in jobs}
    at_shop = [j for j in httpx.get(st["base"] + "/v1/agent/jobs", headers=dev, timeout=30).json()["jobs"] if j["job_id"] in ids]
    say(f"Order {code}")
    say(f"Payment: {pay} (shop's price {rupees(base)}; Razorpay payment recorded: {'yes, ' + rupees(paid) if have_pay else 'no'})")
    say(f"Jobs: {', '.join(j[1] for j in jobs)}")
    say(f"Given to the shop's computer: {'YES, ' + ', '.join(j['status'] + ' / payment ' + str(j.get('payment_status')) for j in at_shop) if at_shop else 'no'}")
    say("Refunds: " + ("; ".join(f"{s} {rupees(a)} (Razorpay refund id {'yes' if ref else 'no'})" for s, a, ref in refunds) or "none"))
    for typ, outcome, pre in events:
        say(f"  event {typ} -> {outcome}  (from: {'Razorpay webhook' if pre == 'rzp:' else 'refund request answer' if pre == 'sent' else 'API'})")
    return 0


def reject() -> int:
    import psycopg2
    st = state()
    with psycopg2.connect(st["db"]) as conn, conn.cursor() as cur:
        oid, code = newest(cur)
        cur.execute("SELECT id::text FROM ap.jobs WHERE order_id = %s", (oid,))
        jobs = [r[0] for r in cur.fetchall()]
    dev = {"X-Device-Id": st["device_id"], "X-Device-Secret": st["device_secret"]}
    with httpx.Client(base_url=st["base"], timeout=30) as c:
        for job in jobs:
            r = c.post(f"/v1/agent/jobs/{job}/reject", headers=dev, json={})
            say(f"Shop rejects the job of order {code}: HTTP {r.status_code} {'' if r.status_code == 200 else r.json().get('error', {}).get('code')}")
        c.get("/v1/agent/jobs", headers=dev)                     # the shop's poll also sends due refunds
    time.sleep(2)
    return status()


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "serve"
    sys.exit({"serve": serve, "order": order, "status": status, "reject": reject}[cmd]())
