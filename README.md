# saasPlug

Προτεινόμενο scaffold για το project `saas26-26-1`, στημένο με τη λογική του `softeng25-35`, αλλά προσαρμοσμένο στις απαιτήσεις του νέου σεναρίου `saasPlug`.

## Team

- Ομάδα: `saas26-26-1`
- Domain: aggregation platform για σημεία φόρτισης EV τρίτων παρόχων

## Scope

Το `saasPlug` εξυπηρετεί τρεις βασικούς ρόλους:

- `EV user`: αναζήτηση σημείων φόρτισης, φίλτρα, προβολή κατάστασης, αίτημα κράτησης
- `Charging points provider`: εγγραφή στο σύστημα, analytics για τα δικά του σημεία, εξαγωγή logs, τιμολόγηση και πληρωμή
- `saasPlug operator`: καθολικά analytics και εποπτεία όλων των παρόχων

## Προτεινόμενη Αρχιτεκτονική

Η υλοποίηση ακολουθεί το deployment/component diagram με σταθερούς
`microserviceXX-name` φακέλους στο root. Ο κώδικας κάθε service μπαίνει
στο υποφάκελο `backend/`, ώστε αργότερα να μπορούν να προστεθούν sibling
φάκελοι όπως `frontend/`, `tests/` ή `docs/`.

Backend components:

1. `microservice01-orchestrator/backend`: entry point/orchestration layer for the client UI
2. `microservice02-identity/backend`: users, providers, operators, authentication data
3. `microservice03-charging-points-interface/backend`: integration metadata for redPlug, greenPlug and bluePlug APIs
4. `microservice04-search-points/backend`: charging point search/read model
5. `microservice05-reservation/backend`: reservation requests and reservation status
6. `microservice06-analytics-billing/backend`: analytics events, usage summaries and provider invoices

## Δομή Φακέλων

```text
saas26-26-1/
  architecture/             # component/deployment/database diagrams
  cli-client/               # CLI scope και smoke-test flow
  setup/
    database/               # Docker Compose runtime for DB containers
  documentation/            # OpenAPI outline και παραδοχές
  front-end/                # portals/web app scope
  microserviceXX-name/
    backend/                # backend implementation and owned DB init scripts
```

## Κύριες Σχεδιαστικές Αποφάσεις

- Κρατάμε 5 business microservices και ένα orchestrator.
- Κρατάμε database-per-backend για τα κύρια backend containers.
- Κάθε DB έχει δικό της PostgreSQL container και δικό της schema init file κάτω από το owning backend.
- Οι πάροχοι δεν μιλούν απευθείας με το core. Μπαίνουν μέσω provider-specific adapters.
- Τα analytics παράγονται από τα logs και από billing snapshots, όχι από ad hoc queries πάνω στα operational tables.

## Παραδοτέα που προστέθηκαν

- `setup/database/docker-compose.yml` για backend + database runtime scaffold
- Database schema ανά backend service
- UML class diagram για τη βάση
- Component diagram για τα services
- OpenAPI outline για τα βασικά endpoints
- Αναλυτική περιγραφή ρόλου για κάθε named backend

## Local Runtime Skeleton

Για να σηκωθούν οι backend placeholder containers και οι πέντε βάσεις:

```bash
cd setup/database
docker compose up -d
```

Services:

- `orchestrator-backend`: public backend entry point
- `identity-backend`: placeholder container for identity service code
- `charging-points-interface-backend`: placeholder container for provider API integration code
- `search-points-backend`: placeholder container for search service code
- `reservation-backend`: placeholder container for reservation service code
- `analytics-billing-backend`: placeholder container for analytics and billing service code
- `identity-db`: PostgreSQL για identity/users/providers/operators
- `charging-points-interface-db`: PostgreSQL για provider API metadata
- `search-points-db`: PostgreSQL για search/read model data
- `reservation-db`: PostgreSQL για reservations
- `analytics-billing-db`: PostgreSQL για analytics events and billing

## Σημείωση για ξεχωριστή DB στα Logs

Ναι, θεωρείται σωστή επιλογή, αρκεί να χρησιμοποιηθεί για `append-only events`, analytics και exports.

Δεν πρέπει να είναι η authoritative βάση για:

- reservations
- invoices
- payments
- provider registration

Αυτά πρέπει να μένουν στο `core` transactional schema.
