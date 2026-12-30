from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.config import FRONTEND_DIST_DIR
from backend.database import init_db
from backend.routers import alerts, analysis, chip, etfs, export, performance, portfolio, settings, sync, watchlists


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    init_db()
    yield


app = FastAPI(
    title="台美股 ETF 持股成分與規模拆解分析系統",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(etfs.router)
app.include_router(sync.router)
app.include_router(analysis.router)
app.include_router(portfolio.router)
app.include_router(alerts.router)
app.include_router(settings.router)
app.include_router(export.router)
app.include_router(watchlists.router)
app.include_router(chip.router)
app.include_router(performance.router)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


if (FRONTEND_DIST_DIR / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST_DIR / "assets")), name="assets")


@app.get("/{full_path:path}")
def serve_spa(full_path: str):
    if full_path.startswith("api/"):
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    candidate = FRONTEND_DIST_DIR / full_path
    if full_path and candidate.exists() and candidate.is_file():
        return FileResponse(str(candidate))
    index = FRONTEND_DIST_DIR / "index.html"
    if index.exists():
        return FileResponse(str(index))
    return JSONResponse(
        {"message": "ETF Analyzer API is running. Build frontend (cd frontend && npm run build) to view the dashboard UI."}
    )
