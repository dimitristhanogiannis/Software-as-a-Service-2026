# BACKEND

## Charging Point Search

Orchestrator-driven stateless service for filtering charging points.
The service does not call the Charging Points Interface directly and does not
own a database. The orchestrator gets normalized `UnifiedPoint` data from CPI
and sends the points plus search filters here.

## Responsibilities

- accept point snapshots from the orchestrator in the search request body
- filter charging points by provider, status, capacity and geo filters
- avoid direct calls to CPI, Analytics or other microservices

## API

```http
GET /api/v1/health
GET /api/v1/providers
POST /api/v1/providers/register
POST /api/v1/points/search
```

The orchestrator is expected to call CPI, then send the returned
`UnifiedPoint` list here with `POST /api/v1/points/search`.
Provider names are accepted dynamically from the supplied points and from the
orchestrator's provider registration call.
