import asyncio
import logging
from datetime import UTC, datetime

from faststream.rabbit import RabbitBroker
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.messaging.topology import PAYMENTS_EXCHANGE, PAYMENTS_ROUTING_KEY
from app.models import OutboxMessage

logger = logging.getLogger(__name__)


class OutboxRelay:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        broker: RabbitBroker,
        poll_interval: float,
        batch_size: int,
    ) -> None:
        self._session_factory = session_factory
        self._broker = broker
        self._poll_interval = poll_interval
        self._batch_size = batch_size

    async def run(self) -> None:
        logger.info("outbox relay started")
        while True:
            try:
                published = await self._publish_batch()
            except Exception:
                logger.exception("outbox relay iteration failed")
                published = 0
            if published < self._batch_size:
                await asyncio.sleep(self._poll_interval)

    async def _publish_batch(self) -> int:
        async with self._session_factory() as session, session.begin():
            result = await session.execute(
                select(OutboxMessage)
                .where(OutboxMessage.published_at.is_(None))
                .order_by(OutboxMessage.id)
                .limit(self._batch_size)
                .with_for_update(skip_locked=True)
            )
            messages = result.scalars().all()
            for message in messages:
                await self._broker.publish(
                    message.payload,
                    exchange=PAYMENTS_EXCHANGE,
                    routing_key=PAYMENTS_ROUTING_KEY,
                    message_id=str(message.payload.get("event_id", message.id)),
                    content_type="application/json",
                    persist=True,
                )
                message.published_at = datetime.now(UTC)
            if messages:
                logger.info("outbox relay published %d event(s)", len(messages))
            return len(messages)
