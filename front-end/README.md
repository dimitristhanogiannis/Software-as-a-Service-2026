# saasPlug Frontend

React client for the saasPlug microservice architecture. The browser talks only
to `microservice01-orchestrator`; it never calls Identity, CPI, Search,
Reservation, or Analytics directly.

## What It Covers

- Login for EV users, providers, and operators through `POST /api/v1/auth/login`.
- Sign-up for EV users and providers. Provider sign-up asks for provider name,
  map color, API base URL, API key, auth type, and one of the three supported
  provider API structures.
- Role-aware session state using the orchestrator token response. Sessions are
  kept in React state only, so reopening the app starts from the sign-in page.
- Charging-point map and list loaded from `GET /api/v1/points`.
- Frontend search filters:
  - `provider`
  - `status`
  - `minCap`
  - `radiusKm` using the browser's current location as hidden `lat` and `lon`
- Point details through `GET /api/v1/points/{saasPlugId}`.
- EV-user reservations through authenticated `POST /api/v1/reservations`, using
  the hold duration selected in the UI.
- EV-user active reservations are shown read-only with a countdown based on the
  requested duration. Expired entries remain on the Reservations page.
- Separate Reservations page through authenticated `GET /api/v1/reservations`.
  EV users see their own reservations, providers see reservations for their
  provider, and operators/admins see all reservations.
- Role-scoped Reservations dashboard with totals, status split, provider
  distribution where relevant, and reservations-per-day chart.
- Provider/operator analytics shortcuts through orchestrator analytics routes.
- Operator app status panel with service health, provider API health, and point
  status totals.
- Separate Analytics page for provider/operator analytics.

## Structure

```text
front-end/
  index.html
  package.json
  vite.config.js
  Dockerfile
  src/
    App.jsx
    main.jsx
    styles.css
```

The old static ChargePilot files were replaced because their API paths did not
match this backend.

## Run Locally

Το frontend είναι πλέον μέρος του `docker compose` stack. Ένα μόνο command
σηκώνει τα πάντα (frontend + backends + databases):

```bash
cd setup
docker compose up -d
```

Άνοιξε **http://localhost:8081**.

Αν θέλεις να τρέξεις το frontend σε dev mode (hot-reload) αντί μέσω Docker:

```bash
cd front-end
npm install
npm run dev
```

Και άνοιξε `http://localhost:5173`.

### Development accounts

| Role | Username | Password |
|------|----------|----------|
| EV user | `evuser1` | `evuser123` |
| EV user | `evuser2` | `evuser456` |
| Operator/admin | `admin` | `admin123` |

Provider accounts are created through the sign-up form, not seeded in the
databases.

## Docker (standalone)

Δεν χρειάζεται πλέον standalone — το `docker compose up -d` στο `setup/`
χτίζει και σηκώνει αυτόματα τον `saasplug-frontend` container στο port 8081.

Αν θέλεις standalone για testing:

```bash
docker build -t saasplug-frontend front-end
docker run --rm -p 8081:80 saasplug-frontend
```

The orchestrator includes CORS defaults for local/private-network frontend
origins on any port, so Vite can use `5173`, `5174`, or another free local port.
For production, set `CORS_ALLOW_ORIGINS` or `CORS_ALLOW_ORIGIN_REGEX` on the
orchestrator container to the exact deployed frontend origins.
