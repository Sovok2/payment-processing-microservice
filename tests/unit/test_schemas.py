import uuid
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from src.app.api.v1.schemas import PaymentCreate, PaymentResponse
from src.app.models.payment import Currency, PaymentStatus


def _orm(overrides: dict | None = None) -> SimpleNamespace:
    base: dict = {
        "id": uuid.uuid4(),
        "amount": Decimal("50.00"),
        "currency": Currency.EUR,
        "description": "desc",
        "metadata_": {"key": "val"},
        "status": PaymentStatus.PENDING,
        "idempotency_key": "idem-123",
        "webhook_url": "https://hook.example.com",
        "created_at": datetime.now(UTC),
        "updated_at": datetime.now(UTC),
    }
    if overrides:
        base.update(overrides)
    return SimpleNamespace(**base)


class TestPaymentCreate:
    def test_valid_minimal(self):
        p = PaymentCreate(amount=Decimal("10.00"), currency=Currency.RUB)
        assert p.amount == Decimal("10.00")
        assert p.currency == Currency.RUB
        assert p.description is None
        assert p.metadata is None
        assert p.webhook_url is None

    def test_valid_full(self):
        p = PaymentCreate(
            amount=Decimal("99.99"),
            currency=Currency.USD,
            description="Test",
            metadata={"order_id": 42},
            webhook_url="https://example.com/webhook",
        )
        assert p.metadata == {"order_id": 42}

    def test_amount_zero_rejected(self):
        with pytest.raises(ValidationError) as exc:
            PaymentCreate(amount=Decimal("0"), currency=Currency.USD)
        assert any(e["loc"] == ("amount",) for e in exc.value.errors())

    def test_amount_negative_rejected(self):
        with pytest.raises(ValidationError):
            PaymentCreate(amount=Decimal("-1.00"), currency=Currency.EUR)

    def test_description_at_max_length(self):
        PaymentCreate(amount=Decimal("1.00"), currency=Currency.RUB, description="x" * 1024)

    def test_description_exceeds_max_length(self):
        with pytest.raises(ValidationError):
            PaymentCreate(amount=Decimal("1.00"), currency=Currency.RUB, description="x" * 1025)

    def test_invalid_currency_rejected(self):
        with pytest.raises(ValidationError):
            PaymentCreate(amount=Decimal("1.00"), currency="GBP")  # type: ignore[arg-type]

    def test_invalid_webhook_url_rejected(self):
        with pytest.raises(ValidationError):
            PaymentCreate(amount=Decimal("1.00"), currency=Currency.USD, webhook_url="not-a-url")

    def test_too_many_decimal_places_rejected(self):
        with pytest.raises(ValidationError):
            PaymentCreate(amount=Decimal("1.001"), currency=Currency.RUB)


class TestPaymentResponse:
    def test_metadata_alias_maps_to_metadata_key(self):
        resp = PaymentResponse.model_validate(_orm())
        dumped = resp.model_dump(mode="json")
        assert "metadata" in dumped
        assert "metadata_" not in dumped
        assert dumped["metadata"] == {"key": "val"}

    def test_amount_serialized_as_string(self):
        resp = PaymentResponse.model_validate(_orm())
        dumped = resp.model_dump(mode="json")
        assert isinstance(dumped["amount"], str)
        assert dumped["amount"] == "50.00"

    def test_uuid_serialized_as_string(self):
        resp = PaymentResponse.model_validate(_orm())
        dumped = resp.model_dump(mode="json")
        assert isinstance(dumped["id"], str)

    def test_null_optional_fields(self):
        resp = PaymentResponse.model_validate(
            _orm({"description": None, "metadata_": None, "webhook_url": None})
        )
        assert resp.description is None
        assert resp.metadata is None
        assert resp.webhook_url is None

    def test_from_attributes_works(self):
        obj = _orm()
        resp = PaymentResponse.model_validate(obj)
        assert resp.id == obj.id
        assert resp.idempotency_key == obj.idempotency_key
