"""Founder tool: create several pilot shops on the live site in one go, each with its private shopkeeper link.
Goes through the deployed API like scripts/ap_remote.py (maintenance token from .env).

  PY scripts/make_pilot_shops.py                              PLT001 to PLT005, "Pilot Shop 1" to "Pilot Shop 5"
  PY scripts/make_pilot_shops.py --prefix UNI --count 3       UNI001 to UNI003
  PY scripts/make_pilot_shops.py --rates rates.json           with your own prices (same file as create-shop)

The private links are SECRETS: they are written to dist\\PILOT_SHOP_LINKS.txt (git-ignored) and never shown on
the screen. A code that already exists is left alone: no new prices, no new link (use `ap_remote.py shop-link CODE`).
So running this twice is safe. Each shopkeeper sets the shop's real name and prices on the dashboard.
"""
import argparse
import re
import sys

import ap_remote                    # same folder

LINKS_FILE = ap_remote.ROOT / "dist" / "PILOT_SHOP_LINKS.txt"
# Starting prices, the same as the test shop TST001: black and white Rs 2 a side (Rs 1.20 on both sides of the
# sheet), colour Rs 10 (Rs 8). The shopkeeper changes them on the dashboard.
STARTING_RULES = {
    "bw": {"simplex": [{"from_sides": 1, "to_sides": None, "paise_per_side": 200}],
           "duplex": [{"from_sides": 1, "to_sides": None, "paise_per_side": 120}]},
    "color": {"simplex": [{"from_sides": 1, "to_sides": None, "paise_per_side": 1000}],
              "duplex": [{"from_sides": 1, "to_sides": None, "paise_per_side": 800}]},
}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--prefix", default="PLT", help="the three letters of the shop codes")
    p.add_argument("--count", type=int, default=5)
    p.add_argument("--rates", help="a prices file; without it the starting prices of the test shop are used")
    args = p.parse_args(argv)
    prefix = args.prefix.strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", prefix) or not (1 <= args.count <= 20):
        raise SystemExit("--prefix is three letters and --count is 1 to 20. Nothing was changed.")
    rules = ap_remote.load_rates(args.rates) if args.rates else STARTING_RULES
    existing = {s["code"] for s in ap_remote.get("/v1/internal/shops")["shops"]}

    LINKS_FILE.parent.mkdir(exist_ok=True)
    made = 0
    for n in range(1, args.count + 1):
        code, name = f"{prefix}{n:03d}", f"Pilot Shop {n}"
        if code in existing:
            print(f"{code}  already exists: left alone, no new link")
            continue
        ap_remote.post("/v1/internal/shop", {"code": code, "name": name, "rules": rules})
        key = ap_remote.post("/v1/internal/shop-login", {"shop_code": code, "label": "owner"})["key"]
        with LINKS_FILE.open("a", encoding="utf-8") as f:          # written at once: a later failure loses nothing
            f.write(f"{code}  {name}\n  customer page: {ap_remote.BASE}/s/{code}\n"
                    f"  shopkeeper (PRIVATE): {ap_remote.BASE}/shop#key={key}\n\n")
        made += 1
        print(f"{code}  created: {name} | customer page: {ap_remote.BASE}/s/{code}")
    if made:
        print(f"\n{made} private shopkeeper links are in {LINKS_FILE}")
        print("Each one is shown nowhere else. Hand it over in person or in a private chat; never post it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
