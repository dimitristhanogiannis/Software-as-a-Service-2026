# BACKEND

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

## Owns

- `microservice02-identity/backend/database/identity-db/init.sql`
