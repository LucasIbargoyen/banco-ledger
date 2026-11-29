import asyncio
import logging
import random
from collections.abc import Awaitable, Callable

from sqlalchemy.exc import InterfaceError, OperationalError

logger = logging.getLogger("banco_ledger.db.retry")

TRANSIENT_EXCEPTIONS: tuple[type[BaseException], ...] = (
    OperationalError,
    InterfaceError,
    ConnectionError,
    TimeoutError,
)


def is_transient_db_error(exc: BaseException) -> bool:
    """Return True only for connection/network-level transient errors."""
    if isinstance(exc, (ConnectionError, TimeoutError)):
        return True
    if isinstance(exc, (OperationalError, InterfaceError)):
        return bool(exc.connection_invalidated) or isinstance(
            exc.orig, (ConnectionError, TimeoutError, OSError)
        )
    return False


async def run_with_db_retry[T](
    operation: Callable[[], Awaitable[T]],
    *,
    max_attempts: int = 3,
    base_delay_seconds: float = 0.05,
) -> T:
    """Retry a database unit of work with exponential backoff on transient connection errors."""
    attempt = 1
    while True:
        try:
            return await operation()
        except TRANSIENT_EXCEPTIONS as exc:
            if attempt >= max_attempts or not is_transient_db_error(exc):
                raise
            delay = base_delay_seconds * (2 ** (attempt - 1))
            jitter = random.uniform(0.0, delay * 0.25)
            logger.warning(
                "transient_db_error_retrying",
                extra={"attempt": attempt, "max_attempts": max_attempts},
            )
            await asyncio.sleep(delay + jitter)
            attempt += 1
