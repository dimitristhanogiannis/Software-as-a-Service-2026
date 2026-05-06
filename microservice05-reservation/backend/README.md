# BACKEND

## Reservation Orchestrator

Implements UC02 Reservation. The service validates point availability,
forwards reservation commands through the Charging Points Interface service,
stores the reservation result in its own database, and emits billable
reservation events to Analytics & Billing on a best-effort basis.

## Responsibilities

- validate point availability before sending a reservation command
- call the Charging Points Interface for provider-specific reservation APIs
- persist reservation status, timing and billing fee
- notify Analytics & Billing about successful and failed reservation attempts
- expose reservation status for the EV user flow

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
POST /api/v1/reservations
GET /api/v1/reservations/{reservationId}
GET /api/v1/reservations?userId=1&provider=redPlug&status=reserved
```

Reservation request:

```json
{
  "saasPlugId": "greenPlug-45",
  "userId": 1,
  "durationMinutes": 60
}
```

The service depends on:

- `CHARGING_POINTS_INTERFACE_SERVICE_URL`
- `ANALYTICS_BILLING_SERVICE_URL`
- `DATABASE_URL`
