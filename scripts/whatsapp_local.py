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

PORT = 8787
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


def start_tunnel(exe: str) -> tuple[subprocess.Popen, str]:
    proc = subprocess.Popen([exe, "tunnel", "--no-autoupdate", "--protocol", "http2", "--url", BASE], stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    found: list[str] = []
    proc.log = []                                                 # last lines, shown if the tunnel stops

    def read():
        for line in proc.stdout:                                  # keep draining, or cloudflared blocks
            proc.log = (proc.log + [line.rstrip()])[-12:]
            m = re.search(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com", line)   # not the API address in error lines
            if m and not found:
                found.append(m.group(0))
    threading.Thread(target=read, daemon=True).start()
    end = time.time() + 60
    while not found and time.time() < end:
        if proc.poll() is not None:
            raise SystemExit("cloudflared stopped before giving an address")
        time.sleep(0.3)
    if not found:
        raise SystemExit("cloudflared gave no address within 60 s")
    return proc, found[0]


def watch_jobs(db_url: str, stop: threading.Event) -> None:
    import psycopg2
    seen: set = set()
    while not stop.wait(2):
        try:
            with psycopg2.connect(db_url) as conn, conn.cursor() as cur:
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
    api = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.asgi:app", "--port", str(PORT), "--log-level", "warning"],
                           cwd=ROOT / "apps" / "api", env=env)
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
        print("\n" + "=" * 72)
        print(f"Callback URL:        {public}/v1/intake/whatsapp")
        print("Verify token:        the value of AUTOPRINT_V4_WHATSAPP_VERIFY_TOKEN in .env")
        print(f"Test shop code:      {SHOP}  (send it to the test number first, then a PDF)")
        print("This address changes every time this script starts: paste it into Meta again each run.")
        print("Ctrl+C to stop.")
        print("=" * 72 + "\n", flush=True)
        threading.Thread(target=watch_jobs, args=(db_url, stop), daemon=True).start()
        while api.poll() is None and tunnel.poll() is None:
            time.sleep(1)
        print(f"stopped: API exit {api.poll()}, tunnel exit {tunnel.poll()}")
        if tunnel.poll() is not None:
            print("cloudflared said:")
            for line in getattr(tunnel, "log", []):
                print("  " + line)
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
