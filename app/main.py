from fastapi import Depends, FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import accounts, entries, health, ui
from app.api.auth import require_api_key
from app.api.error_handlers import register_exception_handlers
from app.config import settings
from app.logging import configure_logging
from app.middleware.rate_limit import RateLimitMiddleware
from app.middleware.request_context import RequestContextMiddleware

configure_logging(settings.log_level)

app = FastAPI(title="Banco Ledger", version="0.1.0")
register_exception_handlers(app)

# Added in reverse execution order: RequestContextMiddleware runs outermost so
# every response (including 429 from RateLimitMiddleware) receives X-Request-ID.
app.add_middleware(
    RateLimitMiddleware,
    max_requests=settings.rate_limit_requests,
    window_seconds=settings.rate_limit_window_seconds,
)
app.add_middleware(RequestContextMiddleware)

app.mount("/static", StaticFiles(directory=ui.STATIC_DIR), name="static")
app.include_router(ui.router)
app.include_router(health.router)
app.include_router(accounts.router, dependencies=[Depends(require_api_key)])
app.include_router(entries.router, dependencies=[Depends(require_api_key)])
