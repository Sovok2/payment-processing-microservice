import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_serializer

from src.app.models.payment import Currency, PaymentStatus


class PaymentCreate(BaseModel):
    amount: Decimal = Field(..., gt=0, decimal_places=2, description="Payment amount")
    currency: Currency
    description: str | None = Field(default=None, max_length=1024)
    metadata: dict[str, object] | None = None
    webhook_url: HttpUrl | None = None


class PaymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: uuid.UUID
    amount: Decimal
    currency: Currency
    description: str | None
    metadata: dict[str, object] | None = Field(
        default=None, validation_alias="metadata_", serialization_alias="metadata"
    )
    status: PaymentStatus
    idempotency_key: str
    webhook_url: str | None
    created_at: datetime
    updated_at: datetime

    @field_serializer("amount")
    def serialize_amount(self, v: Decimal) -> str:
        return str(v)
