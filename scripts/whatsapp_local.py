"""WhatsApp prototype on THIS PC: a local AutoPrint with a scratch database, reachable by Meta through a free
Cloudflare quick tunnel. Nothing here touches the live site, the live database or live storage.

What it does:
  1. builds a scratch database (local PostgreSQL on port 55432) with every migration;
  2. starts the API on http://127.0.0.1:8787 with local file storage and the WhatsApp settings from .env;
  3. creates test shop TST001 ("AutoPrint Test Shop", B&W and colour prices) and AutoPrint's routed WhatsApp
     channel for your test number's Phone number ID;
  4. starts `cloudflared tunnel --url http://127.0.0.1:8787` and prints the callback URL for Meta;
  5. prints each new job as it is confirmed (no shop app is connected to this local server).
Ctrl+C stops everything and drops the scratch database.

Needs, in the git-ignored .env (values never printed):
  AUTOPRINT_V4_WHATSAPP_APP_SECRET, AUTOPRINT_V4_WHATSAPP_ACCESS_TOKEN, AUTOPRINT_V4_WHATSAPP_VERIFY_TOKEN,
  AUTOPRINT_V4_WHATSAPP_NUMBER (test number, digits with country code),
  AUTOPRINT_V4_WHATSAPP_PHONE_NUMBER_ID (Meta's Phone number ID of the test number; used only by this script).
And cloudflared: `winget install --id Cloudflare.cloudflared`.
Usage:  apps\\api\\.venv\\Scripts\\python.exe scripts\\whatsapp_local.py
"""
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
from dbtools import build_database, drop_database  # noqa: E402

PORT = int(os.environ.get("AP_WA_PORT", "8787"))   # another port for a second copy
BASE = f"http://127.0.0.1:{PORT}"
SHOP = "TST001"
RULES = {"bw": {"simplex": [{"from_sides": 1, "to_sides": None, "paise_per_side": 200}],
                "duplex": [{"from_sides": 1, "to_sides": None, "paise_per_side": 150}]},
         "color": {"simplex": [{"from_sides": 1, "to_sides": None, "paise_per_side": 1000}],
                   "duplex": [{"from_sides": 1, "to_sides": None, "paise_per_side": 800}]}}
NEEDED = ["AUTOPRINT_V4_WHATSAPP_APP_SECRET", "AUTOPRINT_V4_WHATSAPP_ACCESS_TOKEN", "AUTOPRINT_V4_WHATSAPP_VERIFY_TOKEN",
          "AUTOPRINT_V4_WHATSAPP_NUMBER", "AUTOPRINT_V4_WHATSAPP_PHONE_NUMBER_ID"]


def dotenv() -> dict:
    out = {}
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"')
    return out


def find_cloudflared() -> str:
    found = shutil.which("cloudflared")
    for p in (found, r"C:\Program Files (x86)\cloudflared\cloudflared.exe", r"C:\Program Files\cloudflared\cloudflared.exe"):
        if p and Path(p).exists():
            return p
    raise SystemExit("cloudflared is not installed. Run:  winget install --id Cloudflare.cloudflared  then open a new terminal.")


def wait_ready() -> None:
    end = time.time() + 60
    while time.time() < end:
        try:
            if httpx.get(BASE + "/health/ready", timeout=2).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise SystemExit("the local API did not start")


REDACT = [(re.compile(r"https?://\S+"), "<url>"), (re.compile(r"\b[A-Za-z0-9_\-]{24,}\b"), "<redacted>")]


def safe(line: str) -> str:
    """Never show a URL (signed media links, the tunnel's own address in errors) or anything token-shaped."""
    for rx, rep in REDACT:
        line = rx.sub(rep, line)
    return line


TUNNEL_SHOW = re.compile(r" (ERR|WRN) |Registered tunnel connection|Unregistered|[Cc]onnection (terminated|lost)|"
                         r"failed|Retrying|[Ss]erve tunnel error|edge")
TUNNEL_UP = re.compile(r"Registered tunnel connection")
TUNNEL_DOWN = re.compile(r"Unregistered tunnel connection|[Cc]onnection terminated|Lost connection|[Ss]erve tunnel error")


