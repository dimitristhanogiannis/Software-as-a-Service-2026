# BACKEND

## Orchestrator

Public entry point and orchestration layer for the client UI.

## Responsibilities

- route incoming requests στα downstream services
- enforce authentication and authorization
- request correlation id και rate limiting
- uniform error format προς clients
- compose backend calls for client-facing workflows

## Main Routes

- `GET /api/v1/points`
- `GET /api/v1/points/{pointId}`
- `POST /api/v1/reservations`
- `POST /api/v1/providers/register`
- `GET /api/v1/analytics/providers/{providerId}`
- `GET /api/v1/analytics/global`
- `GET /api/v1/invoices/providers/{providerId}`

Provider registration creates the Identity provider account, verifies/registers
the CPI provider config, and forwards the real provider ID/name to Search,
Reservation, and Analytics. The request includes an `apiType` selecting one of
the three supported provider API structures and a `brandColor` used by the
frontend map.

## Analytics Events

Search, click, and successful reservation events are published to the durable
RabbitMQ `analytics.events` queue. RabbitMQ confirms each publish before the
orchestrator considers it accepted. Analytics reads, invoice operations, and
provider registration continue to use synchronous HTTP.
