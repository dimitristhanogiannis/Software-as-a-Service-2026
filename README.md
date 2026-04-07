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

Η λύση σπάει σε 15 λογικά microservices, γιατί το νέο project έχει σαφώς περισσότερες ευθύνες από το προηγούμενο μονολιθικό `ChargePilot`.

1. `microservice01`: API Gateway
2. `microservice02`: Identity and Access
3. `microservice03`: Provider Registry
4. `microservice04`: Charging Point Catalog and Search
5. `microservice05`: Status Ingestion
6. `microservice06`: Reservation Orchestrator
7. `microservice07`: redPlug Adapter
8. `microservice08`: greenPlug Adapter
9. `microservice09`: bluePlug Adapter
10. `microservice10`: Event Log
11. `microservice11`: Analytics and Reporting
12. `microservice12`: Billing and Invoice
13. `microservice13`: Payment Integration
14. `microservice14`: Export and Notification
15. `microservice15`: Operator Backoffice BFF

## Δομή Φακέλων

```text
saas26-26-1/
  architecture/             # component/deployment/database diagrams
  cli-client/               # CLI scope και smoke-test flow
  database/
    core/                   # transactional schema
    logs/                   # append-only logs/event store
  documentation/            # OpenAPI outline και παραδοχές
  front-end/                # portals/web app scope
  microservice01..15/       # responsibilities per service
```

## Κύριες Σχεδιαστικές Αποφάσεις

- Κρατάμε `transactional core DB` για providers, points, reservations, invoices, payments.
- Κρατάμε ξεχωριστό `logs DB` για αναζητήσεις, views, reservation attempts, exports και audit trail.
- Οι πάροχοι δεν μιλούν απευθείας με το core. Μπαίνουν μέσω provider-specific adapters.
- Τα analytics παράγονται από τα logs και από billing snapshots, όχι από ad hoc queries πάνω στα operational tables.

## Παραδοτέα που προστέθηκαν

- `compose.yml` για το database runtime scaffold
- Database schema για `core` και `logs`
- UML class diagram για τη βάση
- Component diagram για τα services
- OpenAPI outline για τα βασικά endpoints
- Αναλυτική περιγραφή ρόλου για κάθε `microserviceXX`

## Local Runtime Skeleton

Για να σηκωθούν οι δύο βάσεις:

```bash
docker compose up -d
```

Services:

- `core-db`: PostgreSQL για transactional data
- `logs-db`: PostgreSQL για logs, analytics και exports

## Σημείωση για ξεχωριστή DB στα Logs

Ναι, θεωρείται σωστή επιλογή, αρκεί να χρησιμοποιηθεί για `append-only events`, analytics και exports.

Δεν πρέπει να είναι η authoritative βάση για:

- reservations
- invoices
- payments
- provider registration

Αυτά πρέπει να μένουν στο `core` transactional schema.
