import uuid
from datetime import UTC, datetime

import pytest

from app.events import PaymentCreatedEvent
from app.messaging.retry import FailureRouter, retry_delay_seconds
from app.messaging.topology import (
    ATTEMPT_HEADER,
    DEAD_LETTER_EXCHANGE,
    RETRY_EXCHANGE,
)


class BrokerStub:
    def __init__(self) -> None:
        self.published: list[dict] = []

    async def publish(self, message, **kwargs) -> None:
        self.published.append({"message": message, **kwargs})


@pytest.fixture
def event() -> PaymentCreatedEvent:
    return PaymentCreatedEvent(
        event_id=uuid.uuid4(),
        occurred_at=datetime.now(UTC),
        payment_id=uuid.uuid4(),
    )


def test_retry_delay_grows_exponentially():
    assert retry_delay_seconds(1, 2.0) == 2.0
    assert retry_delay_seconds(2, 2.0) == 4.0
    assert retry_delay_seconds(3, 2.0) == 8.0


async def test_failed_attempts_below_limit_are_retried(event):
    broker = BrokerStub()
    router = FailureRouter(broker, max_attempts=3, base_delay=2.0)

    retried = await router.route(event, attempt=1, error=RuntimeError("boom"))

    assert retried is True
    assert len(broker.published) == 1
    published = broker.published[0]
    assert published["exchange"] is RETRY_EXCHANGE
    assert published["expiration"] == 2.0
    assert published["headers"][ATTEMPT_HEADER] == 2


async def test_second_failure_uses_longer_delay(event):
    broker = BrokerStub()
    router = FailureRouter(broker, max_attempts=3, base_delay=2.0)

    await router.route(event, attempt=2, error=RuntimeError("boom"))

    assert broker.published[0]["expiration"] == 4.0
    assert broker.published[0]["headers"][ATTEMPT_HEADER] == 3


async def test_final_failure_goes_to_dead_letter_queue(event):
    broker = BrokerStub()
    router = FailureRouter(broker, max_attempts=3, base_delay=2.0)

    retried = await router.route(event, attempt=3, error=RuntimeError("boom"))

    assert retried is False
    published = broker.published[0]
    assert published["exchange"] is DEAD_LETTER_EXCHANGE
    assert "expiration" not in published
    assert published["headers"][ATTEMPT_HEADER] == 3
    assert "boom" in published["headers"]["x-last-error"]
