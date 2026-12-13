"""The founder's daily pilot numbers through the API (migration 0025, G-50)."""
import dataclasses

from fastapi.testclient import TestClient

from app.main import create_app

TOKEN = {"X-Maintenance-Token": "m" * 40}


def test_pilot_numbers_need_the_token_and_come_back_per_day_and_shop(settings, shop):
    with TestClient(create_app(dataclasses.replace(settings, maintenance_token="m" * 40))) as c:
        assert c.get("/v1/internal/pilot").status_code == 401
        r = c.get("/v1/internal/pilot?days=3&recompute=true", headers=TOKEN)
        assert r.status_code == 200, r.text
        days = r.json()["days"]
        assert {d["scope"] for d in days} >= {shop.code, "whatsapp"}
        mine = [d for d in days if d["scope"] == shop.code]
        assert mine and all("orders" in d["metrics"] for d in mine)


def test_maintenance_also_sums_the_pilot_days(settings, raw_db):
    raw_db.run("UPDATE ap.pilot_rollup_state SET last_day = NULL")
    with TestClient(create_app(dataclasses.replace(settings, maintenance_token="m" * 40))) as c:
        assert c.post("/v1/internal/maintenance", headers=TOKEN).status_code == 200
    assert raw_db.one("SELECT last_day FROM ap.pilot_rollup_state") is not None
