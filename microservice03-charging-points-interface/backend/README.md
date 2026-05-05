# BACKEND

## Charging Points Interface

Integration backend for provider charging-point APIs and their stored endpoint metadata.
It exposes the internal unified saasPlug charging-points API and adapts
redPlug, greenPlug and bluePlug responses into one response shape.

## Responsibilities

- call redPlug, greenPlug and bluePlug with the team API key
- normalize provider-specific point schemas into `UnifiedPoint`
- route reservation requests to the provider owning the selected point
- generate unified IDs in the form `{provider}-{originalId}`
- expose a single internal API for Search and Reservation

## Data

- provider API base URLs from `provider_config`
- active provider flags and auth type from `provider_config`
- team API key from `SOFTLAB_API_KEY`, with optional per-provider override in `provider_config.api_key`
- normalized point cache in `cached_point`

## Owns

- `microservice03-charging-points-interface/backend/database/charging-points-interface-db/init.sql`

## Runtime

The service is implemented in `app.py` using Python's standard library.
It listens on port `8080` inside Docker and is exposed on host port `8083`
for local testing.

```bash
cd setup/database
docker compose up -d charging-points-interface-backend
```

## Internal API

```http
GET /api/v1/health
GET /api/v1/providers
GET /api/v1/points
GET /api/v1/points?provider=redPlug
GET /api/v1/points?status=AVAILABLE
GET /api/v1/points/{saasPlugId}
POST /api/v1/points/{saasPlugId}/reserve
```

Reservation request body:

```json
{
  "durationMinutes": 60
}
```

Local host URL:

```text
http://localhost:8083/api/v1
```

Docker network URLs:

```text
http://charging-points-interface-backend:8080/api/v1
http://internal-charging-interface:8080/api/v1
```

## Interface DB Usage

The service reads active provider connection data from:

```text
provider_config
```

It writes normalized charging-point snapshots to:

```text
cached_point
```

If the database is unavailable during local direct execution, the service
falls back to the provider URLs from environment variables. In Docker
Compose, the service waits for `charging-points-interface-db` before
starting.

Cache reads use `CACHE_TTL_SECONDS` / `CPI_CACHE_TTL_SECONDS` from Compose.
The default is 60 seconds. Provider APIs remain authoritative; the cache is
only a short-lived optimization and observability table.
