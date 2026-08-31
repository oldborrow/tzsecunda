import asyncio
import logging
import random

from app.models import Payment, PaymentStatus

logger = logging.getLogger(__name__)


class EmulatedPaymentGateway:
    def __init__(
        self,
        delay_min_seconds: float,
        delay_max_seconds: float,
        success_rate: float,
        rng: random.Random | None = None,
    ) -> None:
        self._delay_min = delay_min_seconds
        self._delay_max = delay_max_seconds
        self._success_rate = success_rate
        self._rng = rng or random.Random()

    async def charge(self, payment: Payment) -> PaymentStatus:
        delay = self._rng.uniform(self._delay_min, self._delay_max)
        logger.info(
            "charging payment %s: %s %s (%.1fs)",
            payment.id,
            payment.amount,
            payment.currency.value,
            delay,
        )
        await asyncio.sleep(delay)
        if self._rng.random() < self._success_rate:
            return PaymentStatus.SUCCEEDED
        return PaymentStatus.FAILED
