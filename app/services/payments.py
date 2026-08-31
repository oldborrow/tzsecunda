import hashlib
import json
import logging
import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.events import PaymentCreatedEvent
from app.models import OutboxMessage, Payment
from app.schemas import PaymentCreateRequest

logger = logging.getLogger(__name__)


class IdempotencyConflictError(Exception):
    def __init__(self) -> None:
        super().__init__("Idempotency-Key was already used with a different request payload")


def request_fingerprint(payload: PaymentCreateRequest) -> str:
    data = payload.model_dump(mode="json")
    data["amount"] = str(payload.amount.quantize(Decimal("0.01")))
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


class PaymentService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_payment(
        self, payload: PaymentCreateRequest, idempotency_key: str
    ) -> tuple[Payment, bool]:
        fingerprint = request_fingerprint(payload)

        existing = await self._get_by_idempotency_key(idempotency_key)
        if existing is not None:
            return self._matched_or_conflict(existing, fingerprint), False

        payment = Payment(
            amount=payload.amount,
            currency=payload.currency,
            description=payload.description,
            metadata_=payload.metadata,
            idempotency_key=idempotency_key,
            request_hash=fingerprint,
            webhook_url=str(payload.webhook_url),
        )
        self._session.add(payment)
        try:
            await self._session.flush()
        except IntegrityError:
            await self._session.rollback()
            existing = await self._get_by_idempotency_key(idempotency_key)
            if existing is None:
                raise
            return self._matched_or_conflict(existing, fingerprint), False

        event = PaymentCreatedEvent(
            event_id=uuid.uuid4(),
            occurred_at=payment.created_at,
            payment_id=payment.id,
        )
        self._session.add(
            OutboxMessage(event_type=event.event_type, payload=event.model_dump(mode="json"))
        )
        await self._session.commit()
        logger.info("payment %s accepted, event %s staged in outbox", payment.id, event.event_id)
        return payment, True

    async def get_payment(self, payment_id: uuid.UUID) -> Payment | None:
        return await self._session.get(Payment, payment_id)

    async def _get_by_idempotency_key(self, idempotency_key: str) -> Payment | None:
        result = await self._session.execute(
            select(Payment).where(Payment.idempotency_key == idempotency_key)
        )
        return result.scalar_one_or_none()

    @staticmethod
    def _matched_or_conflict(existing: Payment, fingerprint: str) -> Payment:
        if existing.request_hash != fingerprint:
            raise IdempotencyConflictError()
        logger.info("payment %s returned for repeated idempotency key", existing.id)
        return existing
