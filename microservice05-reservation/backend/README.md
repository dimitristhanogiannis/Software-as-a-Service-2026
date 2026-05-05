# BACKEND

## Reservation Orchestrator

Ορχηστρώνει το use case της κράτησης.

## Responsibilities

- validate point availability
- select correct provider adapter
- send reservation request προς provider
- persist reservation result
- create billable event όταν η κράτηση επιβεβαιωθεί
- write reservation attempt στο logs DB

## Reads/Writes

- `reservations`
- `billable_events`

## Owns

- `microservice05-reservation/backend/database/reservation-db/init.sql`
