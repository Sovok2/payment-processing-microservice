import uuid

import pytest

AUTH = {"x-api-key": "test-api-key-12345"}


def _body(**overrides) -> dict:
    base = {"amount": "50.00", "currency": "USD", "description": "Integration test"}
    base.update(overrides)
    return base


class TestCreatePayment:
    async def test_returns_202_with_expected_fields(self, async_client):
        resp = await async_client.post(
            "/api/v1/payments",
            json=_body(),
            headers={**AUTH, "idempotency-key": "key-001"},
        )
        assert resp.status_code == 202
        data = resp.json()
        assert data["status"] == "pending"
        assert data["amount"] == "50.00"
        assert data["currency"] == "USD"
        assert data["idempotency_key"] == "key-001"
        for field in ("id", "created_at", "updated_at"):
            assert field in data

    async def test_amount_serialized_as_string(self, async_client):
        resp = await async_client.post(
            "/api/v1/payments",
            json=_body(amount="123.45"),
            headers={**AUTH, "idempotency-key": "key-002"},
        )
        assert resp.status_code == 202
        assert isinstance(resp.json()["amount"], str)
        assert resp.json()["amount"] == "123.45"

    async def test_idempotency_second_call_returns_200_same_id(self, async_client):
        headers = {**AUTH, "idempotency-key": "idem-key-003"}
        r1 = await async_client.post("/api/v1/payments", json=_body(), headers=headers)
        r2 = await async_client.post("/api/v1/payments", json=_body(), headers=headers)
        assert r1.status_code == 202
        assert r2.status_code == 200
        assert r1.json()["id"] == r2.json()["id"]

    async def test_missing_api_key_returns_401(self, async_client):
        resp = await async_client.post(
            "/api/v1/payments",
            json=_body(),
            headers={"idempotency-key": "key-004"},
        )
        assert resp.status_code == 401

    async def test_wrong_api_key_returns_401(self, async_client):
        resp = await async_client.post(
            "/api/v1/payments",
            json=_body(),
            headers={"x-api-key": "bad", "idempotency-key": "key-005"},
        )
        assert resp.status_code == 401

    async def test_missing_idempotency_key_returns_422(self, async_client):
        resp = await async_client.post("/api/v1/payments", json=_body(), headers=AUTH)
        assert resp.status_code == 422

    async def test_amount_zero_returns_422(self, async_client):
        resp = await async_client.post(
            "/api/v1/payments",
            json=_body(amount="0"),
            headers={**AUTH, "idempotency-key": "key-006"},
        )
        assert resp.status_code == 422

    async def test_amount_negative_returns_422(self, async_client):
        resp = await async_client.post(
            "/api/v1/payments",
            json=_body(amount="-10.00"),
            headers={**AUTH, "idempotency-key": "key-007"},
        )
        assert resp.status_code == 422

    async def test_invalid_currency_returns_422(self, async_client):
        resp = await async_client.post(
            "/api/v1/payments",
            json=_body(currency="GBP"),
            headers={**AUTH, "idempotency-key": "key-008"},
        )
        assert resp.status_code == 422

    async def test_invalid_webhook_url_returns_422(self, async_client):
        resp = await async_client.post(
            "/api/v1/payments",
            json=_body(webhook_url="not-a-url"),
            headers={**AUTH, "idempotency-key": "key-009"},
        )
        assert resp.status_code == 422

    async def test_metadata_and_webhook_in_response(self, async_client):
        resp = await async_client.post(
            "/api/v1/payments",
            json=_body(metadata={"order": "99"}, webhook_url="https://hook.example.com"),
            headers={**AUTH, "idempotency-key": "key-010"},
        )
        assert resp.status_code == 202
        data = resp.json()
        assert data["metadata"] == {"order": "99"}
        assert "hook.example.com" in data["webhook_url"]


