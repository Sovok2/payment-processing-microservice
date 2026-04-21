# Payment Service

Асинхронный микросервис обработки платежей на FastAPI + RabbitMQ.

## Стек

- **FastAPI** + Pydantic v2 — HTTP API
- **SQLAlchemy 2.0** (async) + **PostgreSQL** — хранилище
- **RabbitMQ** + **FastStream** — брокер и воркер
- **Alembic** — миграции
- **Docker Compose** — инфраструктура

## Архитектура

```
POST /payments
    │
    ▼
[api container]
  ├─ Создаёт Payment + OutboxEvent в одной транзакции
  └─ Outbox relay (asyncio task)
       └─ Каждые 2с читает unpublished события → публикует в payments.new

[consumer container]
  └─ Читает payments.new
       ├─ Эмулирует обработку (2-5с, 90% success / 10% failed)
       ├─ Обновляет статус в БД
       ├─ Отправляет webhook (3 попытки, экспоненциальная задержка)
       └─ При 3 инфраструктурных сбоях → nack → payments.new.dlq
```

## Быстрый запуск

```bash
# 1. Скопировать конфиг (или использовать .env из репозитория)
cp .env.example .env

# 2. Запустить все сервисы
docker compose up --build

# 3. Дождаться сообщения "[api] Starting uvicorn..." в логах
```

API доступен на `http://localhost:8000`.  
RabbitMQ Management UI: `http://localhost:15672` (guest/guest).

## API

### Аутентификация

Все запросы требуют заголовок:
```
X-API-Key: super-secret-api-key
```

### Создать платёж

```bash
curl -X POST http://localhost:8000/api/v1/payments \
  -H "Content-Type: application/json" \
  -H "X-API-Key: super-secret-api-key" \
  -H "Idempotency-Key: unique-key-001" \
  -d '{
    "amount": "100.50",
    "currency": "RUB",
    "description": "Оплата заказа #42",
    "metadata": {"order_id": 42, "user_id": 7},
    "webhook_url": "https://webhook.site/your-uuid"
  }'
```

Ответ `202 Accepted`:
```json
{
  "id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "amount": "100.50",
  "currency": "RUB",
  "description": "Оплата заказа #42",
  "metadata": {"order_id": 42, "user_id": 7},
  "status": "pending",
  "idempotency_key": "unique-key-001",
  "webhook_url": "https://webhook.site/your-uuid",
  "created_at": "2026-04-21T10:00:00Z",
  "updated_at": "2026-04-21T10:00:00Z"
}
```

Повторный запрос с тем же `Idempotency-Key` вернёт `200 OK` с теми же данными (новая запись в outbox не создаётся).

### Получить платёж

```bash
curl http://localhost:8000/api/v1/payments/3fa85f64-5717-4562-b3fc-2c963f66afa6 \
  -H "X-API-Key: super-secret-api-key"
```

Ответ `200 OK` — та же схема, что выше. Статус обновится на `succeeded` или `failed` через ~2-5 секунд после создания.

### Swagger UI

```
http://localhost:8000/docs
```

## Конфигурация (.env)

| Переменная | Описание | По умолчанию |
|---|---|---|
| `API_KEY` | Статический ключ для `X-API-Key` | `super-secret-api-key` |
| `DATABASE_URL` | Async SQLAlchemy URL | postgres://...@postgres/... |
| `RABBITMQ_URL` | AMQP URL | amqp://guest:guest@rabbitmq/ |
| `OUTBOX_POLL_INTERVAL` | Интервал опроса outbox (сек) | `2.0` |
| `DEBUG` | Включить SQL-логирование | `false` |

## Гарантии доставки (Outbox Pattern)

1. `POST /payments` записывает `Payment` и `OutboxEvent` **в одной транзакции** — либо оба, либо ни один.
2. Relay читает неопубликованные события с `SELECT ... FOR UPDATE SKIP LOCKED` (защита от дублей при масштабировании).
3. После успешной публикации в RabbitMQ событие помечается `published=True`.
4. Consumer при инфраструктурной ошибке делает 3 попытки с задержкой (1с, 2с), затем `nack` → **Dead Letter Queue** `payments.new.dlq`.

## Структура проекта

```
src/
├── consumer.py              # точка входа consumer-контейнера
└── app/
    ├── main.py              # FastAPI app + lifespan (outbox relay)
    ├── config.py            # pydantic-settings
    ├── database.py          # async engine + session factory
    ├── models/              # SQLAlchemy ORM (Payment, OutboxEvent)
    ├── api/v1/              # роутеры, схемы Pydantic
    ├── services/            # бизнес-логика (create_payment)
    └── worker/
        ├── relay.py         # outbox relay loop
        └── consumer.py      # FastStream broker + subscriber
migrations/                  # Alembic
```
