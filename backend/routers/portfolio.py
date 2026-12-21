from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from backend.database import db_session
from backend.models import PortfolioLookthroughRequest, PortfolioSaveRequest
from backend.services.analytics import compute_portfolio_lookthrough

router = APIRouter(prefix="/api/portfolio", tags=["portfolio"])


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
    with db_session() as conn:
        conn.execute("DELETE FROM portfolio_items WHERE portfolio_name = ?", (body.portfolio_name,))
        for item in body.items:
            conn.execute(
                """
                INSERT INTO portfolio_items (portfolio_name, etf_id, input_mode, weight_pct, amount_native, currency)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (body.portfolio_name, item.etf_id, item.input_mode, item.weight_pct, item.amount_native, item.currency.upper()),
            )
        return {"saved": True, "count": len(body.items)}


@router.post("/lookthrough")
def run_lookthrough(body: PortfolioLookthroughRequest) -> dict[str, Any]:
    with db_session() as conn:
        return compute_portfolio_lookthrough(
            conn,
            [i.model_dump() for i in body.items],
            display_currency=body.display_currency,
            exclude_cash=body.exclude_cash,
        )
