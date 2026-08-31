import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

PAYMENT_CREATED = "payment.created"


class PaymentCreatedEvent(BaseModel):
    event_id: uuid.UUID
    event_type: Literal["payment.created"] = PAYMENT_CREATED
    occurred_at: datetime
    payment_id: uuid.UUID
