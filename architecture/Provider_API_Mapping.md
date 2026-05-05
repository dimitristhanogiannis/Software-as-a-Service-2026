# Provider API Mapping

This document maps the three external provider APIs to the internal
`microservice03-charging-points-interface` API.

## Authentication

All three provider APIs accept the team API key through the `authorization`
HTTP header.

Runtime variable:

```text
SOFTLAB_API_KEY
```

Provider connection records are stored in the Charging Points Interface DB:

```text
provider_config(provider_name, base_url, api_key, auth_type, is_active)
```

The runtime API key comes from `SOFTLAB_API_KEY` unless a provider-specific
`provider_config.api_key` override exists.

Request header used by the Charging Points Interface:

```text
authorization: Bearer ${SOFTLAB_API_KEY}
```

## Provider Endpoints

| Provider | List points | Point details | Reservation |
|----------|-------------|---------------|-------------|
| redPlug | `GET /points` | `GET /point/{pointid}` | `POST /reserve/{pointid}/{minutes}` |
| greenPlug | `GET /chargingPoints` | `GET /chargingPoints/{pointid}` | `POST /chargingPoints/{pointid}/reservations` body `{ "duration": minutes }` |
| bluePlug | `GET /locations` | `GET /location/{pointid}/status` | `POST /location/{pointid}/hold?minutes={minutes}` |

Base URLs:

```text
redPlug   https://davinci.softlab.ntua.gr/saas26/redPlug/api
greenPlug https://davinci.softlab.ntua.gr/saas26/greenPlug/api
bluePlug  https://davinci.softlab.ntua.gr/saas26/bluePlug/api
```

## Unified ID Rule

The Charging Points Interface creates a stable internal ID:

```text
{provider}-{originalId}
```

Examples:

```text
redPlug-12
greenPlug-45
bluePlug-8
```

For detail and reservation calls, the service parses `saasPlugId` into:

```text
provider = text before the first "-"
originalId = integer after the first "-"
```

## UnifiedPoint Mapping

| Unified field | redPlug | greenPlug | bluePlug |
|---------------|---------|-----------|----------|
| `saasPlugId` | `redPlug-{pointid}` | `greenPlug-{id}` | `bluePlug-{chargerId}` |
| `originalId` | `pointid` | `id` | `chargerId` |
| `provider` | `providerName` | `providerName` | `providerName` |
| `status` | normalize `status` | normalize `state` | normalize `currentStatus` |
| `pricePerKwh` | `null` | `kwhRateEur` | `pricePerKwh` |
| `capacity` | `cap` | `cap` | `cap` |
| `longitude` | `long` | `coords.long` | `geo[0]` |
| `latitude` | `lat` | `coords.lat` | `geo[1]` |
| `connectorType` | `connector` | `connector` | `connector` |
| `locationName` | `locationName` | `locationName` | `locationName` |
| `address` | `address` | `address` | `address` |
| `reservationEndTime` | `reservationendtime` | `reservedUntil` | `reservationEnd` |

## UnifiedReservationResponse Mapping

| Unified field | redPlug | greenPlug | bluePlug |
|---------------|---------|-----------|----------|
| `saasPlugId` | `redPlug-{pointid}` | `greenPlug-{id}` | `bluePlug-{chargerId}` |
| `status` | normalize `status` | normalize `state` | normalize `currentStatus` |
| `reservationEndTime` | `reservationendtime` | `reservedUntil` | `reservationEnd` |
| `pricePerKwh` | `null` | `kwhRateEur` | `pricePerKwh` |
| `longitude` | `long` | `coords.long` | `geo[0]` |
| `latitude` | `lat` | `coords.lat` | `geo[1]` |
| `costIncurred` | calculate internally or `null` | calculate internally or `null` | calculate internally or `null` |

## Status Normalization

The internal API uses:

```text
AVAILABLE
RESERVED
UNKNOWN
```

Provider status strings should be normalized case-insensitively.

Suggested rule:

```text
if provider status contains "available" or "free" -> AVAILABLE
if provider status contains "reserved", "held", "busy" or "occupied" -> RESERVED
otherwise -> UNKNOWN
```

Keep the raw provider status in logs during implementation if debugging is
needed, but expose only the normalized enum to downstream services.

## CPI Cache

The Charging Points Interface writes normalized point snapshots to:

```text
cached_point
```

The cache is used for short-lived read optimization and for visibility into
the latest normalized provider data. It is not the authoritative source for
live provider availability; provider APIs remain authoritative.
