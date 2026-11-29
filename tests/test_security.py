import json
import logging
import uuid
from collections.abc import AsyncIterator

from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import settings
from app.db.session import get_session
from app.logging import JsonFormatter
from app.main import app


async def test_protected_endpoints_require_valid_api_key(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async def override_get_session() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    account_id = uuid.uuid4()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        ) as unauth_client:
            # Probes must stay accessible without API key.
            assert (await unauth_client.get("/health")).status_code == 200
            assert (await unauth_client.get("/ready")).status_code == 200

            endpoints = [
                ("POST", "/accounts", {"customer_name": "Maria"}),
                ("GET", f"/accounts/{account_id}", None),
                (
                    "POST",
                    f"/accounts/{account_id}/entries",
                    {"entry_type": "CREDIT", "amount_cents": 100},
                ),
                ("GET", f"/accounts/{account_id}/balance", None),
                ("GET", f"/accounts/{account_id}/entries", None),
            ]
            for method, path, body in endpoints:
                missing_resp = await unauth_client.request(method, path, json=body)
                assert missing_resp.status_code == 401
                assert missing_resp.json()["code"] == "http_error"

                wrong_resp = await unauth_client.request(
                    method,
                    path,
                    json=body,
                    headers={"X-API-Key": "wrong-secret-key"},
                )
                assert wrong_resp.status_code == 401
                assert settings.api_key not in wrong_resp.text
                assert "wrong-secret-key" not in wrong_resp.text

            valid_resp = await unauth_client.post(
                "/accounts",
                json={"customer_name": "Maria"},
                headers={"X-API-Key": settings.api_key},
            )
            assert valid_resp.status_code == 201
    finally:
        app.dependency_overrides.clear()


def test_json_formatter_redacts_api_key_fields() -> None:
    formatter = JsonFormatter()
    record = logging.LogRecord(
        name="banco_ledger.auth",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg="auth_check",
        args=(),
        exc_info=None,
    )
    record.api_key = "super-secret"
    setattr(record, "x-api-key", "another-secret")
    parsed = json.loads(formatter.format(record))

    assert parsed["api_key"] == "[REDACTED]"
    assert parsed["x-api-key"] == "[REDACTED]"