class TestGetPayment:
    async def test_get_existing_returns_200(self, async_client):
        create = await async_client.post(
            "/api/v1/payments",
            json=_body(),
            headers={**AUTH, "idempotency-key": "get-key-001"},
        )
        payment_id = create.json()["id"]
        resp = await async_client.get(f"/api/v1/payments/{payment_id}", headers=AUTH)
        assert resp.status_code == 200
        assert resp.json()["id"] == payment_id

    async def test_get_returns_pending_status(self, async_client):
        create = await async_client.post(
            "/api/v1/payments",
            json=_body(),
            headers={**AUTH, "idempotency-key": "get-key-002"},
        )
        payment_id = create.json()["id"]
        resp = await async_client.get(f"/api/v1/payments/{payment_id}", headers=AUTH)
        assert resp.json()["status"] == "pending"

    async def test_get_nonexistent_returns_404(self, async_client):
        resp = await async_client.get(f"/api/v1/payments/{uuid.uuid4()}", headers=AUTH)
        assert resp.status_code == 404

    async def test_get_without_api_key_returns_401(self, async_client):
        resp = await async_client.get(f"/api/v1/payments/{uuid.uuid4()}")
        assert resp.status_code == 401

    async def test_get_invalid_uuid_returns_422(self, async_client):
        resp = await async_client.get("/api/v1/payments/not-a-uuid", headers=AUTH)
        assert resp.status_code == 422

    async def test_get_404_message_contains_payment_id(self, async_client):
        fake_id = str(uuid.uuid4())
        resp = await async_client.get(f"/api/v1/payments/{fake_id}", headers=AUTH)
        assert fake_id in resp.json()["detail"]


class TestCreatePaymentEdgeCases:
    async def test_all_currencies_accepted(self, async_client):
        for currency in ("RUB", "USD", "EUR"):
            resp = await async_client.post(
                "/api/v1/payments",
                json=_body(currency=currency),
                headers={**AUTH, "idempotency-key": f"curr-{currency}"},
            )
            assert resp.status_code == 202
            assert resp.json()["currency"] == currency

    async def test_very_large_amount_accepted(self, async_client):
        resp = await async_client.post(
            "/api/v1/payments",
            json=_body(amount="99999999999999.99"),
            headers={**AUTH, "idempotency-key": "large-001"},
        )
        assert resp.status_code == 202
        assert resp.json()["amount"] == "99999999999999.99"

    async def test_amount_with_exact_two_decimals(self, async_client):
        resp = await async_client.post(
            "/api/v1/payments",
            json=_body(amount="12.99"),
            headers={**AUTH, "idempotency-key": "dec-001"},
        )
        assert resp.status_code == 202
        assert resp.json()["amount"] == "12.99"

    async def test_amount_with_no_decimals(self, async_client):
        resp = await async_client.post(
            "/api/v1/payments",
            json=_body(amount="100"),
            headers={**AUTH, "idempotency-key": "dec-002"},
        )
        assert resp.status_code == 202
        assert resp.json()["amount"] == "100"

    async def test_amount_with_more_than_two_decimals_rejected(self, async_client):
        resp = await async_client.post(
            "/api/v1/payments",
            json=_body(amount="10.999"),
            headers={**AUTH, "idempotency-key": "dec-003"},
        )
        assert resp.status_code == 422

    async def test_description_at_exact_max_length(self, async_client):
        long_desc = "x" * 1024
        resp = await async_client.post(
            "/api/v1/payments",
            json=_body(description=long_desc),
            headers={**AUTH, "idempotency-key": "desc-001"},
        )
        assert resp.status_code == 202

    async def test_description_exceeds_max_length_rejected(self, async_client):
        resp = await async_client.post(
            "/api/v1/payments",
            json=_body(description="x" * 1025),
            headers={**AUTH, "idempotency-key": "desc-002"},
        )
        assert resp.status_code == 422

    async def test_description_with_special_characters(self, async_client):
        resp = await async_client.post(
            "/api/v1/payments",
            json=_body(description="Оплата заказа #42 @ $%^&*()"),
            headers={**AUTH, "idempotency-key": "desc-003"},
        )
        assert resp.status_code == 202

    async def test_complex_metadata_object(self, async_client):
        meta = {
            "order_id": 42,
            "user_id": "abc-123",
            "tags": ["promo", "new"],
            "nested": {"level": 2, "items": [1, 2, 3]},
        }
        resp = await async_client.post(
            "/api/v1/payments",
            json=_body(metadata=meta),
            headers={**AUTH, "idempotency-key": "meta-001"},
        )
        assert resp.status_code == 202
        assert resp.json()["metadata"] == meta

    async def test_metadata_as_list_rejected(self, async_client):
        resp = await async_client.post(
            "/api/v1/payments",
            json=_body(metadata=["item1", "item2"]),
            headers={**AUTH, "idempotency-key": "meta-002"},
        )
        assert resp.status_code == 422

    async def test_empty_object_body_rejected(self, async_client):
        resp = await async_client.post(
            "/api/v1/payments",
            json={},
            headers={**AUTH, "idempotency-key": "empty-001"},
        )
        assert resp.status_code == 422

    async def test_empty_idempotency_key_rejected(self, async_client):
        resp = await async_client.post(
            "/api/v1/payments",
            json=_body(),
            headers={**AUTH, "idempotency-key": ""},
        )
        assert resp.status_code == 422

    async def test_idempotency_key_max_length(self, async_client):
        key = "k" * 255
        resp = await async_client.post(
            "/api/v1/payments",
            json=_body(),
            headers={**AUTH, "idempotency-key": key},
        )
        assert resp.status_code == 202
        assert resp.json()["idempotency_key"] == key

    async def test_idempotency_key_exceeds_max_length_rejected(self, async_client):
        resp = await async_client.post(
            "/api/v1/payments",
            json=_body(),
            headers={**AUTH, "idempotency-key": "k" * 256},
        )
        assert resp.status_code == 422

    async def test_response_has_no_extra_fields(self, async_client):
        resp = await async_client.post(
            "/api/v1/payments",
            json=_body(),
            headers={**AUTH, "idempotency-key": "fields-001"},
        )
        expected_keys = {
            "id", "amount", "currency", "description", "metadata",
            "status", "idempotency_key", "webhook_url",
            "created_at", "updated_at",
        }
        assert set(resp.json().keys()) == expected_keys

    async def test_idempotency_third_call_also_returns_200(self, async_client):
        headers = {**AUTH, "idempotency-key": "idem-3rd"}
        r1 = await async_client.post("/api/v1/payments", json=_body(), headers=headers)
        r2 = await async_client.post("/api/v1/payments", json=_body(), headers=headers)
        r3 = await async_client.post("/api/v1/payments", json=_body(), headers=headers)
        assert r1.status_code == 202
        assert r2.status_code == 200
        assert r3.status_code == 200
        assert r1.json()["id"] == r2.json()["id"] == r3.json()["id"]


