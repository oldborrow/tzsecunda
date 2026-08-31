import httpx
import pytest

from app.config import get_settings
from app.main import create_app

PAYMENT_URL = "/api/v1/payments/00000000-0000-0000-0000-000000000000"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("API_KEY", "test-key")
    monkeypatch.setenv("WEBHOOK_SECRET", "test-secret")
    get_settings.cache_clear()
    transport = httpx.ASGITransport(app=create_app())
    yield httpx.AsyncClient(transport=transport, base_url="http://testserver")
    get_settings.cache_clear()


async def test_missing_api_key_is_rejected(client):
    async with client:
        response = await client.get(PAYMENT_URL)
    assert response.status_code == 401


async def test_wrong_api_key_is_rejected(client):
    async with client:
        response = await client.get(PAYMENT_URL, headers={"X-API-Key": "wrong"})
    assert response.status_code == 401


async def test_health_is_open(client):
    async with client:
        response = await client.get("/health")
    assert response.status_code == 200
