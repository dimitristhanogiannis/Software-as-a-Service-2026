# Architecture

Ο φάκελος περιέχει τα βασικά διαγράμματα σχεδίασης για το `saasPlug`.

## Περιεχόμενα

- `saasplug_component_diagram.puml`: λογική διάσπαση υπηρεσιών
- `saasplug_db_class_diagram.puml`: UML class diagram για τη βάση

## Κεντρικές Αρχές

- Το `API Gateway` είναι το μοναδικό public entry point.
- Τα provider APIs ενσωματώνονται με adapter pattern ανά πάροχο.
- Το `Event Log` είναι write-optimized και τροφοδοτεί analytics, exports και audit.
- Το `Billing` κρατά snapshots για να μην αλλοιώνονται ιστορικά invoices από μεταγενέστερες αλλαγές τιμών.

## Boundary ανά Database

- `core DB`: strong consistency για registration, points, reservations, invoices, payments
- `logs DB`: append-only καταγραφή searches, point views, reservation attempts, exports, notifications

## Γιατί όχι μία ενιαία βάση

Μία βάση είναι αποδεκτή για μικρή άσκηση ή MVP.

Εδώ όμως το ξεχωριστό `logs DB` βοηθά:

- να μην βαραίνουν τα transactional queries
- να υπάρχουν retention policies διαφορετικές από το core
- να γίνονται exports/analytics χωρίς lock contention
- να μπορεί αργότερα να αντικατασταθεί από event store ή data warehouse χωρίς αλλαγή στο core domain
