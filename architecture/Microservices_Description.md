# saasPlug Microservices Architecture

The backend architecture consists of **5 business microservices** plus **1
orchestrator**. The orchestrator is the public backend entry point for the
client UI, while the five business microservices own the core domain
capabilities and their databases.

## Repository Mapping

```text
saas26-26/
├── microservice01-orchestrator/
│   └── backend/
├── microservice02-identity/
│   └── backend/
├── microservice03-charging-points-interface/
│   └── backend/
├── microservice04-search-points/
│   └── backend/
├── microservice05-reservation/
│   └── backend/
├── microservice06-analytics-billing/
│   └── backend/
└── setup/
    └── database/
```

Each `microserviceXX-name` folder is a stable service boundary. The
`backend/` subfolder contains the implementation and, when the service owns
a database, its database initialization scripts.

## Component Count

| Type | Count | Components |
|------|-------|------------|
| Orchestrator | 1 | `microservice01-orchestrator` |
| Business microservices | 5 | identity, charging-points-interface, search-points, reservation, analytics-billing |
| Database containers | 5 | one PostgreSQL container per business microservice |
| External provider APIs | 3 | redPlug, greenPlug, bluePlug |

## Backend Components

### 1. Orchestrator

Path: `microservice01-orchestrator/backend`

The orchestrator exposes the public backend API used by the client UI. It
routes client requests to the appropriate downstream microservice and
composes responses for workflows that require multiple backend calls.

Responsibilities:

- expose the client-facing API surface
- route search, reservation, provider, analytics and billing requests
- enforce cross-cutting concerns such as authentication checks, request
  correlation, rate limiting and uniform error responses
- avoid direct database ownership

Main downstream dependencies:

- `microservice02-identity`
- `microservice03-charging-points-interface`
- `microservice04-search-points`
- `microservice05-reservation`
- `microservice06-analytics-billing`

### 2. Identity

Path: `microservice02-identity/backend`

The identity service manages users, providers and operators. It is
responsible for authentication-related data and role information.

Responsibilities:

- manage EV user, provider and operator accounts
- issue and validate login/session data
- maintain roles such as `EV_USER`, `PROVIDER_ADMIN` and `OPERATOR`
- store provider account records needed by the platform

Owned database:

- Init script: `microservice02-identity/backend/database/identity-db/init.sql`
- Container: `identity-db`
- Host debug port: `5433`

### 3. Charging Points Interface

Path: `microservice03-charging-points-interface/backend`

The charging points interface service isolates the platform from
provider-specific APIs. It stores provider endpoint metadata and normalizes
calls to redPlug, greenPlug and bluePlug.

Responsibilities:

- store provider API base URLs and endpoint definitions
- map provider-specific request and response formats
- call external provider APIs for points, details and reservations
- keep the rest of the system independent from provider API differences

Owned database:

- Init script: `microservice03-charging-points-interface/backend/database/charging-points-interface-db/init.sql`
- Container: `charging-points-interface-db`
- Host debug port: `5434`

External dependencies:

- redPlug REST API
- greenPlug REST API
- bluePlug REST API

### 4. Search Points

Path: `microservice04-search-points/backend`

The search points service provides the charging point search and details
read model used by EV users and provider/operator views.

Responsibilities:

- search charging points by provider, location, status and other filters
- expose point details for map and list views
- maintain search/read model data
- emit search and point-view events for analytics

Owned database:

- Init script: `microservice04-search-points/backend/database/search-points-db/init.sql`
- Container: `search-points-db`
- Host debug port: `5435`

### 5. Reservation

Path: `microservice05-reservation/backend`

The reservation service owns the reservation workflow. It validates point
availability, delegates provider-specific calls to the charging points
interface service, and stores reservation outcomes.

Responsibilities:

- accept reservation requests from EV users
- validate the selected charging point
- send reservation commands through the charging points interface service
- persist reservation status and timing data
- publish reservation events for analytics and billing

Owned database:

- Init script: `microservice05-reservation/backend/database/reservation-db/init.sql`
- Container: `reservation-db`
- Host debug port: `5436`

### 6. Analytics and Billing

Path: `microservice06-analytics-billing/backend`

The analytics and billing service tracks platform usage and produces
provider-facing analytics and invoice summaries.

Responsibilities:

- track searches, clicks, reservations and billing-relevant events
- aggregate provider-specific analytics
- expose global operator analytics
- calculate billing summaries and provider invoice snapshots
- track payment status at invoice-summary level

Owned database:

- Init script: `microservice06-analytics-billing/backend/database/analytics-billing-db/init.sql`
- Container: `analytics-billing-db`
- Host debug port: `5437`

## Communication Flow

The expected request flow is:

```text
Client UI
  -> microservice01-orchestrator
      -> microservice02-identity
      -> microservice03-charging-points-interface
      -> microservice04-search-points
      -> microservice05-reservation
      -> microservice06-analytics-billing
```

Provider API calls are isolated behind the charging points interface:

```text
microservice03-charging-points-interface
  -> redPlug REST API
  -> greenPlug REST API
  -> bluePlug REST API
```

Database access follows a database-per-service rule:

```text
microservice02-identity                 -> identity-db
microservice03-charging-points-interface -> charging-points-interface-db
microservice04-search-points            -> search-points-db
microservice05-reservation              -> reservation-db
microservice06-analytics-billing        -> analytics-billing-db
```

No service should directly read or write another service's database. When
data is needed from another bounded context, the service should call that
service's API or consume an event produced by that service.

## Local Runtime Setup

The local runtime setup is kept separate from the service folders:

```text
setup/database/
├── docker-compose.yml
├── .env
└── README.md
```

`setup/database/docker-compose.yml` defines:

- 6 backend containers, one for the orchestrator and one for each business
  microservice
- 5 PostgreSQL containers, one database for each business microservice
- 1 shared Docker network, `saasplug-net`

The backend containers are currently topology placeholders because the
actual backend applications and Dockerfiles have not been implemented yet.
They should later be replaced with real service images or `build:` blocks.
The database containers are functional PostgreSQL services and each one
mounts the `init.sql` file from the backend that owns that database.

Run the local stack:

```bash
cd setup/database
docker compose up -d
```

Inside `saasplug-net`, backend containers use service names for internal
HTTP calls, for example `http://identity-backend:8080`. Database
connections also use service names, for example
`postgresql://identity_user:identity_pass@identity-db:5432/identity_db`.

The orchestrator is exposed on host port `8080` for local testing. Database
host ports `5433` to `5437` are exposed only for local debugging and
database client access from the host machine.

## Architectural Rules

- Keep exactly 5 business microservices plus the orchestrator unless the
  architecture is intentionally revised.
- Keep service implementation under each service's `backend/` directory.
- Keep shared local runtime setup under `setup/`.
- Keep database initialization scripts inside the backend that owns the
  database.
- Do not create direct database coupling between services.
- Keep provider-specific API differences inside
  `microservice03-charging-points-interface`.
- Keep analytics and billing aggregation inside
  `microservice06-analytics-billing`.
