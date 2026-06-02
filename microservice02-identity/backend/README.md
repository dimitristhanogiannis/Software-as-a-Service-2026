# BACKEND

## Identity and Access

Υπηρεσία χρηστών, ρόλων και access control.

## Responsibilities

- login και token issuing
- EV user και provider registration
- role mapping για `EV_USER`, `PROVIDER_ADMIN`, `OPERATOR`
- authorization policies για provider-scoped και operator-scoped endpoints
- password reset και audit hooks

## Data

- `users`
- role claims

## Development Accounts

These accounts are seeded by `database/identity-db/init.sql` when the
Identity database volume is created.

| Role | Username | Password | Notes |
|------|----------|----------|-------|
| EV user | `evuser1` | `evuser123` | Example driver account |
| EV user | `evuser2` | `evuser456` | Example driver account |
| Operator/admin | `admin` | `admin123` | Platform administrator |

Provider accounts are intentionally not seeded. Register providers through the
frontend or `POST /api/v1/providers/register`; choose one of the three
supported provider API structures and a `brandColor` map color in the request.

If login fails with `401 Invalid credentials` for these development accounts,
or registration fails with an error like `column "password_hash" of relation
"user" does not exist`, the local PostgreSQL volume was created from an older
schema or old seed data. Apply the current schema/seed data:

```bash
cd setup
docker compose exec -T identity-db \
  psql -U identity_user -d identity_db \
  -f /docker-entrypoint-initdb.d/init.sql
```

If the database is still inconsistent, recreate only the Identity DB volume:

```bash
cd setup
docker compose down
docker volume rm setup_identity_db_data
docker compose up --build -d
```

## Owns

- `microservice02-identity/backend/database/identity-db/init.sql`
