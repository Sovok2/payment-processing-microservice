import json
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.app.models.payment import PaymentStatus

_PAYMENT_ID = uuid.uuid4()
_WEBHOOK_URL = "https://webhook.example.com/notify"


def _body(webhook_url: str | None = None) -> str:
    return json.dumps(
        {
            "payment_id": str(_PAYMENT_ID),
            "amount": "100.00",
            "currency": "USD",
            "description": None,
            "metadata": None,
            "webhook_url": webhook_url,
        }
    )


def _mock_http_session(raise_on_status: Exception | None = None):
    """Return a mock aiohttp.ClientSession context manager."""
    resp = MagicMock()
    if raise_on_status:
        resp.raise_for_status = MagicMock(side_effect=raise_on_status)
    else:
        resp.raise_for_status = MagicMock()
    resp.__aenter__ = AsyncMock(return_value=resp)
    resp.__aexit__ = AsyncMock(return_value=False)

    http = MagicMock()
    http.post = MagicMock(return_value=resp)
    http.__aenter__ = AsyncMock(return_value=http)
    http.__aexit__ = AsyncMock(return_value=False)
    return http


class TestSendWebhook:
    async def test_success_on_first_attempt_no_sleep(self):
        http = _mock_http_session()
        sleep_mock = AsyncMock()
        with (
            patch("src.app.worker.consumer.aiohttp.ClientSession", return_value=http),
            patch("src.app.worker.consumer.asyncio.sleep", new=sleep_mock),
        ):
            from src.app.worker.consumer import _send_webhook

            await _send_webhook(_WEBHOOK_URL, {"status": "succeeded"})

        sleep_mock.assert_not_called()

    async def test_retries_with_exponential_backoff(self):
        call_count = 0

        def post_side_effect(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            resp = MagicMock()
            exc = Exception(f"err {call_count}") if call_count < 3 else None
            resp.raise_for_status = MagicMock(side_effect=exc)
            resp.__aenter__ = AsyncMock(return_value=resp)
            resp.__aexit__ = AsyncMock(return_value=False)
            return resp

        http = MagicMock()
        http.post = MagicMock(side_effect=post_side_effect)
        http.__aenter__ = AsyncMock(return_value=http)
        http.__aexit__ = AsyncMock(return_value=False)

        sleep_mock = AsyncMock()
        with (
            patch("src.app.worker.consumer.aiohttp.ClientSession", return_value=http),
            patch("src.app.worker.consumer.asyncio.sleep", new=sleep_mock),
        ):
            from src.app.worker.consumer import _send_webhook

            await _send_webhook(_WEBHOOK_URL, {})

        assert sleep_mock.call_count == 2
        sleep_mock.assert_any_call(1)  # 2**0
        sleep_mock.assert_any_call(2)  # 2**1

    async def test_all_attempts_fail_no_exception_raised(self):
        http = _mock_http_session(raise_on_status=Exception("always fails"))
        sleep_mock = AsyncMock()
        with (
            patch("src.app.worker.consumer.aiohttp.ClientSession", return_value=http),
            patch("src.app.worker.consumer.asyncio.sleep", new=sleep_mock),
        ):
            from src.app.worker.consumer import MAX_ATTEMPTS, _send_webhook

            result = await _send_webhook(_WEBHOOK_URL, {})

        assert result is None
        assert sleep_mock.call_count == MAX_ATTEMPTS - 1


class TestProcessPayment:
    async def test_succeeded_outcome(self):
        with (
            patch("src.app.worker.consumer.random.uniform", return_value=0.001),
            patch("src.app.worker.consumer.random.random", return_value=0.5),
            patch("src.app.worker.consumer.asyncio.sleep", new=AsyncMock()),
            patch("src.app.worker.consumer._update_payment_status", new=AsyncMock()) as upd,
            patch("src.app.worker.consumer._send_webhook", new=AsyncMock()) as wh,
        ):
            from src.app.worker.consumer import _process_payment

            await _process_payment(_PAYMENT_ID, _WEBHOOK_URL)

        upd.assert_called_once_with(_PAYMENT_ID, PaymentStatus.SUCCEEDED)
        wh.assert_called_once_with(
            _WEBHOOK_URL, {"payment_id": str(_PAYMENT_ID), "status": "succeeded"}
        )

    async def test_failed_outcome(self):
        with (
            patch("src.app.worker.consumer.random.uniform", return_value=0.001),
            patch("src.app.worker.consumer.random.random", return_value=0.95),
            patch("src.app.worker.consumer.asyncio.sleep", new=AsyncMock()),
            patch("src.app.worker.consumer._update_payment_status", new=AsyncMock()) as upd,
            patch("src.app.worker.consumer._send_webhook", new=AsyncMock()) as wh,
        ):
            from src.app.worker.consumer import _process_payment

            await _process_payment(_PAYMENT_ID, None)

        upd.assert_called_once_with(_PAYMENT_ID, PaymentStatus.FAILED)
        wh.assert_not_called()

    async def test_no_webhook_when_url_none(self):
        with (
            patch("src.app.worker.consumer.random.uniform", return_value=0.001),
            patch("src.app.worker.consumer.random.random", return_value=0.5),
            patch("src.app.worker.consumer.asyncio.sleep", new=AsyncMock()),
            patch("src.app.worker.consumer._update_payment_status", new=AsyncMock()),
            patch("src.app.worker.consumer._send_webhook", new=AsyncMock()) as wh,
        ):
            from src.app.worker.consumer import _process_payment

            await _process_payment(_PAYMENT_ID, None)

        wh.assert_not_called()

    async def test_sleep_uses_random_uniform_value(self):
        sleep_mock = AsyncMock()
        with (
            patch("src.app.worker.consumer.random.uniform", return_value=3.7),
            patch("src.app.worker.consumer.random.random", return_value=0.5),
            patch("src.app.worker.consumer.asyncio.sleep", new=sleep_mock),
            patch("src.app.worker.consumer._update_payment_status", new=AsyncMock()),
            patch("src.app.worker.consumer._send_webhook", new=AsyncMock()),
        ):
            from src.app.worker.consumer import _process_payment

            await _process_payment(_PAYMENT_ID, None)

        sleep_mock.assert_called_once_with(3.7)


class TestHandlePaymentEvent:
    async def test_successful_processing(self):
        from src.app.worker.consumer import broker

        with (
            patch("src.app.worker.consumer.random.uniform", return_value=0.001),
            patch("src.app.worker.consumer.random.random", return_value=0.5),
            patch("src.app.worker.consumer.asyncio.sleep", new=AsyncMock()),
            patch("src.app.worker.consumer._update_payment_status", new=AsyncMock()) as upd,
            patch("src.app.worker.consumer._send_webhook", new=AsyncMock()),
        ):
            from faststream.rabbit.testing import TestRabbitBroker

            async with TestRabbitBroker(broker) as tb:
                await tb.publish(_body(), queue="payments.new")

        upd.assert_called_once_with(_PAYMENT_ID, PaymentStatus.SUCCEEDED)

    async def test_all_retries_fail_raises(self):
        from src.app.worker.consumer import broker

        process_mock = AsyncMock(side_effect=RuntimeError("processing failed"))
        sleep_mock = AsyncMock()

        with (
            patch("src.app.worker.consumer._process_payment", new=process_mock),
            patch("src.app.worker.consumer.asyncio.sleep", new=sleep_mock),
        ):
            from faststream.rabbit.testing import TestRabbitBroker

            with pytest.raises(RuntimeError, match="processing failed"):
                async with TestRabbitBroker(broker) as tb:
                    await tb.publish(_body(), queue="payments.new")

        assert process_mock.call_count == 3
        assert sleep_mock.call_count == 2
        sleep_mock.assert_any_call(1)
        sleep_mock.assert_any_call(2)

    async def test_succeeds_on_second_attempt(self):
        from src.app.worker.consumer import broker

        attempts = 0

        async def process_side_effect(*args, **kwargs):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise RuntimeError("first fails")

        sleep_mock = AsyncMock()
        with (
            patch("src.app.worker.consumer._process_payment", new=process_side_effect),
            patch("src.app.worker.consumer.asyncio.sleep", new=sleep_mock),
        ):
            from faststream.rabbit.testing import TestRabbitBroker

            async with TestRabbitBroker(broker) as tb:
                await tb.publish(_body(), queue="payments.new")

        assert attempts == 2
        sleep_mock.assert_called_once_with(1)

    async def test_webhook_url_passed_correctly(self):
        from src.app.worker.consumer import broker

        process_mock = AsyncMock()
        with patch("src.app.worker.consumer._process_payment", new=process_mock):
            from faststream.rabbit.testing import TestRabbitBroker

            async with TestRabbitBroker(broker) as tb:
                await tb.publish(_body(webhook_url=_WEBHOOK_URL), queue="payments.new")

        process_mock.assert_called_once_with(_PAYMENT_ID, _WEBHOOK_URL)

    async def test_none_webhook_url_passed_as_none(self):
        from src.app.worker.consumer import broker

        process_mock = AsyncMock()
        with patch("src.app.worker.consumer._process_payment", new=process_mock):
            from faststream.rabbit.testing import TestRabbitBroker

            async with TestRabbitBroker(broker) as tb:
                await tb.publish(_body(webhook_url=None), queue="payments.new")

        process_mock.assert_called_once_with(_PAYMENT_ID, None)
