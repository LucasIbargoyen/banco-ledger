from collections.abc import AsyncIterator

from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import OperationalError

from app.db.session import get_session
from app.main import app


async def test_health() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert "X-Request-ID" in response.headers


async def test_ready_ok(client: AsyncClient) -> None:
    response = await client.get("/ready", headers={"X-Request-ID": "req-ready-1"})
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}
    assert response.headers["X-Request-ID"] == "req-ready-1"


async def test_ready_returns_503_without_leaking_db_details() -> None:
    class BrokenSession:
        async def execute(self, _stmt: object) -> None:
            raise OperationalError(
                "SELECT 1",
                {},
                ConnectionError("secret-db-host:5432 password=supersecret"),
            )

    async def broken_session() -> AsyncIterator[BrokenSession]:
        yield BrokenSession()

    app.dependency_overrides[get_session] = broken_session
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/ready", headers={"X-Request-ID": "req-ready-fail"})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    body = response.json()
    assert body == {
        "code": "service_unavailable",
        "detail": "Database dependency is unavailable",
        "request_id": "req-ready-fail",
    }
    assert "supersecret" not in response.text
    assert "secret-db-host" not in response.text
