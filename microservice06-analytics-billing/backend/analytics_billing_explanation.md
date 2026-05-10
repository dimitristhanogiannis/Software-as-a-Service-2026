# Analytics & Billing Microservice

Το **Analytics & Billing Microservice** είναι η κεντρική υπηρεσία για την καταγραφή των ενεργειών των χρηστών (αναζητήσεις, κλικ, κρατήσεις) και την αυτοματοποιημένη διαχείριση των χρεώσεων προς τους παρόχους (providers).

Όλη η επικοινωνία με αυτό το microservice γίνεται **αποκλειστικά μέσω του Orchestrator** (microservice01).

## 1. Τεχνολογικό Stack

| Τεχνολογία | Χρήση |
|---|---|
| Python 3.11 | Γλώσσα προγραμματισμού |
| FastAPI | Web Framework (REST API) |
| PostgreSQL | Βάση Δεδομένων |
| SQLAlchemy | ORM (Object-Relational Mapping) |
| Docker | Containerization |

## 2. Αρχιτεκτονική (Layered Architecture)

```
Orchestrator  →  Controller (app.py)
                      ↓
                 Services (services.py)       ← Business Logic
                      ↓
                 Repositories (repositories.py)  ← DB Queries
                      ↓
                 Models (models.py)  +  Schemas (schemas.py)
                      ↓
                 PostgreSQL (init.sql)
```

* **Controller (`app.py`)**: Ορίζει τα API Routes, δέχεται HTTP requests.
* **Services (`services.py`)**: Επιχειρησιακή λογική (π.χ. υπολογισμός κόστους κράτησης).
* **Repositories (`repositories.py`)**: Επικοινωνία με τη Βάση Δεδομένων (queries, inserts).
* **Models (`models.py`)**: SQLAlchemy entities (αντιστοίχιση με πίνακες ΒΔ).
* **Schemas (`schemas.py`)**: Pydantic models (validation εισόδου/εξόδου API).

## 3. API Endpoints

### Α. Καταγραφή Γεγονότων
* **`POST /api/v1/events`**
  Δέχεται events από τον Orchestrator κάθε φορά που ο χρήστης κάνει αναζήτηση (`SEARCH`), κλικ σε σημείο (`CLICK`) ή κράτηση (`RESERVATION`).
  Αν το event είναι `RESERVATION`, χρεώνεται αυτόματα σταθερό κόστος στον πάροχο.

### Β. Εγγραφή Παρόχου
* **`POST /api/v1/providers/register`**
  Καλείται κατά το onboarding ενός νέου παρόχου. Αποθηκεύει τον πάροχο στον πίνακα `provider`.

### Γ. Analytics
* **`GET /api/v1/analytics/providers/{providerId}`**
  Στατιστικά (αναζητήσεις, κλικ, κρατήσεις) για έναν συγκεκριμένο πάροχο.
* **`GET /api/v1/analytics/global`**
  Συνολικά στατιστικά για τον διαχειριστή (operator).

### Δ. Τιμολόγηση (Invoices)
* **`GET /api/v1/invoices/providers/{providerId}`**
  Λίστα όλων των τιμολογίων για έναν πάροχο.
* **`GET /api/v1/invoices/{invoiceId}`**
  Ανάκτηση συγκεκριμένου τιμολογίου.
* **`POST /api/v1/invoices/generate`**
  Δημιουργία τιμολογίου για πάροχο σε δεδομένο χρονικό διάστημα. Αν το τιμολόγιο υπάρχει ήδη, επιστρέφεται χωρίς να ξαναδημιουργηθεί.

### Ε. Health Check
* **`GET /health`** & **`GET /api/v1/health`**

## 4. Λογική Χρέωσης

Κάθε event τύπου `RESERVATION` χρεώνεται με σταθερό κόστος (`COST_PER_RESERVATION = 1.00€`). Το κόστος αποθηκεύεται στον πίνακα `analytics_event`. Κατά τη δημιουργία τιμολογίου, αθροίζονται τα κόστη όλων των κρατήσεων στο επιλεγμένο διάστημα.

Δεν υλοποιείται σύστημα πληρωμών — τα τιμολόγια είναι αθροιστικά summaries.

## 5. Σχήμα Βάσης Δεδομένων

| Πίνακας | Περιγραφή |
|---|---|
| `provider` | Πάροχοι (id, όνομα) |
| `analytics_event` | Γεγονότα χρηστών (τύπος, πάροχος, κόστος, is_paid) |
| `provider_invoice` | Μηνιαία τιμολόγια ανά πάροχο |
