import asyncio
import json
import logging
import random
import uuid
from datetime import UTC, datetime

import aiohttp
from faststream.rabbit import RabbitBroker, RabbitQueue
from sqlalchemy import update

from src.app.config import settings
from src.app.database import async_session_factory
from src.app.models.payment import Payment, PaymentStatus

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3

broker = RabbitBroker(settings.rabbitmq_url)

payments_queue = RabbitQueue(
    "payments.new",
    durable=True,
    arguments={
        "x-dead-letter-exchange": "",
        "x-dead-letter-routing-key": "payments.new.dlq",
    },
)


async def _update_payment_status(payment_id: uuid.UUID, new_status: PaymentStatus) -> None:
    async with async_session_factory() as session:
        await session.execute(
            update(Payment)
            .where(Payment.id == payment_id)
            .values(status=new_status, updated_at=datetime.now(UTC))
        )
        await session.commit()


async def _send_webhook(url: str, payload: dict[str, object]) -> None:
    timeout = aiohttp.ClientTimeout(total=10)
    async with aiohttp.ClientSession(timeout=timeout) as http:
        for attempt in range(MAX_ATTEMPTS):
            try:
                async with http.post(url, json=payload) as resp:
                    resp.raise_for_status()
                    return
            except Exception as exc:
                if attempt < MAX_ATTEMPTS - 1:
                    delay = 2**attempt
                    logger.warning(
                        "Webhook attempt %d/%d failed for %s: %s. Retrying in %ds",
                        attempt + 1,
                        MAX_ATTEMPTS,
                        url,
                        exc,
                        delay,
                    )
                    await asyncio.sleep(delay)
                else:
                    logger.error(
                        "Webhook failed after %d attempts for %s: %s", MAX_ATTEMPTS, url, exc
                    )


async def _process_payment(payment_id: uuid.UUID, webhook_url: str | None) -> None:
    await asyncio.sleep(random.uniform(2, 5))  # noqa: S311

    succeeded = random.random() < 0.9  # noqa: S311
    new_status = PaymentStatus.SUCCEEDED if succeeded else PaymentStatus.FAILED

    await _update_payment_status(payment_id, new_status)
    logger.info("Payment %s → %s", payment_id, new_status.value)

    if webhook_url:
        await _send_webhook(
            webhook_url,
            {"payment_id": str(payment_id), "status": new_status.value},
        )


@broker.subscriber(payments_queue)
async def handle_payment_event(body: str) -> None:
    data: dict[str, object] = json.loads(body)
    payment_id = uuid.UUID(str(data["payment_id"]))
    webhook_url = str(data["webhook_url"]) if data.get("webhook_url") else None

    last_exc: BaseException = RuntimeError("No attempts made")
    for attempt in range(MAX_ATTEMPTS):
        try:
            await _process_payment(payment_id, webhook_url)
            return
        except Exception as exc:
            last_exc = exc
            if attempt < MAX_ATTEMPTS - 1:
                delay = 2**attempt
                logger.warning(
                    "Processing attempt %d/%d failed for payment %s: %s. Retry in %ds",
                    attempt + 1,
                    MAX_ATTEMPTS,
                    payment_id,
                    exc,
                    delay,
                )
                await asyncio.sleep(delay)

    logger.error(
        "Payment %s failed after %d attempts — sending to DLQ", payment_id, MAX_ATTEMPTS
    )
    raise last_exc
