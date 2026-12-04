"""Push the V4 production settings to the V4 Vercel project, reading secrets from the git-ignored .env.

Prints variable NAMES only. Refuses to run unless .vercel/project.json is the V4 project, so it can never
write to V3. Usage: python scripts/set_vercel_env.py [--database-url URL]
"""
import argparse
import json
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
V4_PROJECT_ID = "prj_XTCCEAjd8cPiwuLoeRqSOqAJc2jh"
SITE = "https://autoprint-v4.vercel.app"


def dotenv() -> dict:
    out = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k] = v
    return out


def vercel(args: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    exe = shutil.which("vercel.cmd") or shutil.which("vercel")
    return subprocess.run([exe, *args], cwd=ROOT, input=stdin, capture_output=True, text=True, timeout=120)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--database-url", help="override the database URL (for example a pooler address)")
    ap.add_argument("--keep-maintenance-token", action="store_true")
    args = ap.parse_args()

    # `vercel link` writes .vercel/project.json; the newer repository link writes .vercel/repo.json. Either must name
    # the V4 project, so this script can never write to another project.
    ids = set()
    pj, rj = ROOT / ".vercel" / "project.json", ROOT / ".vercel" / "repo.json"
    if pj.exists():
        ids.add(json.loads(pj.read_text()).get("projectId"))
    if rj.exists():
        ids |= {p.get("id") for p in json.loads(rj.read_text()).get("projects", [])}
    if V4_PROJECT_ID not in ids:
        raise SystemExit("this folder is not linked to the V4 Vercel project; refusing to write environment variables")

    env = dotenv()

    # The founder puts the RAW database password in .env as AUTOPRINT_V4_DB_PASSWORD. This script builds the
    # connection URL itself, percent-encoding the password, so special characters such as @ cannot break it.
    password = env.get("AUTOPRINT_V4_DB_PASSWORD")
    if password and not args.database_url:
        from urllib.parse import quote, urlparse
        ref = urlparse(env["AUTOPRINT_V4_SUPABASE_URL"]).hostname.split(".")[0]
        args.database_url = f"postgresql://postgres.{ref}:{quote(password, safe='')}@aws-0-ap-south-1.pooler.supabase.com:6543/postgres"
        text = (ROOT / ".env").read_text(encoding="utf-8")
        lines = [l for l in text.splitlines() if not l.startswith("AUTOPRINT_V4_DATABASE_URL=")]
        lines.append(f"AUTOPRINT_V4_DATABASE_URL={args.database_url}")
        (ROOT / ".env").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        env = dotenv()

    # Refuse to push a key Supabase rejects (for example one that is still the old, rotated value).
    import httpx
    probe = httpx.get(env["AUTOPRINT_V4_SUPABASE_URL"] + "/storage/v1/bucket",
                      headers={"apikey": env["AUTOPRINT_V4_SUPABASE_SECRET_KEY"], "Authorization": "Bearer " + env["AUTOPRINT_V4_SUPABASE_SECRET_KEY"]}, timeout=20)
    if probe.status_code != 200:
        raise SystemExit(f"Supabase rejects the secret key in .env (HTTP {probe.status_code}); nothing was pushed to Vercel")

    values = {
        "AUTOPRINT_V4_DATABASE_URL": args.database_url or env["AUTOPRINT_V4_DATABASE_URL"],
        "AUTOPRINT_V4_SUPABASE_URL": env["AUTOPRINT_V4_SUPABASE_URL"],
        "AUTOPRINT_V4_SUPABASE_SECRET_KEY": env["AUTOPRINT_V4_SUPABASE_SECRET_KEY"],
        "AUTOPRINT_V4_STORAGE_BACKEND": "supabase",
        "AUTOPRINT_V4_STORAGE_BUCKET": "print-documents",
        "AUTOPRINT_V4_ENVIRONMENT": "production",
        "AUTOPRINT_V4_ALLOWED_ORIGINS": SITE,
        "AUTOPRINT_V4_BACKGROUND_MAINTENANCE": "false",
    }
    if env.get("AUTOPRINT_V4_SUPABASE_PUBLISHABLE_KEY"):   # public by design; email sign-in and the shop app's wake signals
        values["AUTOPRINT_V4_SUPABASE_PUBLISHABLE_KEY"] = env["AUTOPRINT_V4_SUPABASE_PUBLISHABLE_KEY"]
    # WhatsApp intake (docs/INTAKE_DESIGN.md): sent only when all three are in .env; without them the WhatsApp routes
    # answer 404. Removing them from .env does not remove them from Vercel (do that in the Vercel dashboard).
    whatsapp = ["AUTOPRINT_V4_WHATSAPP_APP_SECRET", "AUTOPRINT_V4_WHATSAPP_ACCESS_TOKEN", "AUTOPRINT_V4_WHATSAPP_VERIFY_TOKEN"]
    if all(env.get(n) for n in whatsapp):
        values.update({n: env[n] for n in whatsapp})
    elif any(env.get(n) for n in whatsapp):
        raise SystemExit("set all three AUTOPRINT_V4_WHATSAPP_* values in .env, or none; nothing was pushed to Vercel")
    # AutoPrint's one WhatsApp number (H-25): public, not sensitive (customers see it on the shop page). Digits with
    # country code, 8 to 15 of them; the API ignores any other value and only shows it when the three above are set.
    number = env.get("AUTOPRINT_V4_WHATSAPP_NUMBER", "").strip()
    if number:
        if not (number.isascii() and number.isdigit() and 8 <= len(number) <= 15):
            raise SystemExit("AUTOPRINT_V4_WHATSAPP_NUMBER must be digits only with the country code (e.g. 919876543210); "
                             "nothing was pushed to Vercel")
        values["AUTOPRINT_V4_WHATSAPP_NUMBER"] = number
    # The maintenance token must also exist locally (git-ignored .env) so scripts can call the protected
    # endpoints. Generate it once, save it, and reuse it unless a new one is requested.
    token = env.get("AUTOPRINT_V4_MAINTENANCE_TOKEN")
    if not token:
        token = secrets.token_hex(24)
        with (ROOT / ".env").open("a", encoding="utf-8", newline="\n") as f:
            f.write(f"AUTOPRINT_V4_MAINTENANCE_TOKEN={token}\n")
    values["AUTOPRINT_V4_MAINTENANCE_TOKEN"] = token
    sensitive = {"AUTOPRINT_V4_DATABASE_URL", "AUTOPRINT_V4_SUPABASE_SECRET_KEY", "AUTOPRINT_V4_MAINTENANCE_TOKEN", *whatsapp}

    for name, value in values.items():
        flags = ["--force", "--yes"] + (["--sensitive"] if name in sensitive else [])
        r = vercel(["env", "add", name, "production", *flags], stdin=value)
        print(f"{'ok  ' if r.returncode == 0 else 'FAIL'} {name}" + ("" if r.returncode == 0 else f"  ({(r.stderr or r.stdout).strip()[:120]})"))
        if r.returncode != 0:
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
