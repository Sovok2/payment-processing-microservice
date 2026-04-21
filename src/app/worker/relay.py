import asyncio
import logging
from datetime import UTC, datetime

from faststream.rabbit import RabbitBroker
from sqlalchemy import select, update

from src.app.config import settings
from src.app.database import async_session_factory
from src.app.models.outbox import OutboxEvent

logger = logging.getLogger(__name__)

QUEUE_NAME = "payments.new"
BATCH_SIZE = 100

relay_broker = RabbitBroker(settings.rabbitmq_url)


async def _relay_once() -> int:
    async with async_session_factory() as session:
        result = await session.execute(
            select(OutboxEvent)
            .where(OutboxEvent.published.is_(False))
            .order_by(OutboxEvent.created_at)
            .limit(BATCH_SIZE)
            .with_for_update(skip_locked=True)
        )
        events = result.scalars().all()

        published_ids = []
        for event in events:
            try:
                await relay_broker.publish(event.payload, queue=QUEUE_NAME)
                published_ids.append(event.id)
            except Exception:
                logger.exception("Failed to publish outbox event %s", event.id)
                break

        if published_ids:
            await session.execute(
                update(OutboxEvent)
                .where(OutboxEvent.id.in_(published_ids))
                .values(published=True, published_at=datetime.now(UTC))
            )
            await session.commit()

        return len(published_ids)


async def outbox_relay_loop() -> None:
    while True:
        count = 0
        try:
            count = await _relay_once()
            if count:
                logger.info("Published %d outbox events", count)
        except Exception:
            logger.exception("Outbox relay iteration failed")
        # Skip sleep when batch was full — more events are likely pending
        if count < BATCH_SIZE:
            await asyncio.sleep(settings.outbox_poll_interval)
