# Overall Microservice Count and Description

Overall, the system consists of **5 main microservices** and **2 supporting components**.

## Main Microservices

### 1. Provider Management / Identity Service
This microservice is responsible for **provider onboarding and account management**.

**Responsibilities:**
- provider registration to saasPlug
- storing provider company details
- storing provider API credentials
- validating connectivity to the provider API
- keeping registration logs and account status

**Main entities / data:**
- `Provider`
- `ProviderAPI`
- `ProviderRegistrationLog`

---

### 2. Search Point Service
This microservice is responsible for **searching and viewing charging points**.

**Responsibilities:**
- retrieving charging points from providers
- aggregating charging points from all providers
- filtering by status, provider, capacity, etc.
- returning point details for map view and search results

**Main entities / data:**
- `ChargingPoint`
- `Provider`

---

### 3. Point Reservation Service
This microservice is responsible for **charger reservation management**.

**Responsibilities:**
- handling reservation requests from EV users
- forwarding reservation requests to the correct provider
- storing reservation results
- tracking reservation status
- generating billable reservation events for analytics and billing

**Main entities / data:**
- `Reservation`

---

### 4. Analytics & Billing Service
This microservice is responsible for **provider analytics and billing-related processing**.

**Responsibilities:**
- generating provider-specific analytics dashboards
- tracking searches, clicks, reservations, and billable events
- producing usage summaries
- calculating billing totals
- supporting invoice generation and payment flow

**Main entities / data:**
- `ProviderAnalytics`
- `AnalyticsEvent`
- optionally later:
  - `Invoice`
  - `Payment`

---

### 5. Charging Points Interface Service
This microservice is responsible for **integration with external provider APIs**.

**Responsibilities:**
- calling external APIs such as:
  - `redPlug`
  - `greenPlug`
  - `bluePlug`
- transforming provider-specific responses into a common internal format
- isolating the rest of the system from provider API differences

**Main role:**
- integration / adaptor microservice

**Main entities / data:**
- usually stateless
- may not require its own database

---

## Supporting Components (not usually counted as business microservices)

### 6. API Gateway
The API Gateway is an **infrastructure component**, not a business microservice.

**Responsibilities:**
- exposing a single entry point for the frontend
- routing requests to the correct backend microservice
- centralizing request handling
- possibly handling authentication, rate limiting, and monitoring

---

### 7. Frontend App
The Frontend App is the **client-side application**, not a microservice.

**Responsibilities:**
- user interface for EV users
- user interface for providers
- user interface for saasPlug operator
- displaying maps, dashboards, reservations, analytics, and invoices

---

## Final Count

### Business microservices:
- **5**

### Supporting infrastructure / client components:
- **2**
  - API Gateway
  - Frontend App

### Total system components shown in the architecture:
- **7**

---

## Short Summary
The core backend of the system is built around **5 microservices**:

1. `Provider Management / Identity Service`
2. `Search Point Service`
3. `Point Reservation Service`
4. `Analytics & Billing Service`
5. `Charging Points Interface Service`

These are supported by:
- `API Gateway`
- `Frontend App`