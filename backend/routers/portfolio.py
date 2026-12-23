from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from backend.database import db_session
from backend.models import PortfolioLookthroughRequest, PortfolioSaveRequest
from backend.services.analytics import compute_portfolio_lookthrough

router = APIRouter(prefix="/api/portfolio", tags=["portfolio"])


@router.get("/names")
def get_portfolio_names() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT portfolio_name, COUNT(*) AS item_count
            FROM portfolio_items
            GROUP BY portfolio_name
            ORDER BY portfolio_name ASC
            """
        ).fetchall()
        return [dict(r) for r in rows]


@router.get("")
def get_portfolio(portfolio_name: str = "default") -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT p.*, e.symbol, e.name, e.market, e.asset_class, e.currency AS etf_currency
            FROM portfolio_items p
            INNER JOIN etfs e ON p.etf_id = e.id
            WHERE p.portfolio_name = ?
            ORDER BY p.id ASC
            """,
            (portfolio_name,),
        ).fetchall()
        return [dict(r) for r in rows]


@router.put("")
def save_portfolio(body: PortfolioSaveRequest) -> dict[str, Any]:
    name = (body.portfolio_name or "default").strip() or "default"
    with db_session() as conn:
        conn.execute("DELETE FROM portfolio_items WHERE portfolio_name = ?", (name,))
        for item in body.items:
            conn.execute(
                """
                INSERT INTO portfolio_items (portfolio_name, etf_id, input_mode, weight_pct, amount_native, currency)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (name, item.etf_id, item.input_mode, item.weight_pct, item.amount_native, item.currency.upper()),
            )
        return {"saved": True, "portfolio_name": name, "count": len(body.items)}


@router.delete("")
def delete_portfolio(portfolio_name: str) -> dict[str, Any]:
    name = (portfolio_name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="portfolio_name is required")
    with db_session() as conn:
        conn.execute("DELETE FROM portfolio_items WHERE portfolio_name = ?", (name,))
        return {"deleted": True, "portfolio_name": name}


@router.post("/lookthrough")
def run_lookthrough(body: PortfolioLookthroughRequest) -> dict[str, Any]:
    with db_session() as conn:
        return compute_portfolio_lookthrough(
            conn,
            [i.model_dump() for i in body.items],
            display_currency=body.display_currency,
            exclude_cash=body.exclude_cash,
        )
