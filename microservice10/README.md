# MICROSERVICE

## Event Log

Append-only logging service για searches, views, reservation attempts και exports.

## Responsibilities

- receive domain events από catalog, reservation και export services
- persist γεγονότα στο `logs DB`
- expose event feed προς analytics
- keep immutable audit trail

## Data

- `search_logs`
- `point_view_logs`
- `reservation_logs`
- `export_logs`
