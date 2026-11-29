import json
import logging
import uuid

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError, OperationalError

from app.api.error_handlers import register_exception_handlers
from app.db.retry import run_with_db_retry
from app.logging import JsonFormatter, request_id_var
from app.middleware.rate_limit import RateLimitMiddleware
from app.middleware.request_context import RequestContextMiddleware


async def test_standardized_error_format_and_no_input_echo(client: AsyncClient) -> None:
    missing_id = uuid.uuid4()
    not_found = await client.get(
        f"/accounts/{missing_id}",
        headers={"X-Request-ID": "trace-404"},
    )
    assert not_found.status_code == 404
    assert not_found.json()["code"] == "account_not_found"
    assert not_found.json()["request_id"] == "trace-404"

    acc = await client.post("/accounts", json={"customer_name": "Cliente Teste"})
    account_id = acc.json()["id"]

    bad_entry = await client.post(
        f"/accounts/{account_id}/entries",
        headers={"Idempotency-Key": "k-bad", "X-Request-ID": "trace-422"},
        json={"entry_type": "CREDIT", "amount_cents": "sensitive-invalid-token"},
    )
    assert bad_entry.status_code == 422
    body = bad_entry.json()
    assert body["code"] == "validation_error"
    assert body["request_id"] == "trace-422"
    assert "sensitive-invalid-token" not in bad_entry.text


async def test_unhandled_500_does_not_leak_internal_details() -> None:
    test_app = FastAPI()
    register_exception_handlers(test_app)
    test_app.add_middleware(RequestContextMiddleware)

    @test_app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("SELECT * FROM accounts WHERE secret='cpf-12345678900'")

    async with AsyncClient(
        transport=ASGITransport(app=test_app, raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        response = await client.get("/boom", headers={"X-Request-ID": "trace-500"})

    assert response.status_code == 500
    assert response.json() == {
        "code": "internal_error",
        "detail": "Internal server error",
        "request_id": "trace-500",
    }
    assert "cpf-12345678900" not in response.text


async def test_rate_limit_middleware_blocks_excess_and_skips_health() -> None:
    limited_app = FastAPI()
    limited_app.add_middleware(RateLimitMiddleware, max_requests=2, window_seconds=60)
    limited_app.add_middleware(RequestContextMiddleware)

    @limited_app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @limited_app.get("/accounts")
    async def accounts() -> dict[str, str]:
        return {"ok": "yes"}

    async with AsyncClient(
        transport=ASGITransport(app=limited_app),
        base_url="http://test",
    ) as client:
        assert (await client.get("/accounts")).status_code == 200
        assert (await client.get("/accounts")).status_code == 200

        blocked = await client.get("/accounts", headers={"X-Request-ID": "trace-429"})
        assert blocked.status_code == 429
        assert "Retry-After" in blocked.headers
        assert blocked.headers["X-Request-ID"] == "trace-429"
        assert blocked.json() == {
            "code": "rate_limit_exceeded",
            "detail": "Too many requests. Please retry later.",
            "request_id": "trace-429",
        }

        # Probes must remain accessible even when client is rate-limited.
        assert (await client.get("/health")).status_code == 200


def test_json_formatter_redacts_sensitive_fields() -> None:
    formatter = JsonFormatter()
    token = request_id_var.set("req-log-1")
    try:
        record = logging.LogRecord(
            name="banco_ledger.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="audit_event",
            args=(),
            exc_info=None,
        )
        record.customer_name = "Maria Silva"
        record.amount_cents = 50000
        record.balance_cents = 99999
        record.safe_field = "ok"
        parsed = json.loads(formatter.format(record))
    finally:
        request_id_var.reset(token)

    assert parsed["request_id"] == "req-log-1"
    assert parsed["customer_name"] == "[REDACTED]"
    assert parsed["amount_cents"] == "[REDACTED]"
    assert parsed["balance_cents"] == "[REDACTED]"
    assert parsed["safe_field"] == "ok"


async def test_run_with_db_retry_only_retries_transient_errors() -> None:
    attempts = 0

    async def flaky_op() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise OperationalError("SELECT 1", {}, ConnectionResetError("connection lost"))
        return "ok"

    result = await run_with_db_retry(flaky_op, max_attempts=3, base_delay_seconds=0.001)
    assert result == "ok"
    assert attempts == 3

    non_transient_attempts = 0

    async def constraint_fail() -> str:
        nonlocal non_transient_attempts
        non_transient_attempts += 1
        raise IntegrityError("INSERT", {}, Exception("duplicate key"))

    with pytest.raises(IntegrityError):
        await run_with_db_retry(constraint_fail, max_attempts=3, base_delay_seconds=0.001)
    assert non_transient_attempts == 1
