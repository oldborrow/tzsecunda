from decimal import Decimal

from app.schemas import PaymentCreateRequest
from app.services.payments import request_fingerprint


def build_request(**overrides) -> PaymentCreateRequest:
    data = {
        "amount": Decimal("100.50"),
        "currency": "RUB",
        "description": "Order #42",
        "metadata": {"order_id": 42, "customer": "alice"},
        "webhook_url": "https://example.com/webhook",
    }
    data.update(overrides)
    return PaymentCreateRequest(**data)


def test_fingerprint_is_deterministic():
    assert request_fingerprint(build_request()) == request_fingerprint(build_request())


def test_fingerprint_ignores_metadata_key_order():
    first = build_request(metadata={"a": 1, "b": 2})
    second = build_request(metadata={"b": 2, "a": 1})
    assert request_fingerprint(first) == request_fingerprint(second)


def test_fingerprint_changes_with_amount():
    assert request_fingerprint(build_request()) != request_fingerprint(
        build_request(amount=Decimal("100.51"))
    )


def test_fingerprint_normalizes_decimal_scale():
    assert request_fingerprint(build_request(amount=Decimal("100.5"))) == request_fingerprint(
        build_request(amount=Decimal("100.50"))
    )


def test_fingerprint_changes_with_metadata():
    assert request_fingerprint(build_request()) != request_fingerprint(
        build_request(metadata={"order_id": 43})
    )
