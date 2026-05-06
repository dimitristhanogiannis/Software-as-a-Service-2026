# BACKEND

## Charging Point Catalog and Search

Orchestrator-driven read-model service for searching charging points.
The service does not call the Charging Points Interface directly. The
orchestrator supplies normalized `UnifiedPoint` snapshots through the sync
endpoint, and this service searches only its own database.

## Responsibilities

- accept point snapshots from the orchestrator
- search charging points with provider, status, capacity and geo filters
- expose point details for map clicks from the local read model
- avoid direct calls to CPI, Analytics or other microservices

## Owns

- `microservice04-search-points/backend/database/search-points-db/init.sql`

## API

```http
GET /api/v1/health
GET /api/v1/providers
POST /api/v1/points/sync
GET /api/v1/points
GET /api/v1/points/{saasPlugId}
```

The orchestrator is expected to call CPI, then push the returned
`UnifiedPoint` list here with `POST /api/v1/points/sync`.
