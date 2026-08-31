import asyncio
import logging

import httpx
from faststream import FastStream
from faststream.rabbit import RabbitBroker
from faststream.rabbit.annotations import RabbitMessage

from app.config import get_settings
from app.consumer.gateway import EmulatedPaymentGateway
from app.consumer.processor import PaymentProcessor
from app.consumer.webhooks import WebhookNotifier
from app.db import Database
from app.events import PaymentCreatedEvent
from app.logging import configure_logging
from app.messaging.retry import FailureRouter
from app.messaging.topology import (
    ATTEMPT_HEADER,
    NEW_PAYMENTS_QUEUE,
    PAYMENTS_EXCHANGE,
    declare_topology,
)

logger = logging.getLogger(__name__)


def attempt_number(message: RabbitMessage) -> int:
    raw_value = message.headers.get(ATTEMPT_HEADER, 1)
    try:
        return max(int(raw_value), 1)
    except (TypeError, ValueError):
        return 1


def build_app() -> FastStream:
    configure_logging()
    settings = get_settings()

    broker = RabbitBroker(
        settings.rabbitmq_url,
        max_consumers=settings.consumer_prefetch_count,
        graceful_timeout=30.0,
    )
    db = Database(settings.database_url)
    gateway = EmulatedPaymentGateway(
        delay_min_seconds=settings.gateway_delay_min_seconds,
        delay_max_seconds=settings.gateway_delay_max_seconds,
        success_rate=settings.gateway_success_rate,
    )
    notifier = WebhookNotifier(
        client=httpx.AsyncClient(timeout=settings.webhook_timeout_seconds),
        secret=settings.webhook_secret,
    )
    processor = PaymentProcessor(db.session_factory, gateway, notifier)
    failure_router = FailureRouter(
        broker=broker,
        max_attempts=settings.max_processing_attempts,
        base_delay=settings.retry_backoff_base_seconds,
    )

    @broker.subscriber(NEW_PAYMENTS_QUEUE, PAYMENTS_EXCHANGE)
    async def handle_new_payment(event: PaymentCreatedEvent, message: RabbitMessage) -> None:
        attempt = attempt_number(message)
        logger.info("processing payment %s, attempt %d", event.payment_id, attempt)
        try:
            await processor.process(event)
        except Exception as error:
            logger.exception(
                "processing of payment %s failed on attempt %d", event.payment_id, attempt
            )
            await failure_router.route(event, attempt, error)

    app = FastStream(broker)

    @app.on_startup
    async def prepare_infrastructure() -> None:
        await broker.connect()
        await declare_topology(broker)

    @app.after_shutdown
    async def release_resources() -> None:
        await notifier.aclose()
        await db.dispose()

    return app


def main() -> None:
    asyncio.run(build_app().run())


if __name__ == "__main__":
    main()