def start_tunnel(exe: str) -> tuple[subprocess.Popen, str]:
    # http2: some mobile networks block QUIC (UDP). IPv4 edge: some networks give IPv6 names but no IPv6 route.
    proc = subprocess.Popen([exe, "tunnel", "--no-autoupdate", "--protocol", "http2", "--edge-ip-version", "4", "--url", BASE],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    found: list[str] = []
    proc.log = []                                                 # last lines, shown if the tunnel stops
    proc.connections = 0                                          # registered edge connections (cloudflared's own count)

    def read():
        for line in proc.stdout:                                  # keep draining, or cloudflared blocks
            line = line.rstrip()
            proc.log = (proc.log + [safe(line)])[-12:]
            m = re.search(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com", line)   # not the API address in error lines
            if m and not found:
                found.append(m.group(0))
            if TUNNEL_UP.search(line):
                proc.connections += 1
            elif TUNNEL_DOWN.search(line):
                proc.connections = max(0, proc.connections - 1)
            if TUNNEL_SHOW.search(line) and "Thank you for trying" not in line:
                print("  [tunnel] " + safe(line[line.find(" ") + 1:] if line[:4].isdigit() else line), flush=True)
    threading.Thread(target=read, daemon=True).start()
    end = time.time() + 60
    while not found and time.time() < end:
        if proc.poll() is not None:
            raise SystemExit("cloudflared stopped before giving an address")
        time.sleep(0.3)
    if not found:
        raise SystemExit("cloudflared gave no address within 60 s")
    return proc, found[0]


def doh_ipv4(host: str) -> str | None:
    """Look the name up with DNS over HTTPS (port 443), as browsers do: some networks' own DNS cannot see new
    trycloudflare names and block outside DNS servers, so a plain lookup from this PC fails though Meta's works."""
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


def tunnel_health(public: str) -> str:
    """'ok', 'dns' (the name cannot be looked up at all), or a short reason. 530 is Cloudflare error 1033.
    Asks /health/ready through the public tunnel address, as Meta would reach it."""
    url = public + "/health/ready"
    try:
        r = httpx.get(url, timeout=10)
        code = r.status_code
    except httpx.ConnectError as exc:
        if not ("getaddrinfo" in str(exc) or "resolve" in str(exc).lower()):
            return "cannot connect"
        host = re.match(r"https://([^/]+)", public).group(1)
        ip = doh_ipv4(host)
        if not ip:
            return "dns"
        curl = shutil.which("curl") or r"C:\Windows\System32\curl.exe"   # --resolve keeps the real name for TLS
        res = subprocess.run([curl, "-s", "-o", os.devnull, "-w", "%{http_code}", "-m", "10", "--resolve", f"{host}:443:{ip}", url],
                             capture_output=True, text=True)
        code = int(res.stdout) if res.stdout.strip().isdigit() else 0
        if code == 0:
            return "cannot connect"
    except httpx.HTTPError as exc:
        return type(exc).__name__
    if code == 200:
        return "ok"
    return "HTTP 530 (Cloudflare 1033: tunnel not connected)" if code == 530 else f"HTTP {code}"


ALTERNATIVE = """
The tunnel could not hold a connection on this network. Best alternative: ngrok with a free static domain
(one fixed address, so Meta is set up once):
  1. Make a free account at https://dashboard.ngrok.com and copy your authtoken.
  2. winget install ngrok.ngrok   then   ngrok config add-authtoken <your authtoken>
  3. In the ngrok dashboard > Domains, claim your free static domain (like name-word.ngrok-free.app).
  4. Tell Claude the domain (it is not secret) and it will add ngrok to this script.
A temporary Vercel preview deploy is NOT recommended: preview deployments would need their own database and storage
settings, or they would point at the live database.
"""


def watch_api(proc: subprocess.Popen) -> None:
    """Uvicorn's output, made safe: a line per WhatsApp webhook (method, path, status; never the query, which holds
    the verify token on Meta's check), and the app's own log lines (reason codes only by design), redacted anyway."""
    access = re.compile(r'"(GET|POST|PUT|DELETE|HEAD) ([^ ?"]+)(?:\?[^ "]*)? HTTP/[0-9.]+" (\d{3})')
    noise = ("Started server process", "Waiting for application", "Application startup", "Uvicorn running",
             "Shutting down", "Finished server process", "Application shutdown")
    for line in proc.stdout:
        line = line.rstrip()
        m = access.search(line)
        if m:
            method, path, status = m.groups()
            if path.startswith("/v1/intake/whatsapp"):
                what = "Meta's verify check" if method == "GET" else "webhook from Meta"
                print(f"  [{time.strftime('%H:%M:%S')}] {what}: {method} -> {status}", flush=True)
            continue
        if line and not any(n in line for n in noise):
            print("  [api] " + safe(line), flush=True)


def watch_jobs(db_url: str, stop: threading.Event) -> None:
    import psycopg2
    seen: set = set()
    seen_msgs: set = set()
    while not stop.wait(2):
        try:
            with psycopg2.connect(db_url) as conn, conn.cursor() as cur:
                cur.execute("SELECT message_id, result, coalesce(reason, '') FROM ap.intake_messages "
                            "WHERE result <> 'processing' ORDER BY received_at")
                for mid, result, reason in cur.fetchall():
                    if (mid, result, reason) in seen_msgs:
                        continue
                    seen_msgs.add((mid, result, reason))
                    print(f"  [message] {result}{(' / ' + reason) if reason else ''}", flush=True)
                cur.execute("SELECT o.id, o.short_code, o.sender_label, qi.copies, qi.color, qi.duplex, qi.page_range, "
                            "qi.amount_paise FROM ap.orders o JOIN ap.quotes q ON q.order_id = o.id "
                            "JOIN ap.quote_items qi ON qi.quote_id = q.id JOIN ap.jobs j ON j.order_id = o.id "
                            "WHERE o.source = 'whatsapp' ORDER BY o.created_at")
                for oid, code, who, copies, color, duplex, pages, paise in cur.fetchall():
                    if oid in seen:
                        continue
                    seen.add(oid)
                    print(f"  NEW JOB for {SHOP}: code {code}, {who or '-'}, {copies} cop{'y' if copies == 1 else 'ies'}, "
                          f"{'colour' if color else 'B&W'}, {'both sides' if duplex else 'one side'}, "
                          f"pages {pages or 'all'}, Rs {paise / 100:.2f}", flush=True)
        except Exception as exc:                                  # the database is dropped at the end; keep quiet
            if not stop.is_set():
                print(f"  (job watch: {type(exc).__name__})", flush=True)


def main() -> int:
    env_file = dotenv()
    missing = [k for k in NEEDED if not env_file.get(k)]
    if missing:
        print("Fill these in F:\\Projects\\AutoPrint-V4\\.env first:\n  " + "\n  ".join(missing))
        return 2
    exe = find_cloudflared()
    # The temporary test token lasts about a day; an expired one makes every reply fail with code 190.
    try:
        r = httpx.get(f"https://graph.facebook.com/v25.0/{env_file['AUTOPRINT_V4_WHATSAPP_PHONE_NUMBER_ID']}",
                      params={"fields": "id"}, headers={"Authorization": "Bearer " + env_file["AUTOPRINT_V4_WHATSAPP_ACCESS_TOKEN"]},
                      timeout=15)
        if r.status_code != 200:
            err = (r.json() or {}).get("error") or {}
            print(f"META REFUSES THE ACCESS TOKEN: code {err.get('code')}/{err.get('error_subcode', '-')}: "
                  f"{re.sub(r'[0-9]{6,}', '<n>', str(err.get('message', '')))[:160]}")
            print("Make a new token in Meta (WhatsApp > API Setup > Generate token, or a permanent system user token), then run:")
            print(r"  powershell -ExecutionPolicy Bypass -File scripts\setup_whatsapp_env.ps1 -TokenOnly")
            return 5
        print("Access token OK (Meta accepted it).", flush=True)
    except (httpx.HTTPError, ValueError) as exc:
        print(f"Could not check the access token ({type(exc).__name__}); continuing.", flush=True)
    s = socket.socket()
    if s.connect_ex(("127.0.0.1", PORT)) == 0:
        raise SystemExit(f"port {PORT} is already in use")
    s.close()

    name = "v4_wa_" + uuid.uuid4().hex[:8]
    db_url = build_database(name)
    tmp = Path(tempfile.mkdtemp(prefix="ap_wa_"))
    token = secrets.token_hex(24)                                 # throwaway maintenance token for this run
    # Start from an environment with no AutoPrint setting at all, so nothing live (database URL, storage key) can leak in.
    base_env = {k: v for k, v in os.environ.items() if not k.startswith("AUTOPRINT_V4_")}
    env = dict(base_env, AUTOPRINT_V4_DATABASE_URL=db_url, AUTOPRINT_V4_STORAGE_BACKEND="local",
               AUTOPRINT_V4_LOCAL_STORAGE_DIR=str(tmp / "files"), AUTOPRINT_V4_MAINTENANCE_TOKEN=token,
               AUTOPRINT_V4_SIGNING_KEY=secrets.token_hex(24), AUTOPRINT_V4_PUBLIC_BASE_URL=BASE,
               AUTOPRINT_V4_BACKGROUND_MAINTENANCE="true",
               **{k: env_file[k] for k in NEEDED if k != "AUTOPRINT_V4_WHATSAPP_PHONE_NUMBER_ID"})
    # The app's own loggers (autoprint.*) have no handler under plain uvicorn, so their INFO lines (webhook summary,
    # reply results) would be lost: configure the root logger first, then run uvicorn.
    boot = ("import logging, uvicorn; logging.basicConfig(level=logging.INFO, format='%(levelname)s %(name)s: %(message)s'); "
            f"uvicorn.run('app.asgi:app', host='127.0.0.1', port={PORT}, log_level='info')")
    api = subprocess.Popen([sys.executable, "-c", boot],
                           cwd=ROOT / "apps" / "api", env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, encoding="utf-8", errors="replace")
    threading.Thread(target=watch_api, args=(api,), daemon=True).start()
    tunnel = None
    stop = threading.Event()
    try:
        wait_ready()
        h = {"X-Maintenance-Token": token}
        r = httpx.post(BASE + "/v1/internal/shop", headers=h, json={"code": SHOP, "name": "AutoPrint Test Shop", "rules": RULES}, timeout=30)
        if r.status_code != 200:
            raise SystemExit(f"could not create the test shop (HTTP {r.status_code})")
        r = httpx.post(BASE + "/v1/internal/intake-channel", headers=h, timeout=30,
                       json={"kind": "whatsapp_cloud", "phone_number_id": env_file["AUTOPRINT_V4_WHATSAPP_PHONE_NUMBER_ID"],
                             "label": "AutoPrint test number (local)"})
        if r.status_code not in (200, 201):
            raise SystemExit(f"could not connect the test number (HTTP {r.status_code}): {r.json().get('error', {}).get('code')}")
        tunnel = public = None
        for attempt in range(3):                                  # some networks fail the lookup now and then
            try:
                tunnel, public = start_tunnel(exe)
                break
            except SystemExit as exc:
                print(f"tunnel attempt {attempt + 1} failed: {exc}", flush=True)
                time.sleep(3)
        if not public:
            print("This network blocks Cloudflare's quick tunnel (the name api.trycloudflare.com does not resolve).")
            print("Connect this PC to your phone's mobile hotspot and run the script again.")
            return 3
        print("Checking the tunnel from the internet side (up to 60 s)...", flush=True)
        state, end = "", time.time() + 60
        while time.time() < end:
            state = tunnel_health(public)
            if state == "ok":
                break
            time.sleep(3)
        if state == "dns" and tunnel.connections > 0:
            print("  This PC cannot look up the tunnel's own name, but cloudflared reports it is connected.\n"
                  "  Meta can most likely reach it; watch for 'Meta's verify check' lines below.", flush=True)
        elif state != "ok":
            print("\n" + "!" * 72)
            print(f"  THE TUNNEL DOES NOT WORK: {state}. Do not paste this address into Meta.")
            print("  cloudflared said (last lines):")
            for line in tunnel.log[-8:]:
                print("    " + line)
            print("!" * 72)
            print(ALTERNATIVE)
            return 4
        else:
            print("  Tunnel OK: /health/ready answered 200 through the tunnel.", flush=True)
        print("\n" + "=" * 72)
        print(f"Callback URL:        {public}/v1/intake/whatsapp")
        print("Verify token:        the value of AUTOPRINT_V4_WHATSAPP_VERIFY_TOKEN in .env")
        print(f"Test shop code:      {SHOP}  (send it to the test number first, then a PDF)")
        print("This address changes every time this script starts: paste it into Meta again each run.")
        print("Every webhook from Meta prints a line below. Ctrl+C to stop.")
        print("=" * 72 + "\n", flush=True)
        threading.Thread(target=watch_jobs, args=(db_url, stop), daemon=True).start()
        down = False
        next_check = time.time() + 30
        while api.poll() is None and tunnel.poll() is None:
            time.sleep(1)
            if time.time() < next_check:
                continue
            next_check = time.time() + 30
            st = tunnel_health(public)
            bad = st not in ("ok", "dns") or (st == "dns" and tunnel.connections == 0)
            if bad and not down:
                print("\n" + "!" * 72)
                print(f"  TUNNEL DOWN ({st}). Meta cannot reach this PC now.")
                print("  Press Ctrl+C, start this script again, and paste the NEW Callback URL into Meta.")
                print("!" * 72 + "\n", flush=True)
                down = True
            elif not bad and down:
                print("  Tunnel is back up (same address).", flush=True)
                down = False
        print(f"stopped: API exit {api.poll()}, tunnel exit {tunnel.poll()}")
        if tunnel.poll() is not None:
            print("cloudflared said:")
            for line in getattr(tunnel, "log", []):
                print("  " + line)
            print(ALTERNATIVE)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        stop.set()
        for p in (tunnel, api):
            if p and p.poll() is None:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
                else:
                    p.terminate()
        time.sleep(1)
        drop_database(name)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
