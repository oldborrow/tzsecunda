from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.schemas import PaymentCreateRequest


def valid_data() -> dict:
    return {
        "amount": "150.00",
        "currency": "EUR",
        "description": "Invoice 7",
        "webhook_url": "https://example.com/hooks/payments",
    }


def test_valid_request_is_accepted():
    request = PaymentCreateRequest(**valid_data())
    assert request.amount == Decimal("150.00")
    assert request.metadata == {}


def test_amount_must_be_positive():
    with pytest.raises(ValidationError):
        PaymentCreateRequest(**{**valid_data(), "amount": "-1.00"})


def test_amount_rejects_more_than_two_decimal_places():
    with pytest.raises(ValidationError):
        PaymentCreateRequest(**{**valid_data(), "amount": "10.001"})


def test_unsupported_currency_is_rejected():
    with pytest.raises(ValidationError):
        PaymentCreateRequest(**{**valid_data(), "currency": "GBP"})


def test_webhook_url_must_be_http():
    with pytest.raises(ValidationError):
        PaymentCreateRequest(**{**valid_data(), "webhook_url": "ftp://example.com/hook"})


def test_oversized_metadata_is_rejected():
    with pytest.raises(ValidationError):
        PaymentCreateRequest(**{**valid_data(), "metadata": {"blob": "x" * 9000}})
