# Payment Service

Асинхронный сервис обработки платежей. Принимает запрос на оплату, обрабатывает его через эмуляцию внешнего платёжного шлюза и уведомляет клиента вебхуком.

## Стек

- Python 3.12, FastAPI, Pydantic v2
- SQLAlchemy 2.0 (async) + asyncpg, Alembic
- PostgreSQL 16
- RabbitMQ 3.13 + FastStream
- Docker, docker-compose

## Как это работает

```
client -> POST /api/v1/payments -> API: одной транзакцией пишет payments + outbox
outbox relay (фоновая задача в API) -> publish в RabbitMQ (exchange "payments")
queue "payments.new" -> consumer: эмуляция шлюза (2-5 c, 90/10) -> статус в БД -> webhook
```

1. POST создаёт платёж со статусом `pending` и запись события `payment.created` в таблице `outbox`. Обе записи в одной транзакции, ответ 202.
2. Фоновый relay в процессе API выбирает неопубликованные записи через `FOR UPDATE SKIP LOCKED`, публикует их в exchange `payments` с ключом `payments.new` (persistent, publisher confirms) и помечает `published_at`. Если брокер лежит, записи копятся в outbox и уезжают после восстановления.
3. Consumer читает `payments.new`: эмулирует обработку во внешнем шлюзе (2-5 секунд, 90% успех / 10% отказ), обновляет статус (`succeeded` / `failed`), ставит `processed_at` и шлёт webhook на указанный URL.

### Гарантии

- Transactional outbox: событие фиксируется той же транзакцией БД, что и платёж, поэтому ситуация "платёж принят, событие потеряно" исключена. Семантика at-least-once. Опубликованные записи не удаляются и работают как журнал событий; скорость выборки relay при росте таблицы держит частичный индекс по неопубликованным строкам.
- Идемпотентный consumer: повторная доставка события безопасна. Уже обработанный платёж не прогоняется через шлюз второй раз, уже доставленный webhook не шлётся повторно. Строка платежа берётся с `FOR UPDATE`, так что параллельная двойная обработка тоже исключена.
- Retry с экспоненциальной задержкой: при инфраструктурной ошибке (недоступна БД, webhook вернул не-2xx или не отвечает) сообщение переопубликовывается в очередь `payments.new.retry` с per-message TTL. После первой неудачи 2 с, после второй 4 с (`RETRY_BACKOFF_BASE_SECONDS * 2^(attempt-1)`). По истечении TTL сообщение возвращается в `payments.new` через dead-letter роутинг. Номер попытки едет в заголовке `x-attempt`.
- Dead Letter Queue: после 3 неудачных попыток (`MAX_PROCESSING_ATTEMPTS`) сообщение публикуется в exchange `payments.dlx` и оседает в `payments.new.dlq` с заголовками `x-attempt` и `x-last-error` для разбора. У основной очереди тоже настроен DLX как страховка на случай, когда сообщение отбрасывается ещё до обработки (нечитаемое тело, сбой самой переотправки в retry). Такие сообщения приходят со стандартным заголовком `x-death` вместо `x-attempt`.
- Идемпотентность API: заголовок `Idempotency-Key` обязателен. Повторный запрос с тем же ключом и телом возвращает уже созданный платёж, с тем же ключом и другим телом получает `409 Conflict`. Гонки параллельных одинаковых запросов разруливаются уникальным ограничением в БД.

Отказ шлюза (те самые 10%) считается финальным бизнес-результатом: платёж получает статус `failed`, клиенту уходит webhook. Retry и DLQ применяются к сбоям инфраструктуры, а не к отказу оплаты.

Retry сделан одной очередью с per-message TTL, а не отдельной очередью на каждую задержку. У этого подхода известный минус: сообщение с меньшим TTL может подождать за головой очереди с большим (head-of-line blocking). При задержках 2-4 секунды это роли не играет, зато топология заметно проще.

### Топология RabbitMQ

| Exchange | Очередь | Назначение |
|---|---|---|
| `payments` (direct) | `payments.new` | Новые события `payment.created` |
| `payments.retry` (direct) | `payments.new.retry` | Отложенные повторы (TTL, затем DLX обратно в `payments`) |
| `payments.dlx` (direct) | `payments.new.dlq` | Сообщения, не обработанные после 3 попыток |

## Запуск

```bash
docker compose up --build
```

