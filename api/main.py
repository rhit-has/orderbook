"""Single-process, loopback-only dashboard. No external trading endpoints."""
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import market, research

DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"
app = FastAPI(
    title="Orderbook",
    version="1.1.0",
    description=(
        "Shared in-memory simulation. Market prices are integer US cents, sizes are whole shares "
        "and times are simulated Unix seconds. Research endpoints read portfolio values in dollars from CSV files. "
        "No trading account is connected."
    ),
    lifespan=market.lifespan,
)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])


@app.middleware("http")
async def same_origin(request: Request, call_next):
    # Local CLI clients typically send no Origin. Prevent an unrelated page from
    # writing to the shared simulator through the user's browser.
    origin = request.headers.get("origin")
    if origin and request.method not in {"GET", "HEAD", "OPTIONS"}:
        try:
            parsed = urlsplit(origin)
            allowed = parsed.scheme == request.url.scheme and parsed.netloc == request.headers["host"]
        except ValueError:
            allowed = False
        if not allowed:
            return JSONResponse({"detail": "Use the dashboard's own origin."}, status_code=403)
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response


class Health(BaseModel):
    version: str
    engine: Literal["online", "offline"]
    mode: Literal["simulation"]
    running: bool


@app.get("/api/health", tags=["Service"], response_model=Health)
def health(request: Request):
    """Check the C++ worker independently of the saved research reports."""
    engine = request.app.state.market
    return {"version": app.version, "engine": "online" if engine.available else "offline",
            "mode": "simulation", "running": engine.running}


app.include_router(market.router, prefix="/api")
app.include_router(research.router, prefix="/api", tags=["Research"])


@app.get("/", include_in_schema=False)
def dashboard():
    index = DIST / "index.html"
    if not index.is_file():
        return JSONResponse({"detail": "Run python run.py dashboard to build the UI.", "docs": "/docs"},
                            status_code=503)
    return FileResponse(index, headers={"Cache-Control": "no-cache"})


if (DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")
