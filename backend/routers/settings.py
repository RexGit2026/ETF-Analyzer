from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from backend.database import db_session, get_settings_map
from backend.models import SettingsUpdate
from backend.services.market_data import get_effective_fx_rate

router = APIRouter(prefix="/api", tags=["settings"])

MASKED_KEYS = {"fugle_api_key", "finmind_api_key", "fmp_api_key", "eodhd_api_key"}


@router.get("/settings")
def get_settings() -> dict[str, Any]:
    with db_session() as conn:
        raw = get_settings_map(conn)
        has_keys = {k: bool((raw.get(k) or "").strip()) for k in MASKED_KEYS}
        return {"settings": raw, "configured_keys": has_keys}


@router.put("/settings")
def update_settings(body: SettingsUpdate) -> dict[str, Any]:
    with db_session() as conn:
        for k, v in body.settings.items():
            conn.execute(
                "INSERT INTO app_settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (k, str(v)),
            )
        return {"saved": True, "settings": get_settings_map(conn)}


@router.get("/market/fx")
def get_fx() -> dict[str, Any]:
    with db_session() as conn:
        rate, dt, src = get_effective_fx_rate(conn)
        return {"pair": "USD/TWD", "rate": rate, "rate_date": dt, "source": src}
