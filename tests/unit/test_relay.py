import asyncio
import json
import uuid
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.app.models.outbox import OutboxEvent


def _make_event(published: bool = False) -> OutboxEvent:
    pid = uuid.uuid4()
    return OutboxEvent(
        id=uuid.uuid4(),
        payment_id=pid,
        event_type="payment.created",
        payload=json.dumps({"payment_id": str(pid), "amount": "10.00", "currency": "USD"}),
        published=published,
    )


class TestRelayOnce:
    async def test_publishes_unpublished_and_marks_them(self, db_session, engine):
        db_session.add(_make_event())
        db_session.add(_make_event())
        await db_session.commit()

        factory = async_sessionmaker(engine, expire_on_commit=False)
        with (
            patch("src.app.worker.relay.async_session_factory", factory),
            patch("src.app.worker.relay.relay_broker") as mock_broker,
        ):
            mock_broker.publish = AsyncMock()
            from src.app.worker.relay import _relay_once

            count = await _relay_once()

        assert count == 2
        assert mock_broker.publish.call_count == 2

        async with factory() as s:
            result = await s.execute(select(OutboxEvent).where(OutboxEvent.published.is_(True)))
            assert len(result.scalars().all()) == 2

    async def test_no_events_returns_zero(self, engine):
        factory = async_sessionmaker(engine, expire_on_commit=False)
        with (
            patch("src.app.worker.relay.async_session_factory", factory),
            patch("src.app.worker.relay.relay_broker") as mock_broker,
        ):
            mock_broker.publish = AsyncMock()
            from src.app.worker.relay import _relay_once

            count = await _relay_once()

        assert count == 0
        mock_broker.publish.assert_not_called()

    async def test_first_publish_fails_marks_nothing(self, db_session, engine):
        db_session.add(_make_event())
        db_session.add(_make_event())
        await db_session.commit()

        factory = async_sessionmaker(engine, expire_on_commit=False)
        with (
            patch("src.app.worker.relay.async_session_factory", factory),
            patch("src.app.worker.relay.relay_broker") as mock_broker,
        ):
            mock_broker.publish = AsyncMock(side_effect=Exception("broker down"))
            from src.app.worker.relay import _relay_once

            count = await _relay_once()

        assert count == 0
        async with factory() as s:
            result = await s.execute(select(OutboxEvent).where(OutboxEvent.published.is_(True)))
            assert len(result.scalars().all()) == 0

    async def test_second_publish_fails_marks_only_first(self, db_session, engine):
        db_session.add(_make_event())
        db_session.add(_make_event())
        await db_session.commit()

        call_count = 0

        async def publish_side_effect(payload, queue):
            nonlocal call_count
            call_count += 1
            if call_count == 2:
                raise Exception("second publish failed")

        factory = async_sessionmaker(engine, expire_on_commit=False)
        with (
            patch("src.app.worker.relay.async_session_factory", factory),
            patch("src.app.worker.relay.relay_broker") as mock_broker,
        ):
            mock_broker.publish = AsyncMock(side_effect=publish_side_effect)
            from src.app.worker.relay import _relay_once

            count = await _relay_once()

        assert count == 1
        async with factory() as s:
            result = await s.execute(select(OutboxEvent).where(OutboxEvent.published.is_(True)))
            assert len(result.scalars().all()) == 1

    async def test_already_published_events_skipped(self, db_session, engine):
        db_session.add(_make_event(published=True))
        await db_session.commit()

        factory = async_sessionmaker(engine, expire_on_commit=False)
        with (
            patch("src.app.worker.relay.async_session_factory", factory),
            patch("src.app.worker.relay.relay_broker") as mock_broker,
        ):
            mock_broker.publish = AsyncMock()
            from src.app.worker.relay import _relay_once

            count = await _relay_once()

        assert count == 0
        mock_broker.publish.assert_not_called()


class TestOutboxRelayLoop:
    async def test_sleeps_when_batch_not_full(self):
        sleep_mock = AsyncMock()
        iterations = 0

        async def relay_once_then_cancel():
            nonlocal iterations
            iterations += 1
            if iterations > 1:
                raise asyncio.CancelledError
            return 5  # Less than BATCH_SIZE=100

        with (
            patch("src.app.worker.relay._relay_once", new=relay_once_then_cancel),
            patch("src.app.worker.relay.asyncio.sleep", new=sleep_mock),
        ):
            from src.app.worker.relay import outbox_relay_loop

            with pytest.raises(asyncio.CancelledError):
                await outbox_relay_loop()

        sleep_mock.assert_called_once()

    async def test_skips_sleep_when_batch_full(self):
        sleep_mock = AsyncMock()
        iterations = 0

        async def relay_once_full_batch():
            nonlocal iterations
            iterations += 1
            if iterations > 1:
                raise asyncio.CancelledError
            return 100  # BATCH_SIZE=100

        with (
            patch("src.app.worker.relay._relay_once", new=relay_once_full_batch),
            patch("src.app.worker.relay.asyncio.sleep", new=sleep_mock),
        ):
            from src.app.worker.relay import outbox_relay_loop

            with pytest.raises(asyncio.CancelledError):
                await outbox_relay_loop()

        sleep_mock.assert_not_called()

    async def test_exception_caught_and_loop_continues(self):
        sleep_mock = AsyncMock()
        iterations = 0

        async def failing_then_cancel():
            nonlocal iterations
            iterations += 1
            if iterations == 1:
                raise RuntimeError("db error")
            raise asyncio.CancelledError

        with (
            patch("src.app.worker.relay._relay_once", new=failing_then_cancel),
            patch("src.app.worker.relay.asyncio.sleep", new=sleep_mock),
        ):
            from src.app.worker.relay import outbox_relay_loop

            with pytest.raises(asyncio.CancelledError):
                await outbox_relay_loop()

        # count=0 after exception → sleep called
        sleep_mock.assert_called_once()
