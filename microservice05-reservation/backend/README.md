# BACKEND

## Reservation Orchestrator

Orchestrator-driven persistence service for UC02 Reservation. The service
does not call the Charging Points Interface or Analytics & Billing directly.
The orchestrator validates availability, calls CPI to reserve the point, and
then stores the final reservation outcome here.

## Responsibilities

- persist reservation status, timing and billing fee
- expose reservation status for the EV user flow
- allow the orchestrator to update reservation status
- avoid direct service-to-service calls outside the orchestrator

## Owns

- `microservice05-reservation/backend/database/reservation-db/init.sql`

## Runtime

The service is implemented in `main.py` with FastAPI.

```bash
uvicorn main:app --host 0.0.0.0 --port 8080
```

## API

```http
GET /api/v1/health
POST /api/v1/providers/register
POST /api/v1/reservations
GET /api/v1/reservations/{reservationId}
PATCH /api/v1/reservations/{reservationId}
GET /api/v1/reservations?userId=1&provider={providerName}&status=reserved
```

Reservation request:

```json
{
  "saasPlugId": "{providerName}-45",
  "userId": 1,
  "status": "reserved",
  "reservationEndTime": "2026-05-07T12:30:00Z",
  "billingFee": 0.0
}
```

The service depends on:

- `DATABASE_URL`
- `RESERVATION_FEE_EUR` defaults to `0.00` if `billingFee` is omitted
