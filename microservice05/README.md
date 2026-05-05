# MICROSERVICE

## Status Ingestion

Συγχρονίζει περιοδικά τα statuses των σημείων φόρτισης από τα APIs των παρόχων.

## Responsibilities

- scheduled polling provider APIs
- normalization provider-specific statuses σε κοινό λεξιλόγιο
- update `charging_points.current_status`
- timeout handling όταν λείπει φρέσκο status

## Talks To

- `microservice07`
- `microservice08`
- `microservice09`
