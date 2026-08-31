import hashlib
import hmac
import logging
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

import httpx
from pydantic import BaseModel

from app.models import Payment

logger = logging.getLogger(__name__)

SIGNATURE_HEADER = "X-Webhook-Signature"


class WebhookPayload(BaseModel):
    payment_id: uuid.UUID
    status: str
    amount: Decimal
    currency: str
    description: str
    metadata: dict[str, Any]
    processed_at: datetime | None


def sign_payload(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class WebhookNotifier:
    def __init__(self, client: httpx.AsyncClient, secret: str) -> None:
        self._client = client
        self._secret = secret

    async def notify(self, payment: Payment) -> None:
        payload = WebhookPayload(
            payment_id=payment.id,
            status=payment.status.value,
            amount=payment.amount,
            currency=payment.currency.value,
            description=payment.description,
            metadata=payment.metadata_,
            processed_at=payment.processed_at,
        )
        body = payload.model_dump_json().encode()
        response = await self._client.post(
            payment.webhook_url,
            content=body,
            headers={
                "Content-Type": "application/json",
                SIGNATURE_HEADER: sign_payload(self._secret, body),
            },
        )
        response.raise_for_status()
        logger.info(
            "webhook for payment %s delivered to %s (%d)",
            payment.id,
            payment.webhook_url,
            response.status_code,
        )

    async def aclose(self) -> None:
        await self._client.aclose()
