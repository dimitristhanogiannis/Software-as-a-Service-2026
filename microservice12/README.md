# MICROSERVICE

## Billing and Invoice

Υπηρεσία χρεώσεων και τιμολόγησης του provider προς το `saasPlug`.

## Responsibilities

- convert confirmed reservations σε billable events
- create invoice per provider and period
- store invoice lines με stable snapshots
- expose invoice view to provider portal

## Data

- `billable_events`
- `invoices`
- `invoice_lines`
