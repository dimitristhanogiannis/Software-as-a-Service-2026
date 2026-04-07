# MICROSERVICE

## Provider Registry

Καταχώριση παρόχων φόρτισης και των στοιχείων πρόσβασης του `saasPlug` προς τα APIs τους.

## Responsibilities

- provider onboarding
- αποθήκευση API base URL, auth type και credential references
- activation/suspension provider account
- validation ότι ο adapter για τον provider είναι διαθέσιμος

## Data

- `providers`
- `provider_credentials`
