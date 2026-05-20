import logging
import uuid
from contextlib import asynccontextmanager
from contextvars import ContextVar

import sentry_sdk
from fastapi import Depends, FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.api.v1.auth import router as auth_router
from app.api.v1.medical import router as medical_router
from app.api.v1.labs import router as labs_router
from app.core.config import get_settings
from app.core.database import engine, get_session
from app.models.lab_exam import LabExam  # Ensure model is registered with SQLModel.metadata
from sqlmodel import Session, select

settings = get_settings()

request_id_ctx: ContextVar[str] = ContextVar("request_id", default="")


class RequestIdFilter(logging.Filter):
    """Inject request_id from contextvars into log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_ctx.get() or "N/A"
        return True


_request_id_filter = RequestIdFilter()

_fmt = logging.Formatter(
    "%(asctime)s | %(levelname)s | %(name)s | [%(request_id)s] | %(message)s",
)

_handler = logging.StreamHandler()
_handler.setFormatter(_fmt)
_handler.addFilter(_request_id_filter)

_root = logging.getLogger()
_root.handlers.clear()
_root.addHandler(_handler)
_root.setLevel(logging.INFO)

logger = logging.getLogger("medassist")

if settings.SENTRY_DSN:
    sentry_sdk.init(dsn=settings.SENTRY_DSN, traces_sample_rate=0.1)


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Generate a unique request ID for tracing and include it in logs."""

    async def dispatch(self, request: Request, call_next):
        request_id = str(uuid.uuid4())
        request.state.request_id = request_id
        token = request_id_ctx.set(request_id)
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            request_id_ctx.reset(token)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("API MedAssist iniciando")
    logger.info("URL de base de datos configurada: %s", "si" if settings.database_url else "no")
    yield
    logger.info("API MedAssist cerrando")
    engine.dispose()


app = FastAPI(
    title="MedAssist API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(RequestIDMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    errors = []
    for error in exc.errors():
        field = ".".join(str(loc) for loc in error["loc"] if loc != "body")
        errors.append({"field": field, "message": error["msg"]})
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"detail": "Error de validacion", "errors": errors},
    )


@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    logger.error("Excepcion no controlada: %s", exc, exc_info=True)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "Error interno del servidor"},
    )


app.include_router(auth_router, prefix="/api/v1/auth", tags=["auth"])
app.include_router(medical_router, prefix="/api/v1/medical", tags=["medical"])
app.include_router(labs_router, prefix="/api/v1/labs", tags=["labs"])


@app.get("/health")
async def health_check():
    return {"status": "ok", "version": "1.0.0"}


@app.get("/health/ready")
async def readiness_check(
    session: Session = Depends(get_session),
):
    """Sonda de disponibilidad: verifica conectividad a la base de datos."""
    try:
        session.exec(select(1)).first()
        return {"status": "ready", "database": "connected"}
    except Exception as exc:
        logger.error("Verificacion de disponibilidad fallo: %s", exc)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "not ready", "database": "disconnected"},
        )
