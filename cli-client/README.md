# CLI Client Scope

Το CLI client είναι χρήσιμο για demo και smoke tests, όπως στο `softeng25-35`.

## Ενδεικτικές Εντολές

```bash
saasplug-cli points --city Athens --status AVAILABLE
saasplug-cli point --id cp-001
saasplug-cli reserve --point cp-001 --minutes 20
saasplug-cli provider-register --code redplug --api-base https://api.redplug.example
saasplug-cli analytics-provider --provider redplug
saasplug-cli invoice-list --provider redplug
saasplug-cli invoice-pay --invoice INV-2026-0001
saasplug-cli export-logs --provider redplug
```

## Σκοπός

- repeatable demo flow
- γρήγορος έλεγχος API
- regression smoke tests χωρίς UI
