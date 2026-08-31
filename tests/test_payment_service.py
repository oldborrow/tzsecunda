from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import Payment
from app.schemas import PaymentCreateRequest
from app.services.payments import IdempotencyConflictError, PaymentService, request_fingerprint


class ResultStub:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class SessionStub:
    def __init__(self, lookup_results, flush_error=None):
        self.lookup_results = list(lookup_results)
        self.flush_error = flush_error
        self.added = []
        self.rolled_back = False
        self.committed = False

    async def execute(self, statement):
        return ResultStub(self.lookup_results.pop(0))

    def add(self, instance):
        self.added.append(instance)

    async def flush(self):
        if self.flush_error is not None:
            raise self.flush_error

    async def rollback(self):
        self.rolled_back = True

    async def commit(self):
        self.committed = True


def build_payload() -> PaymentCreateRequest:
    return PaymentCreateRequest(
        amount=Decimal("100.00"),
        currency="RUB",
        description="Order #42",
        webhook_url="https://example.com/webhook",
    )


def existing_payment(payload: PaymentCreateRequest) -> Payment:
    return Payment(request_hash=request_fingerprint(payload), idempotency_key="key-1")


def duplicate_key_error() -> IntegrityError:
    return IntegrityError("INSERT INTO payments ...", {}, Exception("uq_payments_idempotency_key"))


def test_matched_or_conflict_returns_payment_on_matching_hash():
    payload = build_payload()
    payment = existing_payment(payload)
    result = PaymentService._matched_or_conflict(payment, request_fingerprint(payload))
    assert result is payment


def test_matched_or_conflict_raises_on_hash_mismatch():
    payment = existing_payment(build_payload())
    with pytest.raises(IdempotencyConflictError):
        PaymentService._matched_or_conflict(payment, "different-hash")


async def test_repeated_key_returns_existing_payment_without_insert():
    payload = build_payload()
    payment = existing_payment(payload)
    session = SessionStub(lookup_results=[payment])

    result, created = await PaymentService(session).create_payment(payload, "key-1")

    assert result is payment
    assert created is False
    assert session.added == []
    assert session.committed is False


async def test_concurrent_duplicate_resolves_via_integrity_error():
    payload = build_payload()
    payment = existing_payment(payload)
    session = SessionStub(lookup_results=[None, payment], flush_error=duplicate_key_error())

    result, created = await PaymentService(session).create_payment(payload, "key-1")

    assert result is payment
    assert created is False
    assert session.rolled_back is True
    assert session.committed is False


async def test_concurrent_duplicate_with_different_payload_conflicts():
    payload = build_payload()
    other = existing_payment(build_payload())
    other.request_hash = "different-hash"
    session = SessionStub(lookup_results=[None, other], flush_error=duplicate_key_error())

    with pytest.raises(IdempotencyConflictError):
        await PaymentService(session).create_payment(payload, "key-1")
