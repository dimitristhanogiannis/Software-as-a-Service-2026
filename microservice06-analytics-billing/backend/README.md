# BACKEND

## Analytics and Billing

Υπηρεσία στατιστικών, billing summaries και provider invoice snapshots.

## Responsibilities

- aggregate clicks, searches και reservations ανά provider
- produce own analytics για provider
- produce global analytics για operator
- support filters ανά provider, period, city και status
- create provider invoice summaries
- register providers forwarded by the orchestrator during onboarding

Analytics events are consumed from the durable RabbitMQ `analytics.events`
queue. A message is acknowledged only after its database transaction commits.
Invalid messages are rejected into `analytics.events.dead`; transient failures
are delayed and retried up to five times before dead-lettering. Event keys make
redelivery idempotent.

## Reads

- analytics events
- reservation/billing events from other backends

## Owns

- `microservice06-analytics-billing/backend/database/analytics-billing-db/init.sql`
