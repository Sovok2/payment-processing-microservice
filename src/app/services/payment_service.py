import json
import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.models.outbox import OutboxEvent
from src.app.models.payment import Currency, Payment, PaymentStatus


async def get_payment_by_id(session: AsyncSession, payment_id: uuid.UUID) -> Payment | None:
    result = await session.execute(select(Payment).where(Payment.id == payment_id))
    return result.scalar_one_or_none()


async def get_payment_by_idempotency_key(
    session: AsyncSession, idempotency_key: str
) -> Payment | None:
    result = await session.execute(
        select(Payment).where(Payment.idempotency_key == idempotency_key)
    )
    return result.scalar_one_or_none()


async def create_payment(
    session: AsyncSession,
    *,
    amount: Decimal,
    currency: Currency,
    description: str | None,
    metadata: dict[str, object] | None,
    webhook_url: str | None,
    idempotency_key: str,
) -> tuple[Payment, bool]:
    """Create payment + outbox event in one transaction.

    Returns (payment, created) where created=False means idempotency hit.
    """
    existing = await get_payment_by_idempotency_key(session, idempotency_key)
    if existing is not None:
        return existing, False

    now = datetime.now(UTC)
    payment = Payment(
        id=uuid.uuid4(),
        amount=amount,
        currency=currency,
        description=description,
        metadata_=metadata,
        status=PaymentStatus.PENDING,
        idempotency_key=idempotency_key,
        webhook_url=webhook_url,
        created_at=now,
        updated_at=now,
    )
    session.add(payment)

    payload = json.dumps(
        {
            "payment_id": str(payment.id),
            "amount": str(amount),
            "currency": currency.value,
            "description": description,
            "metadata": metadata,
            "webhook_url": webhook_url,
        }
    )
    outbox_event = OutboxEvent(
        id=uuid.uuid4(),
        payment_id=payment.id,
        event_type="payment.created",
        payload=payload,
        published=False,
    )
    session.add(outbox_event)

    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        existing = await get_payment_by_idempotency_key(session, idempotency_key)
        if existing is not None:
            return existing, False
        raise

    return payment, True
