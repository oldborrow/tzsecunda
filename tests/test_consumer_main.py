from types import SimpleNamespace

import pytest

from app.consumer.main import attempt_number


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({}, 1),
        ({"x-attempt": 1}, 1),
        ({"x-attempt": 3}, 3),
        ({"x-attempt": "2"}, 2),
        ({"x-attempt": "garbage"}, 1),
        ({"x-attempt": None}, 1),
        ({"x-attempt": 0}, 1),
        ({"x-attempt": -5}, 1),
    ],
)
def test_attempt_number_parsing(headers, expected):
    message = SimpleNamespace(headers=headers)
    assert attempt_number(message) == expected
