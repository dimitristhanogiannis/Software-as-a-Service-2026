# Documentation

Ο φάκελος συγκεντρώνει τα artifacts που αντιστοιχούν στη λογική του `softeng25-35`, αλλά για το νέο project.

## Περιεχόμενα

- `openapi-outline.yaml`: βασικός API σκελετός
- `../architecture/saasplug_component_diagram.puml`
- `../architecture/saasplug_db_class_diagram.puml`
- `../database/core/init.sql`
- `../database/logs/init.sql`

## Παρατηρήσεις

- Το αρχείο OpenAPI είναι intentionally compact και ορίζει μόνο τα κεντρικά contracts.
- Τα provider-specific endpoints μοντελοποιούνται εσωτερικά στα adapter services και δεν είναι public API.
