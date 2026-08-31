import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest

from app.consumer.webhooks import SIGNATURE_HEADER, WebhookNotifier, sign_payload
from app.models import Currency, Payment, PaymentStatus

SECRET = "test-secret"


def build_payment() -> Payment:
    return Payment(
        id=uuid.uuid4(),
        amount=Decimal("99.90"),
        currency=Currency.USD,
        description="Subscription",
        metadata_={"plan": "pro"},
        status=PaymentStatus.SUCCEEDED,
        idempotency_key="key-1",
        request_hash="hash",
        webhook_url="https://client.example.com/webhook",
        processed_at=datetime.now(UTC),
    )


def test_signature_matches_hmac_sha256():
    body = b'{"payment_id": "abc"}'
    expected = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    assert sign_payload(SECRET, body) == expected


async def test_notify_sends_signed_payload():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["content"] = request.content
        captured["headers"] = request.headers
        captured["url"] = str(request.url)
        return httpx.Response(200)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    notifier = WebhookNotifier(client, secret=SECRET)
    payment = build_payment()

    await notifier.notify(payment)

    assert captured["url"] == payment.webhook_url
    body = json.loads(captured["content"])
    assert body["payment_id"] == str(payment.id)
    assert body["status"] == "succeeded"
    assert body["amount"] == "99.90"
    assert body["currency"] == "USD"
    assert captured["headers"][SIGNATURE_HEADER] == sign_payload(SECRET, captured["content"])


async def test_notify_raises_on_error_response():
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(500))
    )
    notifier = WebhookNotifier(client, secret=SECRET)

    with pytest.raises(httpx.HTTPStatusError):
        await notifier.notify(build_payment())
