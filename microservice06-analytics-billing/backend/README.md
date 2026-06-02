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

## Reads

- analytics events
- reservation/billing events from other backends

## Owns

- `microservice06-analytics-billing/backend/database/analytics-billing-db/init.sql`
