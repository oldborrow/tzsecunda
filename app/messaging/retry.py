import logging

from faststream.rabbit import RabbitBroker

from app.events import PaymentCreatedEvent
from app.messaging.topology import (
    ATTEMPT_HEADER,
    DEAD_LETTER_EXCHANGE,
    LAST_ERROR_HEADER,
    PAYMENTS_ROUTING_KEY,
    RETRY_EXCHANGE,
)

logger = logging.getLogger(__name__)


def retry_delay_seconds(failed_attempt: int, base_delay: float) -> float:
    return base_delay * 2 ** (failed_attempt - 1)


class FailureRouter:
    def __init__(self, broker: RabbitBroker, max_attempts: int, base_delay: float) -> None:
        self._broker = broker
        self._max_attempts = max_attempts
        self._base_delay = base_delay

    async def route(self, event: PaymentCreatedEvent, attempt: int, error: Exception) -> bool:
        error_summary = repr(error)[:500]
        if attempt < self._max_attempts:
            delay = retry_delay_seconds(attempt, self._base_delay)
            await self._broker.publish(
                event.model_dump(mode="json"),
                exchange=RETRY_EXCHANGE,
                routing_key=PAYMENTS_ROUTING_KEY,
                headers={ATTEMPT_HEADER: attempt + 1, LAST_ERROR_HEADER: error_summary},
                expiration=delay,
                message_id=str(event.event_id),
                correlation_id=str(event.event_id),
                content_type="application/json",
                persist=True,
            )
            logger.warning(
                "payment %s attempt %d/%d failed, retry in %.1fs: %s",
                event.payment_id,
                attempt,
                self._max_attempts,
                delay,
                error_summary,
            )
            return True

        await self._broker.publish(
            event.model_dump(mode="json"),
            exchange=DEAD_LETTER_EXCHANGE,
            routing_key=PAYMENTS_ROUTING_KEY,
            headers={ATTEMPT_HEADER: attempt, LAST_ERROR_HEADER: error_summary},
            message_id=str(event.event_id),
            correlation_id=str(event.event_id),
            content_type="application/json",
            persist=True,
        )
        logger.error(
            "payment %s moved to DLQ after %d attempt(s): %s",
            event.payment_id,
            attempt,
            error_summary,
        )
        return False
