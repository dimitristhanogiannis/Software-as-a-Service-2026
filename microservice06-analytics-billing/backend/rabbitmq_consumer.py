import json
import os
import threading
import time

import pika
from pydantic import ValidationError

import schemas
import services
from database import SessionLocal


RABBITMQ_URL = os.getenv("RABBITMQ_URL", "amqp://saasplug:saasplug@rabbitmq:5672/%2F")
ANALYTICS_EXCHANGE = os.getenv("ANALYTICS_EVENTS_EXCHANGE", "analytics.events")
ANALYTICS_QUEUE = os.getenv("ANALYTICS_EVENTS_QUEUE", "analytics.events")
ANALYTICS_ROUTING_KEY = os.getenv("ANALYTICS_EVENTS_ROUTING_KEY", "analytics.event")
MAX_RETRIES = int(os.getenv("ANALYTICS_EVENTS_MAX_RETRIES", "5"))
RETRY_DELAY_MS = int(os.getenv("ANALYTICS_EVENTS_RETRY_DELAY_MS", "5000"))

_stop_event = threading.Event()
_consumer_thread: threading.Thread | None = None


def _declare_topology(channel: pika.adapters.blocking_connection.BlockingChannel) -> None:
    channel.exchange_declare(exchange=ANALYTICS_EXCHANGE, exchange_type="direct", durable=True)
    channel.queue_declare(queue=f"{ANALYTICS_QUEUE}.dead", durable=True)
    channel.queue_declare(
        queue=f"{ANALYTICS_QUEUE}.retry",
        durable=True,
        arguments={
            "x-message-ttl": RETRY_DELAY_MS,
            "x-dead-letter-exchange": ANALYTICS_EXCHANGE,
            "x-dead-letter-routing-key": ANALYTICS_ROUTING_KEY,
        },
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
    channel.queue_bind(
        queue=f"{ANALYTICS_QUEUE}.retry",
        exchange=ANALYTICS_EXCHANGE,
        routing_key=f"{ANALYTICS_ROUTING_KEY}.retry",
    )


def _retry_or_dead_letter(channel, method, properties, body: bytes, exc: Exception) -> None:
    headers = dict(properties.headers or {})
    retry_count = int(headers.get("x-retry-count", 0))
    if retry_count >= MAX_RETRIES:
        print(f"[analytics-billing] Dead-lettering analytics event after retries: {exc}")
        channel.basic_reject(delivery_tag=method.delivery_tag, requeue=False)
        return

    headers["x-retry-count"] = retry_count + 1
    try:
        channel.basic_publish(
            exchange=ANALYTICS_EXCHANGE,
            routing_key=f"{ANALYTICS_ROUTING_KEY}.retry",
            body=body,
            mandatory=True,
            properties=pika.BasicProperties(
                content_type="application/json",
                delivery_mode=pika.DeliveryMode.Persistent,
                type="analytics.event",
                headers=headers,
            ),
        )
    except Exception as publish_exc:
        print(f"[analytics-billing] Could not schedule analytics retry: {publish_exc}")
        channel.basic_nack(delivery_tag=method.delivery_tag, requeue=True)
    else:
        print(
            f"[analytics-billing] Scheduled analytics retry "
            f"{retry_count + 1}/{MAX_RETRIES}: {exc}"
        )
        channel.basic_ack(delivery_tag=method.delivery_tag)


def _handle_message(channel, method, properties, body: bytes) -> None:
    db = SessionLocal()
    try:
        event = schemas.EventCreate.model_validate_json(body)
        services.process_event(db, event)
    except (ValidationError, json.JSONDecodeError) as exc:
        db.rollback()
        print(f"[analytics-billing] Dead-lettering invalid analytics event: {exc}")
        channel.basic_reject(delivery_tag=method.delivery_tag, requeue=False)
    except Exception as exc:
        db.rollback()
        _retry_or_dead_letter(channel, method, properties, body, exc)
    else:
        channel.basic_ack(delivery_tag=method.delivery_tag)
    finally:
        db.close()


def _consume_forever() -> None:
    while not _stop_event.is_set():
        connection = None
        try:
            connection = pika.BlockingConnection(pika.URLParameters(RABBITMQ_URL))
            channel = connection.channel()
            _declare_topology(channel)
            channel.confirm_delivery()
            channel.basic_qos(prefetch_count=10)
            channel.basic_consume(queue=ANALYTICS_QUEUE, on_message_callback=_handle_message)
            print(f"[analytics-billing] Consuming RabbitMQ queue {ANALYTICS_QUEUE}")

            while not _stop_event.is_set():
                connection.process_data_events(time_limit=1)
        except Exception as exc:
            if not _stop_event.is_set():
                print(f"[analytics-billing] RabbitMQ unavailable; reconnecting: {exc}")
                time.sleep(5)
        finally:
            if connection is not None and connection.is_open:
                connection.close()


def start_consumer() -> None:
    global _consumer_thread
    if _consumer_thread is not None and _consumer_thread.is_alive():
        return
    _stop_event.clear()
    _consumer_thread = threading.Thread(
        target=_consume_forever,
        name="analytics-rabbitmq-consumer",
        daemon=True,
    )
    _consumer_thread.start()


def stop_consumer() -> None:
    _stop_event.set()
