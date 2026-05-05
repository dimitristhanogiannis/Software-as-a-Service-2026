# MICROSERVICE

## API Gateway

Public entry point για web UI και CLI.

## Responsibilities

- route incoming requests στα downstream services
- enforce authentication and authorization
- request correlation id και rate limiting
- uniform error format προς clients

## Main Routes

- `GET /api/v1/points`
- `GET /api/v1/points/{pointId}`
- `POST /api/v1/reservations`
- `POST /api/v1/providers/register`
- `GET /api/v1/analytics/providers/{providerId}`
- `GET /api/v1/analytics/global`
- `GET /api/v1/invoices/providers/{providerId}`
- `POST /api/v1/payments/invoices/{invoiceId}`
- `POST /api/v1/exports/providers/{providerId}/logs`
