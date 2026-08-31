import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from app.consumer.processor import PaymentProcessor
from app.events import PaymentCreatedEvent
from app.models import Currency, Payment, PaymentStatus


class GatewayStub:
    def __init__(self, result: PaymentStatus) -> None:
        self.result = result
        self.calls = 0

    async def charge(self, payment: Payment) -> PaymentStatus:
        self.calls += 1
        return self.result


class NotifierStub:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls = 0

    async def notify(self, payment: Payment) -> None:
        self.calls += 1
        if self.error is not None:
            raise self.error


class SessionStub:
    def __init__(self, payment: Payment | None) -> None:
        self.payment = payment
        self.commits = 0

    async def get(self, model, payment_id, with_for_update=False, populate_existing=False):
        return self.payment

    async def commit(self) -> None:
        self.commits += 1

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False


def build_payment(status: PaymentStatus, delivered: bool = False) -> Payment:
    return Payment(
        id=uuid.uuid4(),
        amount=Decimal("10.00"),
        currency=Currency.RUB,
        description="Order",
        metadata_={},
        status=status,
        idempotency_key="key-1",
        request_hash="hash",
        webhook_url="https://example.com/webhook",
        processed_at=datetime.now(UTC) if status is not PaymentStatus.PENDING else None,
        webhook_delivered_at=datetime.now(UTC) if delivered else None,
    )


def build_event(payment: Payment | None) -> PaymentCreatedEvent:
    return PaymentCreatedEvent(
        event_id=uuid.uuid4(),
        occurred_at=datetime.now(UTC),
        payment_id=payment.id if payment else uuid.uuid4(),
    )


def make_processor(payment, gateway, notifier):
    session = SessionStub(payment)
    return PaymentProcessor(lambda: session, gateway, notifier), session


async def test_pending_payment_is_charged_and_notified():
    payment = build_payment(PaymentStatus.PENDING)
    gateway = GatewayStub(PaymentStatus.SUCCEEDED)
    notifier = NotifierStub()
    processor, session = make_processor(payment, gateway, notifier)

    await processor.process(build_event(payment))

    assert gateway.calls == 1
    assert notifier.calls == 1
    assert payment.status is PaymentStatus.SUCCEEDED
    assert payment.processed_at is not None
    assert payment.webhook_delivered_at is not None
    assert session.commits == 2


async def test_processed_and_delivered_payment_is_skipped():
    payment = build_payment(PaymentStatus.SUCCEEDED, delivered=True)
    gateway = GatewayStub(PaymentStatus.SUCCEEDED)
    notifier = NotifierStub()
    processor, session = make_processor(payment, gateway, notifier)

    await processor.process(build_event(payment))

    assert gateway.calls == 0
    assert notifier.calls == 0
    assert session.commits == 0


async def test_redelivery_resends_webhook_without_recharging():
    payment = build_payment(PaymentStatus.FAILED)
    gateway = GatewayStub(PaymentStatus.SUCCEEDED)
    notifier = NotifierStub()
    processor, session = make_processor(payment, gateway, notifier)

    await processor.process(build_event(payment))

    assert gateway.calls == 0
    assert notifier.calls == 1
    assert payment.status is PaymentStatus.FAILED
    assert payment.webhook_delivered_at is not None
    assert session.commits == 1


async def test_missing_payment_is_skipped():
    gateway = GatewayStub(PaymentStatus.SUCCEEDED)
    notifier = NotifierStub()
    processor, session = make_processor(None, gateway, notifier)

    await processor.process(build_event(None))

    assert gateway.calls == 0
    assert notifier.calls == 0
    assert session.commits == 0


async def test_webhook_failure_propagates_and_keeps_delivery_unset():
    payment = build_payment(PaymentStatus.PENDING)
    gateway = GatewayStub(PaymentStatus.SUCCEEDED)
    notifier = NotifierStub(error=RuntimeError("webhook down"))
    processor, session = make_processor(payment, gateway, notifier)

    with pytest.raises(RuntimeError):
        await processor.process(build_event(payment))

    assert payment.status is PaymentStatus.SUCCEEDED
    assert payment.webhook_delivered_at is None
    assert session.commits == 1
