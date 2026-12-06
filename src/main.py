"""FastAPI application factory, lifespan warm-up, middleware, and exception handling."""

from __future__ import annotations

import time
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from src.adversarial.lab import AdversarialLabService
from src.api import (
    routes_admin,
    routes_adversarial,
    routes_calls,
    routes_events,
    routes_health,
    routes_policies,
)
from src.audit.repository import AuditRepository
from src.audit.retention import RetentionService
from src.compliance.mutation_tester import PolicyMutationSimulator
from src.compliance.policy_manager import PolicyLoadError, PolicyManager
from src.core.config import Settings, get_settings
from src.core.logging import get_logger
from src.database.engine import create_sentinel_engine, create_session_factory, init_db
from src.detection.nlp_service import NLPInferenceService
from src.ingestion.session_manager import SessionIsolationError
from src.intervention.pipeline import SentinelPipeline

logger = get_logger("sentinel.app")


class _PayloadTooLargeError(Exception):
    pass


class SecurityHeadersMiddleware:
    """Pure ASGI middleware adding defensive HTTP security headers."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def _send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers") or [])
                headers.extend(
                    [
                        (b"x-content-type-options", b"nosniff"),
                        (b"x-frame-options", b"DENY"),
                        (b"referrer-policy", b"no-referrer"),
                        (b"cache-control", b"no-store"),
                    ]
                )
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, _send_with_headers)


class MaxRequestBodyMiddleware:
    """Pure ASGI middleware enforcing configurable maximum HTTP request payload size."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers") or [])
        cl_raw = headers.get(b"content-length")
        if cl_raw is not None:
            try:
                if int(cl_raw.decode("latin1")) > self.max_bytes:
                    resp = JSONResponse(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        content={
                            "error_type": "payload_too_large",
                            "detail": f"Request body exceeds limit of {self.max_bytes} bytes.",
                        },
                    )
                    await resp(scope, receive, send)
                    return
            except ValueError:
                pass

        received_bytes = 0

        async def _guarded_receive() -> Message:
            nonlocal received_bytes
            message = await receive()
            if message["type"] == "http.request":
                received_bytes += len(message.get("body", b""))
                if received_bytes > self.max_bytes:
                    raise _PayloadTooLargeError()
            return message

        try:
            await self.app(scope, _guarded_receive, send)
        except _PayloadTooLargeError:
            resp = JSONResponse(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                content={
                    "error_type": "payload_too_large",
                    "detail": f"Request body exceeds limit of {self.max_bytes} bytes.",
                },
            )
            await resp(scope, receive, send)


def create_app(
    settings: Optional[Settings] = None,
    *,
    skip_model_load: bool = False,
    injected_nlp_service: Optional[NLPInferenceService] = None,
) -> FastAPI:
    cfg = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = cfg
        engine = create_sentinel_engine(cfg.database_url, cfg.sqlite_busy_timeout_ms)
        app.state.engine = engine
        app.state.session_factory = create_session_factory(engine)
        app.state.db_init_error = None
        try:
            init_db(engine)
        except Exception as exc:
            app.state.db_init_error = str(exc)
            logger.error(f"Database initialization failed: {exc}")

        pm = PolicyManager(app.state.session_factory, cfg.policies_dir)
        app.state.policy_manager = pm
        app.state.policy_load_error = None
        try:
            if app.state.db_init_error is None:
                pm.load_from_directory()
            else:
                app.state.policy_load_error = "Skipped policy DB sync due to DB init error."
        except PolicyLoadError as exc:
            app.state.policy_load_error = str(exc)
            logger.error(f"Policy loading failed: {exc}")

        nlp = injected_nlp_service or NLPInferenceService(
            models_dir=cfg.models_dir,
            fallback_models_dir=cfg.fallback_models_dir,
            allow_silent_fallback=cfg.allow_silent_model_fallback,
        )
        app.state.nlp_service = nlp
        app.state.cold_warmup_ms = None
        app.state.warmup_inference_ms = None

        if not skip_model_load:
            t_load0 = time.perf_counter()
            loaded = nlp.load()
            if loaded:
                warm_pred = nlp.classify_agent_text(
                    "Thank you for verifying. Your installment is scheduled for Friday."
                )
                app.state.warmup_inference_ms = warm_pred.latency_ms
            app.state.cold_warmup_ms = round((time.perf_counter() - t_load0) * 1000.0, 3)

        app.state.pipeline = SentinelPipeline(
            session_factory=app.state.session_factory,
            policy_manager=pm,
            nlp_service=nlp,
            settings=cfg,
        )
        app.state.audit_repo = AuditRepository(redact_at_rest=cfg.redact_pii_at_rest)
        app.state.retention_service = RetentionService(cfg)
        app.state.mutation_simulator = PolicyMutationSimulator(pm)
        app.state.adversarial_lab = AdversarialLabService(
            adversarial_path=cfg.adversarial_data_path,
            policy_manager=pm,
            nlp_service=nlp,
        )

        logger.info(
            "SENTINEL startup complete",
            extra={
                "extra_fields": {
                    "model_loaded": nlp.is_loaded,
                    "model_version": nlp.model_version,
                    "policy_bundle_version": pm.bundle_version,
                    "cold_warmup_ms": app.state.cold_warmup_ms,
                }
            },
        )
        yield
        engine.dispose()

    app = FastAPI(
        title="SENTINEL Compliance & Safety Gateway",
        version=cfg.app_version,
        description="Real-Time AI Voice Agent Safety, Compliance and Runtime Verification Platform",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(MaxRequestBodyMiddleware, max_bytes=cfg.max_request_bytes)
    app.add_middleware(SecurityHeadersMiddleware)

    # Centralized exception handlers (never expose raw tracebacks or customer secrets)
    @app.exception_handler(SessionIsolationError)
    async def _handle_session_isolation(_req: Request, exc: SessionIsolationError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={"error_type": "session_isolation_violation", "detail": str(exc)},
        )

    @app.exception_handler(PolicyLoadError)
    async def _handle_policy_error(_req: Request, exc: PolicyLoadError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"error_type": "policy_unavailable", "detail": str(exc)},
        )

    @app.exception_handler(SQLAlchemyError)
    async def _handle_db_error(_req: Request, exc: SQLAlchemyError) -> JSONResponse:
        logger.error(f"Database error: {type(exc).__name__}")
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "error_type": "database_unavailable",
                "detail": "Database service is temporarily unavailable.",
            },
        )

    # Mount routers
    app.include_router(routes_health.router)
    app.include_router(routes_events.router, prefix=cfg.api_prefix)
    app.include_router(routes_calls.router, prefix=cfg.api_prefix)
    app.include_router(routes_policies.router, prefix=cfg.api_prefix)
    app.include_router(routes_adversarial.router, prefix=cfg.api_prefix)
    app.include_router(routes_admin.router, prefix=cfg.api_prefix)

    return app


app = create_app()
