import uuid
from unittest.mock import AsyncMock, patch

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.app.models.outbox import OutboxEvent
from src.app.models.payment import Payment, PaymentStatus

AUTH = {"x-api-key": "test-api-key-12345"}


class TestFullPaymentFlow:
    async def test_payment_status_updated_after_relay_and_consumer(
        self, async_client, engine
    ):
        resp = await async_client.post(
            "/api/v1/payments",
            json={"amount": "25.00", "currency": "USD", "description": "e2e test"},
            headers={**AUTH, "idempotency-key": "e2e-001"},
        )
        assert resp.status_code == 202
        payment_id = uuid.UUID(resp.json()["id"])

        factory = async_sessionmaker(engine, expire_on_commit=False)

        async with factory() as s:
            result = await s.execute(
                select(OutboxEvent).where(OutboxEvent.payment_id == payment_id)
            )
            event = result.scalar_one()
            assert event.published is False

        from src.app.worker.consumer import broker as consumer_broker
        from src.app.worker.relay import relay_broker

        with (
            patch("src.app.worker.relay.async_session_factory", factory),
            patch("src.app.worker.consumer._update_payment_status") as upd_mock,
            patch("src.app.worker.consumer.asyncio.sleep", new=AsyncMock()),
            patch("src.app.worker.consumer.random.uniform", return_value=0.001),
            patch("src.app.worker.consumer.random.random", return_value=0.5),
            patch("src.app.worker.consumer._send_webhook", new=AsyncMock()),
        ):
            upd_mock.side_effect = AsyncMock()

            from faststream.rabbit.testing import TestRabbitBroker

            async with TestRabbitBroker(consumer_broker) as test_broker:

                async def relay_publish(payload, queue):
                    await test_broker.publish(payload, queue=queue)

                with patch.object(relay_broker, "publish", side_effect=relay_publish):
                    from src.app.worker.relay import _relay_once

                    count = await _relay_once()

        assert count == 1
        upd_mock.assert_called_once_with(payment_id, PaymentStatus.SUCCEEDED)

        async with factory() as s:
            result = await s.execute(
                select(OutboxEvent).where(OutboxEvent.payment_id == payment_id)
            )
            event = result.scalar_one()
            assert event.published is True

    async def test_idempotent_post_produces_single_outbox_event(
        self, async_client, engine
    ):
        headers = {**AUTH, "idempotency-key": "e2e-idem-001"}
        body = {"amount": "10.00", "currency": "USD", "description": "idem test"}

        r1 = await async_client.post("/api/v1/payments", json=body, headers=headers)
        r2 = await async_client.post("/api/v1/payments", json=body, headers=headers)
        assert r1.status_code == 202
        assert r2.status_code == 200
        assert r1.json()["id"] == r2.json()["id"]

        payment_id = uuid.UUID(r1.json()["id"])
        factory = async_sessionmaker(engine, expire_on_commit=False)

        async with factory() as s:
            result = await s.execute(
                select(OutboxEvent).where(OutboxEvent.payment_id == payment_id)
            )
            events = result.scalars().all()
            assert len(events) == 1

        from src.app.worker.relay import relay_broker

        with (
            patch("src.app.worker.relay.async_session_factory", factory),
            patch.object(relay_broker, "publish", new=AsyncMock()) as pub_mock,
        ):
            from src.app.worker.relay import _relay_once

            count = await _relay_once()

        assert count == 1
        pub_mock.assert_called_once()

    async def test_partial_relay_failure_marks_only_first(self, async_client, engine):
        headers1 = {**AUTH, "idempotency-key": "e2e-partial-001"}
        headers2 = {**AUTH, "idempotency-key": "e2e-partial-002"}
        body = {"amount": "5.00", "currency": "USD", "description": "partial"}

        r1 = await async_client.post("/api/v1/payments", json=body, headers=headers1)
        r2 = await async_client.post("/api/v1/payments", json=body, headers=headers2)
        assert r1.status_code == 202
        assert r2.status_code == 202

        factory = async_sessionmaker(engine, expire_on_commit=False)
        call_count = 0

        async def publish_side_effect(payload, queue):
            nonlocal call_count
            call_count += 1
            if call_count == 2:
                raise Exception("second publish failed")

        from src.app.worker.relay import relay_broker

        with (
            patch("src.app.worker.relay.async_session_factory", factory),
            patch.object(relay_broker, "publish", side_effect=publish_side_effect),
        ):
            from src.app.worker.relay import _relay_once

            count = await _relay_once()

        assert count == 1

        async with factory() as s:
            result = await s.execute(
                select(OutboxEvent).where(OutboxEvent.published.is_(True))
            )
            assert len(result.scalars().all()) == 1
