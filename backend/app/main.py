from __future__ import annotations

import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, text
from starlette.exceptions import HTTPException as StarletteHTTPException

from .api import agentic, auth_ref, claims, insights, workflow
from .config import get_settings
from .db import create_all, get_engine, session_factory
from .errors import DomainError, domain_error_handler
from .models import User


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(
            {"ts": self.formatTime(record), "level": record.levelname, "logger": record.name, "msg": record.getMessage(),
             **getattr(record, "ctx", {})}
        )


def configure_logging() -> None:
    h = logging.StreamHandler()
    h.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [h]
    root.setLevel(logging.INFO)


log = logging.getLogger("motorclaim")


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    s.assert_safe_for_production()
    configure_logging()
    create_all()
    if s.seed_demo_data:
        from .seed import seed_if_empty

        with session_factory()() as db:
            seeded = seed_if_empty(db)
            log.info("demo data seeded" if seeded else "demo data already present")
    yield


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(
        title=s.app_name,
        version="0.1.0",
        description="End-to-end agentic motor claims POC: FNOL → documents → coverage → damage → fraud → triage → "
        "settlement → maker-checker approval → payment. **Synthetic data only.**",
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware, allow_origins=[o.strip() for o in s.cors_origins.split(",") if o.strip()],
        allow_methods=["*"], allow_headers=["*"], expose_headers=["X-Correlation-ID"],
    )

    @app.middleware("http")
    async def correlation_and_headers(request: Request, call_next):
        cid = request.headers.get("X-Correlation-ID") or uuid.uuid4().hex[:16]
        request.state.correlation_id = cid
        t0 = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:  # noqa: BLE001
            log.exception("unhandled error", extra={"ctx": {"cid": cid, "path": request.url.path}})
            response = JSONResponse(
                status_code=500,
                content={"error": {"code": "INTERNAL_ERROR", "message": "Unexpected server error", "correlation_id": cid}},
            )
        response.headers["X-Correlation-ID"] = cid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store" if request.url.path.startswith("/api") else response.headers.get("Cache-Control", "")
        if request.url.path.startswith("/api") and not request.url.path.startswith("/api/docs"):
            log.info("request", extra={"ctx": {"cid": cid, "method": request.method, "path": request.url.path,
                                                "status": response.status_code, "ms": round((time.perf_counter() - t0) * 1000, 1)}})
        return response

    app.add_exception_handler(DomainError, domain_error_handler)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError):
        details = [{"field": ".".join(str(p) for p in e["loc"][1:]), "message": e["msg"]} for e in exc.errors()]
        return JSONResponse(status_code=422, content={"error": {
            "code": "VALIDATION_ERROR", "message": "Request validation failed", "details": details,
            "correlation_id": getattr(request.state, "correlation_id", None)}})

    @app.exception_handler(StarletteHTTPException)
    async def http_handler(request: Request, exc: StarletteHTTPException):
        return JSONResponse(status_code=exc.status_code, content={"error": {
            "code": "HTTP_ERROR", "message": str(exc.detail), "correlation_id": getattr(request.state, "correlation_id", None)}})

    api = "/api/v1"
    app.include_router(auth_ref.router, prefix=api)
    app.include_router(claims.router, prefix=api)
    app.include_router(claims.queue, prefix=api)
    app.include_router(workflow.router, prefix=api)
    app.include_router(agentic.router, prefix=api)
    app.include_router(insights.router, prefix=api)

    @app.get("/health", tags=["ops"])
    def health():
        return {"status": "ok"}

    @app.get("/ready", tags=["ops"])
    def ready():
        with get_engine().connect() as conn:
            conn.execute(text("select 1"))
        with session_factory()() as db:
            users = db.execute(select(func.count()).select_from(User)).scalar_one()
        return {"status": "ready", "users": users, "llm_provider": s.llm_provider, "environment": s.environment}

    if s.static_dir and Path(s.static_dir).is_dir():
        static = Path(s.static_dir)
        assets = static / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str):
            if full_path.startswith("api/"):
                return JSONResponse(status_code=404, content={"error": {"code": "NOT_FOUND", "message": "Unknown API route"}})
            target = (static / full_path).resolve()
            if full_path and static.resolve() in target.parents and target.is_file():
                return FileResponse(target)
            return FileResponse(static / "index.html")

    return app


app = create_app()
