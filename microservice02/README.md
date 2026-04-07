# MICROSERVICE

## Identity and Access

Υπηρεσία χρηστών, ρόλων και access control.

## Responsibilities

- login και token issuing
- role mapping για `EV_USER`, `PROVIDER_ADMIN`, `OPERATOR`
- authorization policies για provider-scoped και operator-scoped endpoints
- password reset και audit hooks

## Data

- `users`
- role claims

## Depends On

- `database/core/init.sql`
