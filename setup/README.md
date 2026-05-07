# saasPlug — Database Setup (PostgreSQL + Docker)

This folder contains the Compose runtime for the saasPlug backend
topology. It defines **6 backend containers** and **5 isolated database
containers**.

The **Orchestrator**, **Identity** and **Charging Points Interface** backends
build from their respective Dockerfiles and run as real FastAPI / Python
services. The remaining backends (Search Points, Reservation, Analytics &
Billing) are still lightweight Alpine placeholders that join the Docker
network and depend on their databases. Replace each placeholder
`image: alpine:3.20` with a `build:` block once that backend is implemented.

## Layout

```
saas26-26/
├── setup/
│   ├── docker-compose.yml
│   ├── .env.example
│   └── .env          local-only, not committed
├── microservice01-orchestrator/backend
├── microservice02-identity/backend/database/identity-db/init.sql
├── microservice03-charging-points-interface/backend/database/charging-points-interface-db/init.sql
├── microservice04-search-points/backend/database/search-points-db/init.sql
├── microservice05-reservation/backend/database/reservation-db/init.sql
└── microservice06-analytics-billing/backend/database/analytics-billing-db/init.sql
```

## Run everything

Create the local env file if it does not exist:

```bash
cd setup
cp .env.example .env
```

Then edit `.env`:

- Replace `SOFTLAB_API_KEY=sk_saas_replace_me` with the team API key from the email.
- Optionally change `JWT_SECRET` (shared by Orchestrator and Identity for JWT signing).

```bash
docker compose up -d
docker compose ps
```

If the CPI database volume already existed before the `provider_config` and
`cached_point` schema was added, apply the current schema once:

```bash
docker compose exec -T charging-points-interface-db \
  psql -U cpi_user -d charging_points_interface_db \
  -f /docker-entrypoint-initdb.d/init.sql
```

## Host ports (for debugging from the host machine)

Backend host ports:

| Backend | Container name | Host port |
|---------|----------------|-----------|
| Orchestrator | saasplug-orchestrator-backend | 8080 |
| Identity | saasplug-identity-backend | 8082 |
| Charging Points Interface | saasplug-cpi-backend | 8083 |

Database host ports:

| Microservice DB              | Container name              | Host port |
|------------------------------|-----------------------------|-----------|
| Identity                     | saasplug-identity-db        | 5433      |
| Charging Points Interface    | saasplug-cpi-db             | 5434      |
| Search Points                | saasplug-search-db          | 5435      |
| Reservation                  | saasplug-reservation-db     | 5436      |
| Analytics & Billing          | saasplug-analytics-db       | 5437      |

Inside the `saasplug-net` docker network every DB listens on the
**standard PostgreSQL port 5432**, exactly as drawn in your deployment
diagram (TCP 5432).

## Connect with psql (from host)

```bash
psql -h localhost -p 5433 -U identity_user -d identity_db
psql -h localhost -p 5434 -U cpi_user      -d charging_points_interface_db
psql -h localhost -p 5435 -U search_user   -d search_points_db
psql -h localhost -p 5436 -U reservation_user -d reservation_db
psql -h localhost -p 5437 -U analytics_user -d analytics_billing_db
```

## Connection strings for the backends

See `.env`. Each backend container should read only its own URL. This
keeps the database-per-backend rule from the deployment diagram explicit:
the service talks to its own DB container on TCP 5432 inside
`saasplug-net`.

Backend service names inside `saasplug-net`:

```text
orchestrator-backend
identity-backend
charging-points-interface-backend
search-points-backend
reservation-backend
analytics-billing-backend
```

Database service names inside `saasplug-net`:

```text
identity-db
charging-points-interface-db
search-points-db
reservation-db
analytics-billing-db
```

## Reset a single database

```bash
docker compose down -v                # wipe ALL data (all 5 volumes)
docker compose rm -sfv identity-db    # wipe only the identity DB
docker volume rm database_identity_db_data
docker compose up -d identity-db
```
