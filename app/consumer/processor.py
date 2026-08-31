import logging
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.consumer.gateway import EmulatedPaymentGateway
from app.consumer.webhooks import WebhookNotifier
from app.events import PaymentCreatedEvent
from app.models import Payment, PaymentStatus

logger = logging.getLogger(__name__)


class PaymentProcessor:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        gateway: EmulatedPaymentGateway,
        notifier: WebhookNotifier,
    ) -> None:
        self._session_factory = session_factory
        self._gateway = gateway
        self._notifier = notifier

    async def process(self, event: PaymentCreatedEvent) -> None:
        async with self._session_factory() as session:
            payment = await self._locked_payment(session, event)
            if payment is None:
                return

            if payment.status is PaymentStatus.PENDING:
                payment.status = await self._gateway.charge(payment)
                payment.processed_at = datetime.now(UTC)
                await session.commit()
                logger.info("payment %s processed with status %s", payment.id, payment.status.value)

            payment = await self._locked_payment(session, event)
            if payment is None:
                return

            if payment.webhook_delivered_at is None:
                await self._notifier.notify(payment)
                payment.webhook_delivered_at = datetime.now(UTC)
                await session.commit()

    @staticmethod
    async def _locked_payment(session: AsyncSession, event: PaymentCreatedEvent) -> Payment | None:
        payment = await session.get(
            Payment, event.payment_id, with_for_update=True, populate_existing=True
        )
        if payment is None:
            logger.warning(
                "payment %s not found, skipping event %s", event.payment_id, event.event_id
            )
        return payment
