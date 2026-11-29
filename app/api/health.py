import logging
from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.logging import request_id_var

router = APIRouter(tags=["health"])
logger = logging.getLogger("banco_ledger.health")


@router.get("/health")
async def health() -> dict[str, str]:
    """Liveness probe: verifies the API process is responsive."""
    return {"status": "ok"}


@router.get("/ready", response_model=None)
async def ready(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, str] | JSONResponse:
    """Readiness probe: verifies database connectivity without exposing internals."""
    try:
        await session.execute(text("SELECT 1"))
        return {"status": "ready"}
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        logger.warning(
            "readiness_check_failed",
            extra={"exception_type": type(exc).__name__},
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "code": "service_unavailable",
                "detail": "Database dependency is unavailable",
                "request_id": request_id_var.get(),
            },
        )
