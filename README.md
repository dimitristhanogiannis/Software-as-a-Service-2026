# saasPlug

Aggregation platform για σημεία φόρτισης EV τρίτων παρόχων — project `saas26-26`.

## Team

- Ομάδα: `saas26-26`
- Domain: aggregation platform για σημεία φόρτισης EV τρίτων παρόχων

## Scope

Το `saasPlug` εξυπηρετεί τρεις βασικούς ρόλους:

- `EV user`: αναζήτηση σημείων φόρτισης, φίλτρα, προβολή κατάστασης, αίτημα κράτησης
- `Charging points provider`: εγγραφή στο σύστημα, analytics για τα δικά του σημεία, εξαγωγή logs, τιμολόγηση και πληρωμή
- `saasPlug operator`: καθολικά analytics και εποπτεία όλων των παρόχων

## Αρχιτεκτονική

Η υλοποίηση ακολουθεί το deployment/component diagram με σταθερούς
`microserviceXX-name` φακέλους στο root. Ο κώδικας κάθε service μπαίνει
στο υποφάκελο `backend/`.

| # | Service | Τεχνολογία | Περιγραφή |
|---|---------|-----------|-----------|
| 01 | `microservice01-orchestrator` | FastAPI (Python) | Public API gateway — δρομολογεί σε όλα τα downstream services |
| 02 | `microservice02-identity` | FastAPI + PostgreSQL | Χρήστες, πάροχοι, operators, JWT auth |
| 03 | `microservice03-charging-points-interface` | FastAPI + PostgreSQL | Adapter για registered provider APIs τύπου 1/2/3, cache normalized points |
| 04 | `microservice04-search-points` | FastAPI (stateless) | Φιλτράρισμα σημείων (provider, status, bbox, radius, minCap) |
| 05 | `microservice05-reservation` | FastAPI + PostgreSQL | Persistence κρατήσεων, expiry sweeper |
| 06 | `microservice06-analytics-billing` | FastAPI + SQLAlchemy + PostgreSQL | Events, analytics, τιμολόγια |
| — | `front-end` | React + Vite + Leaflet | Web UI — χάρτης, login, κρατήσεις, analytics, invoices |

## Δομή Φακέλων

```text
saas26-26/
  architecture/             # component/deployment/database diagrams, OpenAPI specs
  front-end/                # React/Vite web application
  setup/                    # Separate backend and frontend Docker Compose runtimes
  microserviceXX-name/
    backend/                # backend implementation and owned DB init scripts
  testing/                  # e2e smoke tests
  ai-log/                   # AI tool usage logs
```

## Κύριες Σχεδιαστικές Αποφάσεις

- 5 business microservices + 1 orchestrator + 1 frontend.
- Database-per-service: κάθε stateful service έχει δικό της PostgreSQL container.
- Οι πάροχοι δεν μιλούν απευθείας με το core — όλες οι κλήσεις περνούν από τον CPI adapter.
- Τα analytics παράγονται από append-only events, όχι από ad hoc queries στα operational tables.
- Το Search Points service είναι stateless — δεν έχει DB, δέχεται points από τον orchestrator.

## Local Runtime

### Προαπαιτούμενα

- Docker Desktop
- Αντίγραφο του `setup/.env` με το πραγματικό `SOFTLAB_API_KEY` (δίνεται από το NTUA softlab)

### Εκκίνηση

```bash
cd setup
cp .env.example .env        # και βάλε το SOFTLAB_API_KEY
docker compose up -d --build
docker compose -f docker-compose.frontend.yml up -d --build
```

Το πρώτο command σηκώνει backends, databases και RabbitMQ. Το δεύτερο σηκώνει
το ανεξάρτητο frontend.

Για αναλυτική εξήγηση των `VITE_ORCHESTRATOR_URL`,
`CORS_ALLOW_ORIGINS`, `FRONTEND_PORT` και Docker `ARG`/`ENV`, δες το
[`setup/README.md`](setup/README.md#how-the-frontendbackend-addresses-work).

### Services & Ports

| Container | Περιγραφή | Host Port |
|-----------|-----------|-----------|
| `saasplug-frontend` | React web UI | **8081** |
| `saasplug-orchestrator-backend` | Public API gateway | **8080** |
| `saasplug-identity-backend` | Identity service | 8082 |
| `saasplug-cpi-backend` | Charging Points Interface | 8083 |
| `saasplug-search-backend` | Search Points | 8084 |
| `saasplug-reservation-backend` | Reservation service | 8085 |
| `saasplug-analytics-billing-backend` | Analytics & Billing | 8086 |
| `saasplug-identity-db` | PostgreSQL (identity) | 5433 |
| `saasplug-cpi-db` | PostgreSQL (CPI) | 5434 |
| `saasplug-reservation-db` | PostgreSQL (reservations) | 5436 |
| `saasplug-analytics-db` | PostgreSQL (analytics) | 5437 |

Άνοιξε το UI στο **http://localhost:8081**.

### Development seed accounts

| Username | Password | Role |
|----------|----------|------|
| `evuser1` | `evuser123` | ev_user |
| `evuser2` | `evuser456` | ev_user |
| `admin` | `admin123` | operator |

Provider accounts are not seeded. Use the web UI sign-up flow, choose a map
color, and select one of the three provider API structures (`Type 1`, `Type 2`,
or `Type 3`) during registration.

### E2E Smoke Tests

```bash
cd setup && docker compose up -d --build
docker compose -f docker-compose.frontend.yml up -d --build
cd .. && python testing/e2e_smoke.py
```

## Σημείωση για ξεχωριστή DB στα Analytics

Η `analytics-billing-db` χρησιμοποιείται μόνο για `append-only events`, analytics snapshots και invoice summaries.

Δεν είναι η authoritative πηγή για: reservations, invoices και provider registration — αυτά μένουν στα transactional schemas των αντίστοιχων services.