Поднимаются: `postgres`, `rabbitmq`, одноразовый контейнер `migrations` (alembic upgrade head), `api` (http://localhost:8000), `consumer` и вспомогательный `webhook-sink` (http://localhost:8080), приёмник вебхуков для локальной проверки.

- Swagger UI: http://localhost:8000/docs
- RabbitMQ management: http://localhost:15672 (payments / payments)

Ключ API по умолчанию `secret-api-key`, переопределяется переменной `API_KEY`.

## Примеры

Создание платежа:

```bash
curl -s -X POST http://localhost:8000/api/v1/payments \
  -H "Content-Type: application/json" \
  -H "X-API-Key: secret-api-key" \
  -H "Idempotency-Key: order-42-attempt-1" \
  -d '{
    "amount": "1500.00",
    "currency": "RUB",
    "description": "Заказ №42",
    "metadata": {"order_id": 42},
    "webhook_url": "http://webhook-sink:8080/webhook"
  }'
```

```json
{"payment_id": "3f6f1c9e-...", "status": "pending", "created_at": "2026-08-30T12:00:00Z"}
```

Повторный запрос с тем же `Idempotency-Key` и телом вернёт тот же `payment_id`, с другим телом придёт `409`.

Статус платежа (через несколько секунд станет `succeeded` или `failed`):

```bash
curl -s http://localhost:8000/api/v1/payments/<payment_id> -H "X-API-Key: secret-api-key"
```

Полученные вебхуки видны в логах `webhook-sink` и по адресу:

```bash
curl -s http://localhost:8080/received
```

### Webhook

`POST` на указанный `webhook_url`, тело:

```json
{
  "payment_id": "3f6f1c9e-...",
  "status": "succeeded",
  "amount": "1500.00",
  "currency": "RUB",
  "description": "Заказ №42",
  "metadata": {"order_id": 42},
  "processed_at": "2026-08-30T12:00:05Z"
}
```

В заголовке `X-Webhook-Signature` лежит HMAC-SHA256 от тела запроса с ключом `WEBHOOK_SECRET`, по нему получатель может проверить подлинность. Доставка считается успешной при любом 2xx. Из-за at-least-once семантики webhook может прийти повторно, получателю стоит дедуплицировать по `payment_id`.

### Как посмотреть retry и DLQ

Создайте платёж с недоступным `webhook_url` (например, `http://nowhere.invalid/webhook`): consumer обработает платёж, трижды попробует доставить webhook с паузами 2 и 4 секунды, после чего сообщение окажется в `payments.new.dlq`. Это видно в management UI и в логах consumer.

## Конфигурация

| Переменная | По умолчанию | Описание |
|---|---|---|
| `DATABASE_URL` | `postgresql+asyncpg://payments:payments@localhost:5432/payments` | Подключение к PostgreSQL |
| `RABBITMQ_URL` | `amqp://payments:payments@localhost:5672/` | Подключение к RabbitMQ |
| `API_KEY` | нет, задать обязательно | Ключ для заголовка `X-API-Key` |
| `WEBHOOK_SECRET` | нет, задать обязательно | Секрет HMAC-подписи вебхуков |
| `GATEWAY_DELAY_MIN_SECONDS` / `GATEWAY_DELAY_MAX_SECONDS` | `2.0` / `5.0` | Задержка эмуляции шлюза |
| `GATEWAY_SUCCESS_RATE` | `0.9` | Доля успешных платежей |
| `MAX_PROCESSING_ATTEMPTS` | `3` | Попыток обработки до DLQ |
| `RETRY_BACKOFF_BASE_SECONDS` | `2.0` | База экспоненциальной задержки |
| `WEBHOOK_TIMEOUT_SECONDS` | `10.0` | Таймаут HTTP-запроса вебхука |
| `CONSUMER_PREFETCH_COUNT` | `10` | Prefetch consumer'а |
| `OUTBOX_POLL_INTERVAL_SECONDS` | `0.5` | Период опроса outbox |
| `OUTBOX_BATCH_SIZE` | `100` | Размер батча публикации outbox |

Аутентификация: все бизнес-эндпоинты требуют `X-API-Key`. Открыты только `/health` и документация.

## Тесты и линтер

```bash
docker run --rm -v "$PWD":/src -w /src python:3.12-slim \
  sh -c "pip install -q '.[dev]' && ruff check . && pytest -q"
```

Локально (нужен Python 3.12+): `pip install -e '.[dev]' && pytest`.

## Структура проекта

```
app/
  api/            маршруты и зависимости FastAPI
  consumer/       обработчик очереди: шлюз, процессор, вебхуки
  messaging/      топология RabbitMQ, outbox relay, политика ретраев
  services/       бизнес-логика создания и чтения платежей
  models.py       ORM-модели payments и outbox
  schemas.py      схемы запросов и ответов API
  events.py       контракт события payment.created
migrations/       Alembic
tools/            webhook_sink, приёмник вебхуков для демо
tests/            юнит-тесты
```

## Что можно улучшить

- Вынести outbox relay в отдельный процесс и масштабировать API горизонтально (SKIP LOCKED уже позволяет запускать несколько экземпляров relay).
- Quorum-очереди и `x-delivery-limit` вместо ручного счётчика попыток, либо плагин delayed message exchange вместо TTL-очереди.
- Метрики Prometheus (глубина outbox, латентность обработки, размер DLQ), трассировка OpenTelemetry.
- Ротация API-ключей, секрет вебхука на клиента, rate limiting.
- Проверка `webhook_url` на loopback и приватные адреса (SSRF). В рамках тестового не делал.
- Чистка опубликованных записей outbox по окну ретенции и обработчик разбора DLQ.
