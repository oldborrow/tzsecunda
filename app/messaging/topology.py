from faststream.rabbit import ExchangeType, RabbitBroker, RabbitExchange, RabbitQueue

PAYMENTS_ROUTING_KEY = "payments.new"
ATTEMPT_HEADER = "x-attempt"
LAST_ERROR_HEADER = "x-last-error"

PAYMENTS_EXCHANGE = RabbitExchange("payments", type=ExchangeType.DIRECT, durable=True)
RETRY_EXCHANGE = RabbitExchange("payments.retry", type=ExchangeType.DIRECT, durable=True)
DEAD_LETTER_EXCHANGE = RabbitExchange("payments.dlx", type=ExchangeType.DIRECT, durable=True)

NEW_PAYMENTS_QUEUE = RabbitQueue(
    "payments.new",
    durable=True,
    routing_key=PAYMENTS_ROUTING_KEY,
    arguments={
        "x-dead-letter-exchange": DEAD_LETTER_EXCHANGE.name,
        "x-dead-letter-routing-key": PAYMENTS_ROUTING_KEY,
    },
)
RETRY_QUEUE = RabbitQueue(
    "payments.new.retry",
    durable=True,
    routing_key=PAYMENTS_ROUTING_KEY,
    arguments={
        "x-dead-letter-exchange": PAYMENTS_EXCHANGE.name,
        "x-dead-letter-routing-key": PAYMENTS_ROUTING_KEY,
    },
)
DEAD_LETTER_QUEUE = RabbitQueue(
    "payments.new.dlq",
    durable=True,
    routing_key=PAYMENTS_ROUTING_KEY,
)

_BINDINGS = (
    (NEW_PAYMENTS_QUEUE, PAYMENTS_EXCHANGE),
    (RETRY_QUEUE, RETRY_EXCHANGE),
    (DEAD_LETTER_QUEUE, DEAD_LETTER_EXCHANGE),
)


async def declare_topology(broker: RabbitBroker) -> None:
    for queue, exchange in _BINDINGS:
        declared_exchange = await broker.declare_exchange(exchange)
        declared_queue = await broker.declare_queue(queue)
        await declared_queue.bind(declared_exchange, routing_key=queue.routing_key)
