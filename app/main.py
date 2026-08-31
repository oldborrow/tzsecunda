import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from faststream.rabbit import RabbitBroker

from app.api.payments import router as payments_router
from app.config import get_settings
from app.db import Database
from app.logging import configure_logging
from app.messaging.relay import OutboxRelay
from app.messaging.topology import declare_topology


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    settings = get_settings()
    db = Database(settings.database_url)
    broker = RabbitBroker(settings.rabbitmq_url)
    await broker.connect()
    await declare_topology(broker)
    relay = OutboxRelay(
        session_factory=db.session_factory,
        broker=broker,
        poll_interval=settings.outbox_poll_interval_seconds,
        batch_size=settings.outbox_batch_size,
    )
    relay_task = asyncio.create_task(relay.run())
    app.state.db = db
    try:
        yield
    finally:
        relay_task.cancel()
        with suppress(asyncio.CancelledError):
            await relay_task
        await broker.close()
        await db.dispose()


def create_app() -> FastAPI:
    app = FastAPI(title="Payment Processing Service", version="1.0.0", lifespan=lifespan)
    app.include_router(payments_router)

    @app.get("/health", include_in_schema=False)
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
