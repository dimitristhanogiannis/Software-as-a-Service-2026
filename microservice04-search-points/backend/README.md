# BACKEND

## Charging Point Catalog and Search

Υπηρεσία αναζήτησης σημείων φόρτισης και προβολής λεπτομερειών.

## Responsibilities

- search API με φίλτρα provider, πόλη, κατάσταση, γεωγραφικό παράθυρο
- point details για map click
- read model για τρέχουσα κατάσταση σημείων
- emission search/view events στο Event Log

## Reads

- `charging_points`
- latest tariff snapshot

## Emits

- `PointSearched`
- `PointViewed`

## Owns

- `microservice04-search-points/backend/database/search-points-db/init.sql`
