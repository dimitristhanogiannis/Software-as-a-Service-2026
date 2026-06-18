# saasPlug — Database Setup (PostgreSQL + Docker)

This folder contains separate Compose runtimes for the saasPlug backend and
frontend. `docker-compose.yml` defines **6 backend containers**, RabbitMQ, and
**4 isolated database containers**. `docker-compose.frontend.yml` defines the
standalone frontend.

The **Orchestrator**, **Identity**, **Charging Points Interface**,
**Search Points** and **Reservation** backends build from their respective
Dockerfiles and run as real Python services. Search Points is stateless and
has no database container.

Reservation history is persisted only after a provider reservation attempt.
The reservation backend does not cancel, complete, expire, or reset rows
locally because the provider contracts do not expose matching lifecycle
operations. Charging-point status and reservation expiry remain owned by the
external provider APIs.

## Layout

```
saas26-26/
├── setup/
│   ├── docker-compose.yml
│   ├── docker-compose.frontend.yml
│   ├── .env.example
│   └── .env          local-only, not committed
├── microservice01-orchestrator/backend
├── microservice02-identity/backend/database/identity-db/init.sql
├── microservice03-charging-points-interface/backend/database/charging-points-interface-db/init.sql
├── microservice05-reservation/backend/database/reservation-db/init.sql
└── microservice06-analytics-billing/backend/database/analytics-billing-db/init.sql
```

## Run locally

Create the local env file if it does not exist:

```bash
cd setup
cp .env.example .env
```

Then edit `.env`:

- Replace `SOFTLAB_API_KEY=sk_saas_replace_me` with the team API key from the email.
- Optionally change `JWT_SECRET` (shared by Orchestrator and Identity for JWT signing).

```bash
# Backend, databases, and RabbitMQ
docker compose up -d --build

# Frontend
docker compose -f docker-compose.frontend.yml up -d --build

docker compose ps
docker compose -f docker-compose.frontend.yml ps
```

The two Compose files are intentionally independent. This mirrors production,
where the backend and frontend normally run on different servers.

The web UI is available at **http://localhost:8081** once the stack is up.

## How the frontend/backend addresses work

The browser loads the UI from the frontend server and sends API requests
directly to the backend Orchestrator.

| Variable | Meaning |
|----------|---------|
| `VITE_ORCHESTRATOR_URL` | Public URL of the backend, used by the frontend |
| `CORS_ALLOW_ORIGINS` | Frontend URL that the backend allows |
| `FRONTEND_PORT` | Port exposed by the frontend server |

`VITE_ORCHESTRATOR_URL` travels from `.env` to Compose, then to Dockerfile
`ARG`/`ENV`, and finally into the Vite build. Because it is embedded in the
generated JavaScript, changing it requires rebuilding the frontend.

## Deploy on separate servers

Assume:

```text
Backend:  http://backend.example.com:8080
Frontend: http://frontend.example.com:8081
```

On the backend server, set:

```env
CORS_ALLOW_ORIGINS=http://frontend.example.com:8081
```

```bash
docker compose up -d --build
```

On the frontend server, set:

```env
VITE_ORCHESTRATOR_URL=http://backend.example.com:8080
FRONTEND_PORT=8081
```

```bash
docker compose -f docker-compose.frontend.yml up -d --build
```

Use addresses that users' browsers can reach. Do not use Docker service names
such as `orchestrator-backend`, because they work only inside Docker.

## When to use `--build`

Use `--build` after code, dependency, Dockerfile, or frontend URL changes:

```bash
docker compose up -d --build
docker compose -f docker-compose.frontend.yml up -d --build
```

Without it, Compose can reuse an existing image. For a simple restart without
code or configuration changes, `docker compose up -d` is sufficient.

If the CPI database volume already existed before the `provider_config` and
`cached_point` schema was added, or before `provider_config.api_type` was
added, apply the current schema once:

```bash
docker compose exec -T charging-points-interface-db \
  psql -U cpi_user -d charging_points_interface_db \
  -f /docker-entrypoint-initdb.d/init.sql
```

Provider rows are no longer seeded into any database. To test provider
registration from a clean state, recreate the DB volumes or delete old
development provider rows left by an earlier stack.

## Host ports (for debugging from the host machine)

Frontend (from `docker-compose.frontend.yml`):

| Service | Container name | Host port |
|---------|----------------|-----------|
| React Web UI | saasplug-frontend | **8081** |

Backend host ports:

| Backend | Container name | Host port |
|---------|----------------|-----------|
| Orchestrator | saasplug-orchestrator-backend | 8080 |
| Identity | saasplug-identity-backend | 8082 |
| Charging Points Interface | saasplug-cpi-backend | 8083 |
| Search Points | saasplug-search-backend | 8084 |
| Reservation | saasplug-reservation-backend | 8085 |
| Analytics & Billing | saasplug-analytics-billing-backend | 8086 |
| RabbitMQ AMQP | saasplug-rabbitmq | 5672 |
| RabbitMQ management UI | saasplug-rabbitmq | 15672 |

Database host ports:

| Microservice DB              | Container name              | Host port |
|------------------------------|-----------------------------|-----------|
| Identity                     | saasplug-identity-db        | 5433      |
| Charging Points Interface    | saasplug-cpi-db             | 5434      |
| Reservation                  | saasplug-reservation-db     | 5436      |
| Analytics & Billing          | saasplug-analytics-db       | 5437      |

Inside the `saasplug-net` docker network every DB listens on the
**standard PostgreSQL port 5432**, exactly as drawn in your deployment
diagram (TCP 5432).

## Connect with psql (from host)

```bash
psql -h localhost -p 5433 -U identity_user -d identity_db
psql -h localhost -p 5434 -U cpi_user      -d charging_points_interface_db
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
rabbitmq
```

RabbitMQ transports durable analytics events from the orchestrator to
Analytics & Billing. Its management UI is available at
`http://localhost:15672` using `RABBITMQ_USER` and `RABBITMQ_PASSWORD` from
`.env`.

Database service names inside `saasplug-net`:

```text
identity-db
charging-points-interface-db
reservation-db
analytics-billing-db
```

## Reset a single database

```bash
docker compose down -v                # wipe ALL data (all 4 DB volumes)
docker compose rm -sfv identity-db    # wipe only the identity DB
docker volume rm database_identity_db_data
docker compose up -d identity-db
```
