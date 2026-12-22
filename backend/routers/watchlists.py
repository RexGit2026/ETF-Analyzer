from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from backend.services.watchlist_service import load_watchlists, reset_watchlists, save_watchlists

router = APIRouter(prefix="/api/watchlists", tags=["watchlists"])


class WatchlistItemModel(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=24)
    market: str = "TW"
    name: str = ""
    category: str = ""
    note: str = ""


class WatchlistGroupModel(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=120)
    market: str = "MIX"
    description: str = ""
    is_preset: bool = False
    items: list[WatchlistItemModel] = Field(default_factory=list)


class WatchlistsSaveRequest(BaseModel):
    groups: list[WatchlistGroupModel]


@router.get("")
def get_watchlists() -> dict[str, Any]:
    return load_watchlists()


@router.put("")
def put_watchlists(body: WatchlistsSaveRequest) -> dict[str, Any]:
    return save_watchlists([g.model_dump() for g in body.groups])


@router.post("/reset")
def post_reset_watchlists() -> dict[str, Any]:
    return reset_watchlists()
