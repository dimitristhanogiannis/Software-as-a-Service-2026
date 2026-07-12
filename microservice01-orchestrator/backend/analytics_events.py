import json
import os
import time
from typing import Any
from uuid import uuid4

import pika


RABBITMQ_URL = os.getenv("RABBITMQ_URL", "amqp://saasplug:saasplug@rabbitmq:5672/%2F")
ANALYTICS_EXCHANGE = os.getenv("ANALYTICS_EVENTS_EXCHANGE", "analytics.events")
ANALYTICS_QUEUE = os.getenv("ANALYTICS_EVENTS_QUEUE", "analytics.events")
ANALYTICS_ROUTING_KEY = os.getenv("ANALYTICS_EVENTS_ROUTING_KEY", "analytics.event")
PUBLISH_ATTEMPTS = int(os.getenv("RABBITMQ_PUBLISH_ATTEMPTS", "3"))


def _declare_topology(channel: pika.adapters.blocking_connection.BlockingChannel) -> None:
    channel.exchange_declare(exchange=ANALYTICS_EXCHANGE, exchange_type="direct", durable=True)
    channel.queue_declare(
        queue=f"{ANALYTICS_QUEUE}.dead",
        durable=True,
    )
    channel.queue_declare(
        queue=ANALYTICS_QUEUE,
        durable=True,
        arguments={
            "x-dead-letter-exchange": ANALYTICS_EXCHANGE,
            "x-dead-letter-routing-key": f"{ANALYTICS_ROUTING_KEY}.dead",
        },
    )
    channel.queue_bind(
        queue=ANALYTICS_QUEUE,
        exchange=ANALYTICS_EXCHANGE,
        routing_key=ANALYTICS_ROUTING_KEY,
    )
    channel.queue_bind(
        queue=f"{ANALYTICS_QUEUE}.dead",
        exchange=ANALYTICS_EXCHANGE,
        routing_key=f"{ANALYTICS_ROUTING_KEY}.dead",
    )


def publish_analytics_event(event: dict[str, Any]) -> None:
    """Publish a persistent analytics event and wait for broker confirmation."""
    if not event.get("eventKey"):
        event["eventKey"] = f"{str(event.get('eventType', 'event')).lower()}:{uuid4()}"
    body = json.dumps(event, separators=(",", ":")).encode("utf-8")
    last_error: Exception | None = None

    for attempt in range(1, PUBLISH_ATTEMPTS + 1):
        connection = None
        try:
            connection = pika.BlockingConnection(pika.URLParameters(RABBITMQ_URL))
            channel = connection.channel()
            _declare_topology(channel)
            channel.confirm_delivery()
            channel.basic_publish(
                exchange=ANALYTICS_EXCHANGE,
                routing_key=ANALYTICS_ROUTING_KEY,
                body=body,
                mandatory=True,
                properties=pika.BasicProperties(
                    content_type="application/json",
                    delivery_mode=pika.DeliveryMode.Persistent,
                    type="analytics.event",
                ),
            )
            return
        except Exception as exc:
            last_error = exc
            if attempt < PUBLISH_ATTEMPTS:
                time.sleep(attempt)
        finally:
            if connection is not None and connection.is_open:
                try:
                    connection.close()
                except Exception:
                    pass

    raise RuntimeError(
        f"RabbitMQ did not confirm analytics event after {PUBLISH_ATTEMPTS} attempts"
    ) from last_error
