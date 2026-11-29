import uuid

from httpx import AsyncClient


async def test_create_and_get_account(client: AsyncClient) -> None:
    create_resp = await client.post("/accounts", json={"customer_name": "  Maria Silva  "})
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["customer_name"] == "Maria Silva"
    assert uuid.UUID(created["id"])
    assert "created_at" in created

    get_resp = await client.get(f"/accounts/{created['id']}")
    assert get_resp.status_code == 200
    assert get_resp.json() == created


async def test_create_account_rejects_blank_name(client: AsyncClient) -> None:
    resp = await client.post("/accounts", json={"customer_name": "   "})
    assert resp.status_code == 422


async def test_get_account_not_found(client: AsyncClient) -> None:
    missing_id = uuid.uuid4()
    resp = await client.get(f"/accounts/{missing_id}")
    assert resp.status_code == 404
    assert str(missing_id) in resp.json()["detail"]


async def test_list_accounts_paginates(client: AsyncClient) -> None:
    for name in ["Ana", "Bruno", "Carla"]:
        await client.post("/accounts", json={"customer_name": name})

    page = (await client.get("/accounts", params={"limit": 2, "offset": 0})).json()
    assert page["total"] == 3
    assert len(page["items"]) == 2
    assert (page["limit"], page["offset"]) == (2, 0)

    last = (await client.get("/accounts", params={"limit": 2, "offset": 2})).json()
    assert len(last["items"]) == 1


async def test_list_accounts_requires_api_key(client: AsyncClient) -> None:
    resp = await client.get("/accounts", headers={"X-API-Key": "wrong"})
    assert resp.status_code == 401


async def test_web_console_is_served_without_api_key(client: AsyncClient) -> None:
    page = await client.get("/", headers={"X-API-Key": ""})
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert "Banco Ledger" in page.text

    script = await client.get("/static/app.js", headers={"X-API-Key": ""})
    assert script.status_code == 200
