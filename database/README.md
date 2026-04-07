# Database Design

Η βάση χωρίζεται σε δύο λογικά μέρη:

- `database/core/init.sql`: transactional schema
- `database/logs/init.sql`: append-only schema για analytics/export/audit

## Core DB

Περιέχει:

- χρήστες και ρόλους
- παρόχους και credentials
- charging points και status snapshot
- reservations
- billable events
- invoices και payments

## Logs DB

Περιέχει:

- searches
- point views
- reservation attempts
- export history

## Recommendation

Η ξεχωριστή βάση logs είναι σωστή για το συγκεκριμένο domain, επειδή τα analytics της εκφώνησης βασίζονται σε clicks, searches και reservations, δηλαδή σε γεγονότα υψηλού όγκου που δεν χρειάζεται να μοιράζονται το ίδιο transaction boundary με invoices και payments.