class TestGetPaymentEdgeCases:
    async def test_get_returns_all_fields_from_post(self, async_client):
        create_resp = await async_client.post(
            "/api/v1/payments",
            json=_body(
                metadata={"key": "val"},
                webhook_url="https://example.com/notify",
            ),
            headers={**AUTH, "idempotency-key": "get-fields-001"},
        )
        payment_id = create_resp.json()["id"]
        resp = await async_client.get(f"/api/v1/payments/{payment_id}", headers=AUTH)
        assert resp.status_code == 200
        data = resp.json()
        assert data["id"] == payment_id
        assert data["amount"] == "50.00"
        assert data["currency"] == "USD"
        assert data["status"] == "pending"
        assert data["metadata"] == {"key": "val"}
        assert data["webhook_url"] == "https://example.com/notify"
        assert data["description"] == "Integration test"
        assert "created_at" in data
        assert "updated_at" in data

    async def test_get_metadata_round_trip(self, async_client):
        meta = {"a": 1, "b": [2, 3], "c": {"d": "e"}}
        create = await async_client.post(
            "/api/v1/payments",
            json=_body(metadata=meta),
            headers={**AUTH, "idempotency-key": "meta-rt-001"},
        )
        pid = create.json()["id"]
        resp = await async_client.get(f"/api/v1/payments/{pid}", headers=AUTH)
        assert resp.json()["metadata"] == meta

    async def test_get_response_field_types(self, async_client):
        create = await async_client.post(
            "/api/v1/payments",
            json=_body(),
            headers={**AUTH, "idempotency-key": "types-001"},
        )
        pid = create.json()["id"]
        resp = await async_client.get(f"/api/v1/payments/{pid}", headers=AUTH)
        data = resp.json()
        assert isinstance(data["id"], str)
        assert isinstance(data["amount"], str)
        assert isinstance(data["currency"], str)
        assert data["status"] in ("pending", "succeeded", "failed")

    @pytest.mark.parametrize("method", ["put", "patch", "delete"])
    async def test_unsupported_methods_return_405(self, async_client, method):
        create = await async_client.post(
            "/api/v1/payments",
            json=_body(),
            headers={**AUTH, "idempotency-key": "method-001"},
        )
        pid = create.json()["id"]
        client_method = getattr(async_client, method)
        resp = await client_method(f"/api/v1/payments/{pid}", headers=AUTH)
        assert resp.status_code == 405
