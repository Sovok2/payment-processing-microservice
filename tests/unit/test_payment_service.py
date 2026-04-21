import json
import uuid
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from src.app.models.outbox import OutboxEvent
from src.app.models.payment import Currency, Payment, PaymentStatus
from src.app.services.payment_service import (
    create_payment,
    get_payment_by_id,
    get_payment_by_idempotency_key,
)

_KWARGS: dict = dict(
    amount=Decimal("100.00"),
    currency=Currency.USD,
    description="Test payment",
    metadata={"ref": "abc"},
    webhook_url="https://hook.example.com",
    idempotency_key="test-idem-key-001",
)


class TestGetPaymentById:
    async def test_returns_none_when_missing(self, db_session):
        result = await get_payment_by_id(db_session, uuid.uuid4())
        assert result is None

    async def test_returns_payment_when_exists(self, db_session):
        payment, _ = await create_payment(db_session, **_KWARGS)
        found = await get_payment_by_id(db_session, payment.id)
        assert found is not None
        assert found.id == payment.id


class TestCreatePayment:
    async def test_happy_path_creates_payment(self, db_session):
        payment, created = await create_payment(db_session, **_KWARGS)
        assert created is True
        assert payment.amount == Decimal("100.00")
        assert payment.currency == Currency.USD
        assert payment.status == PaymentStatus.PENDING
        assert payment.idempotency_key == "test-idem-key-001"

    async def test_creates_outbox_event_atomically(self, db_session):
        payment, _ = await create_payment(db_session, **_KWARGS)
        result = await db_session.execute(
            select(OutboxEvent).where(OutboxEvent.payment_id == payment.id)
        )
        event = result.scalar_one_or_none()
        assert event is not None
        assert event.event_type == "payment.created"
        assert event.published is False
        payload = json.loads(event.payload)
        assert payload["payment_id"] == str(payment.id)
        assert payload["currency"] == "USD"
        assert payload["amount"] == "100.00"
        assert payload["metadata"] == {"ref": "abc"}

    async def test_timestamps_set_in_python(self, db_session):
        payment, _ = await create_payment(db_session, **_KWARGS)
        assert payment.created_at is not None
        assert payment.updated_at is not None
        assert payment.created_at == payment.updated_at

    async def test_idempotency_returns_existing(self, db_session):
        p1, c1 = await create_payment(db_session, **_KWARGS)
        p2, c2 = await create_payment(db_session, **_KWARGS)
        assert c1 is True
        assert c2 is False
        assert p1.id == p2.id

    async def test_idempotency_no_second_outbox_event(self, db_session):
        await create_payment(db_session, **_KWARGS)
        await create_payment(db_session, **_KWARGS)
        result = await db_session.execute(select(func.count()).select_from(OutboxEvent))
        assert result.scalar() == 1

    async def test_null_optional_fields(self, db_session):
        payment, created = await create_payment(
            db_session,
            amount=Decimal("1.00"),
            currency=Currency.RUB,
            description=None,
            metadata=None,
            webhook_url=None,
            idempotency_key="null-fields-key",
        )
        assert created is True
        assert payment.description is None
        assert payment.metadata_ is None
        assert payment.webhook_url is None

    async def test_integrity_error_race_condition_returns_existing(self, db_session):
        """Simulate: pre-check finds nothing, commit raises IntegrityError,
        post-rollback SELECT finds the concurrently inserted payment."""
        existing, _ = await create_payment(db_session, **_KWARGS)

        mock_session = AsyncMock()
        call_count = 0

        async def mock_execute(stmt):
            nonlocal call_count
            call_count += 1
            result = MagicMock()
            result.scalar_one_or_none.return_value = None if call_count == 1 else existing
            return result

        mock_session.execute = mock_execute
        mock_session.add = MagicMock()
        mock_session.commit = AsyncMock(
            side_effect=IntegrityError("unique constraint", {}, Exception())
        )
        mock_session.rollback = AsyncMock()

        payment, created = await create_payment(mock_session, **_KWARGS)
        assert created is False
        assert payment.id == existing.id
        mock_session.rollback.assert_called_once()

    async def test_integrity_error_reraised_when_not_duplicate(self, db_session):
        """If post-rollback SELECT also returns None, IntegrityError is re-raised."""
        mock_session = AsyncMock()

        async def mock_execute(stmt):
            result = MagicMock()
            result.scalar_one_or_none.return_value = None
            return result

        mock_session.execute = mock_execute
        mock_session.add = MagicMock()
        mock_session.commit = AsyncMock(
            side_effect=IntegrityError("other violation", {}, Exception())
        )
        mock_session.rollback = AsyncMock()

        with pytest.raises(IntegrityError):
            await create_payment(mock_session, **_KWARGS)
