"""
saasPlug - microservice01 - Orchestrator
=========================================

Public API gateway. Routes client requests to downstream microservices,
enforces JWT authentication, and composes multi-service workflows for
search, reservation, provider registration, analytics, and billing.
"""

from __future__ import annotations

import json
import os
from typing import Any, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from fastapi import FastAPI, HTTPException, Header, Query, Request as FastAPIRequest
from pydantic import BaseModel, Field


# ── Service URLs ──────────────────────────────────────────────

IDENTITY_URL = os.getenv("IDENTITY_SERVICE_URL", "http://identity-backend:8080").rstrip("/")
CPI_URL = os.getenv("CHARGING_POINTS_INTERFACE_SERVICE_URL", "http://charging-points-interface-backend:8080").rstrip("/")
SEARCH_URL = os.getenv("SEARCH_POINTS_SERVICE_URL", "http://search-points-backend:8080").rstrip("/")
RESERVATION_URL = os.getenv("RESERVATION_SERVICE_URL", "http://reservation-backend:8080").rstrip("/")
ANALYTICS_URL = os.getenv("ANALYTICS_BILLING_SERVICE_URL", "http://analytics-billing-backend:8080").rstrip("/")

TIMEOUT = float(os.getenv("DOWNSTREAM_TIMEOUT_SECONDS", "15"))


# ── Pydantic Models ──────────────────────────────────────────

class UserRegisterRequest(BaseModel):
    username: str
    password: str
    email: str


class LoginRequest(BaseModel):
    username: str
    password: str


class ProviderRegisterRequest(BaseModel):
    providerName: str
    email: str
    password: str
    vatNumber: Optional[str] = None
    apiBaseUrl: str
    apiKey: str
    authType: str = "Bearer"


class ReservationRequest(BaseModel):
    saasPlugId: str
    durationMinutes: int = Field(default=60, ge=1)


class InvoiceGenerateRequest(BaseModel):
    providerId: int
    periodStartDate: str
    periodEndDate: str


# ── App ───────────────────────────────────────────────────────

app = FastAPI(
    title="saasPlug Orchestrator",
    description=(
        "Public API gateway for the saasPlug EV charging aggregation platform. "
        "Routes to Identity, CPI, Search, Reservation, and Analytics services."
    ),
    version="1.0.0",
)


# ── Internal HTTP helpers ─────────────────────────────────────

def call_service(base_url: str, method: str, path: str,
                 body: Any = None, query: dict[str, Any] | None = None,
                 headers: dict[str, str] | None = None) -> Any:
    """Call a downstream microservice and return parsed JSON."""
    url = f"{base_url}{path}"
    if query:
        filtered = {k: v for k, v in query.items() if v is not None}
        if filtered:
            url = f"{url}?{urlencode(filtered)}"

    data = None
    req_headers = {"Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        req_headers["Content-Type"] = "application/json"

    request = Request(url, data=data, headers=req_headers, method=method)
    try:
        with urlopen(request, timeout=TIMEOUT) as response:
            payload = response.read().decode("utf-8")
            return json.loads(payload) if payload else None
    except HTTPError as exc:
        error_body = exc.read().decode("utf-8", errors="replace")
        try:
            error_json = json.loads(error_body)
            if "detail" in error_json:
                detail = error_json["detail"]
            elif "error" in error_json and "details" in error_json:
                detail = error_json
            else:
                detail = error_json.get("error", error_json)
        except json.JSONDecodeError:
            detail = error_body
        raise HTTPException(exc.code if exc.code < 500 else 502, detail)
    except URLError as exc:
        raise HTTPException(502, f"Service unreachable: {exc.reason}")
    except json.JSONDecodeError:
        raise HTTPException(502, "Invalid JSON from downstream service")


def call_identity(method: str, path: str, body: Any = None, **kw: Any) -> Any:
    return call_service(IDENTITY_URL, method, path, body, **kw)


def call_cpi(method: str, path: str, body: Any = None, **kw: Any) -> Any:
    return call_service(CPI_URL, method, path, body, **kw)


def call_search(method: str, path: str, body: Any = None, **kw: Any) -> Any:
    return call_service(SEARCH_URL, method, path, body, **kw)


def call_reservation(method: str, path: str, body: Any = None, **kw: Any) -> Any:
    return call_service(RESERVATION_URL, method, path, body, **kw)


def call_analytics(method: str, path: str, body: Any = None, **kw: Any) -> Any:
    return call_service(ANALYTICS_URL, method, path, body, **kw)


# ── Auth helpers ──────────────────────────────────────────────

def get_auth_token(authorization: str | None) -> str:
    if not authorization:
        raise HTTPException(401, "Authorization header required")
    return authorization


def validate_token(authorization: str) -> dict[str, Any]:
    """Validate JWT via Identity service, returns claims."""
    return call_identity("GET", "/api/v1/auth/validate",
                         headers={"Authorization": authorization})


def require_role(claims: dict[str, Any], *allowed_roles: str) -> None:
    if claims.get("role") not in allowed_roles:
        raise HTTPException(403, f"Requires role: {', '.join(allowed_roles)}")


def emit_analytics_event(provider_id: int, event_type: str,
                         point_id: int | None = None,
                         user_id: int | None = None,
                         metadata: str | None = None) -> None:
    """Fire-and-forget analytics event to Analytics service."""
    try:
        call_analytics("POST", "/api/v1/events", {
            "providerId": provider_id,
            "eventType": event_type,
            "pointId": point_id,
            "userId": user_id,
            "metadata": metadata,
        })
    except Exception as exc:
        print(f"[orchestrator] Analytics event emit failed: {exc}")


# ── Provider ID lookup ────────────────────────────────────────

PROVIDER_NAME_TO_ID = {"redPlug": 1, "greenPlug": 2, "bluePlug": 3}


def provider_id_from_saasplug_id(saasplug_id: str) -> int | None:
    provider_name = saasplug_id.partition("-")[0]
    return PROVIDER_NAME_TO_ID.get(provider_name)


# ── Health ────────────────────────────────────────────────────

@app.get("/health")
@app.get("/api/v1/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "service": "orchestrator"}


# ── Auth Endpoints ────────────────────────────────────────────

@app.post("/api/v1/auth/register", status_code=201)
def register_user(req: UserRegisterRequest) -> Any:
    return call_identity("POST", "/api/v1/auth/register", req.model_dump())


@app.post("/api/v1/auth/login")
def login(req: LoginRequest) -> Any:
    return call_identity("POST", "/api/v1/auth/login", req.model_dump())


@app.get("/api/v1/auth/me")
def get_current_user(authorization: str = Header(...)) -> Any:
    claims = validate_token(authorization)
    return call_identity("GET", f"/api/v1/users/{claims['userId']}")


# ── Provider Management (UC03) ───────────────────────────────

@app.post("/api/v1/providers/register", status_code=201)
def register_provider(req: ProviderRegisterRequest) -> Any:
    # Step 1: Register in Identity (creates user + provider record, status=pending)
    provider_profile = call_identity("POST", "/api/v1/providers/register", req.model_dump())
    provider_id = provider_profile["providerId"]
    provider_name = provider_profile["providerName"]

    # Step 2: Verify API connectivity via CPI
    verify_result = call_cpi("POST", "/api/v1/providers/verify", {
        "providerName": provider_name,
        "apiBaseUrl": req.apiBaseUrl,
        "apiKey": req.apiKey,
        "authType": req.authType,
    })

    if not verify_result.get("verified"):
        # Rollback: could delete the identity record, but for now return error
        raise HTTPException(400, {
            "error": "Provider API verification failed",
            "details": verify_result.get("error"),
        })

    # Step 3: Activate subscription in Identity
    call_identity("PATCH", f"/api/v1/providers/{provider_id}/activate")

    # Step 4: Register provider config in CPI
    call_cpi("POST", "/api/v1/providers/register", {
        "providerName": provider_name,
        "baseUrl": req.apiBaseUrl,
        "apiKey": req.apiKey,
        "authType": req.authType,
        "providerId": provider_id,
    })

    # Step 5: Register provider in downstream services
    downstream_body = {"providerId": provider_id, "providerName": provider_name}
    for svc_call in (call_search, call_reservation, call_analytics):
        try:
            svc_call("POST", "/api/v1/providers/register", downstream_body)
        except Exception as exc:
            print(f"[orchestrator] Downstream provider register warning: {exc}")

    # Return the updated profile
    return call_identity("GET", f"/api/v1/providers/{provider_id}")


@app.get("/api/v1/providers")
def list_providers() -> Any:
    return call_identity("GET", "/api/v1/providers", query={"status": "active"})


@app.get("/api/v1/providers/{providerId}")
def get_provider(providerId: int, authorization: str = Header(...)) -> Any:
    validate_token(authorization)
    return call_identity("GET", f"/api/v1/providers/{providerId}")


@app.patch("/api/v1/providers/{providerId}/activate")
def activate_provider(providerId: int, authorization: str = Header(...)) -> Any:
    claims = validate_token(authorization)
    require_role(claims, "provider", "operator")

    # Get provider name from Identity
    provider = call_identity("GET", f"/api/v1/providers/{providerId}")
    provider_name = provider["providerName"]

    # Activate in Identity
    result = call_identity("PATCH", f"/api/v1/providers/{providerId}/activate")

    # Activate in CPI
    try:
        call_cpi("PATCH", f"/api/v1/providers/{provider_name}/activate")
    except Exception as exc:
        print(f"[orchestrator] CPI activate warning: {exc}")

    return result


@app.patch("/api/v1/providers/{providerId}/deactivate")
def deactivate_provider(providerId: int, authorization: str = Header(...)) -> Any:
    claims = validate_token(authorization)
    require_role(claims, "provider", "operator")

    provider = call_identity("GET", f"/api/v1/providers/{providerId}")
    provider_name = provider["providerName"]

    result = call_identity("PATCH", f"/api/v1/providers/{providerId}/deactivate")

    try:
        call_cpi("PATCH", f"/api/v1/providers/{provider_name}/deactivate")
    except Exception as exc:
        print(f"[orchestrator] CPI deactivate warning: {exc}")

    return result


@app.patch("/api/v1/providers/{providerId}/cancel")
def cancel_provider(providerId: int, authorization: str = Header(...)) -> Any:
    claims = validate_token(authorization)
    require_role(claims, "provider", "operator")

    provider = call_identity("GET", f"/api/v1/providers/{providerId}")
    provider_name = provider["providerName"]

    result = call_identity("PATCH", f"/api/v1/providers/{providerId}/cancel")

    try:
        call_cpi("PATCH", f"/api/v1/providers/{provider_name}/deactivate")
    except Exception as exc:
        print(f"[orchestrator] CPI deactivate warning: {exc}")

    return result


# ── Search Points (UC01) ─────────────────────────────────────

@app.get("/api/v1/points")
def search_points(
    provider: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    minLat: Optional[float] = Query(None),
    maxLat: Optional[float] = Query(None),
    minLon: Optional[float] = Query(None),
    maxLon: Optional[float] = Query(None),
    lat: Optional[float] = Query(None),
    lon: Optional[float] = Query(None),
    radiusKm: Optional[float] = Query(None),
    minCap: Optional[int] = Query(None),
) -> Any:
    # Fetch normalized points from CPI, then delegate search/filtering to
    # stateless Search Points. CPI may use its cached_point table internally.
    cpi_points = call_cpi("GET", "/api/v1/points", query={"provider": provider, "status": status})

    search_body = {
        "points": cpi_points,
        "provider": provider,
        "status": status,
        "minLat": minLat,
        "maxLat": maxLat,
        "minLon": minLon,
        "maxLon": maxLon,
        "lat": lat,
        "lon": lon,
        "radiusKm": radiusKm,
        "minCap": minCap,
    }
    result = call_search("POST", "/api/v1/points/search", search_body)

    # Emit SEARCH analytics events for each provider in results
    seen_providers: set[str] = set()
    for point in (result if isinstance(result, list) else []):
        pname = point.get("provider")
        if pname and pname not in seen_providers:
            seen_providers.add(pname)
            pid = PROVIDER_NAME_TO_ID.get(pname)
            if pid:
                emit_analytics_event(pid, "SEARCH")

    return result


@app.get("/api/v1/points/{saasPlugId}")
def get_point(saasPlugId: str) -> Any:
    result = call_cpi("GET", f"/api/v1/points/{saasPlugId}")

    # Emit CLICK analytics event
    pid = provider_id_from_saasplug_id(saasPlugId)
    if pid:
        emit_analytics_event(pid, "CLICK", point_id=int(saasPlugId.partition("-")[2] or 0))

    return result


# ── Reservation (UC02) ───────────────────────────────────────

@app.post("/api/v1/reservations")
def create_reservation(req: ReservationRequest, authorization: str = Header(...)) -> Any:
    claims = validate_token(authorization)
    user_id = claims["userId"]

    # Step 1: Reserve at provider via CPI
    cpi_result = call_cpi("POST", f"/api/v1/points/{req.saasPlugId}/reserve", {
        "durationMinutes": req.durationMinutes,
    })

    # Step 2: Persist reservation in Reservation service
    reservation_status = "reserved" if cpi_result.get("status") == "RESERVED" else "failed"
    reservation = call_reservation("POST", "/api/v1/reservations", {
        "saasPlugId": req.saasPlugId,
        "userId": user_id,
        "status": reservation_status,
        "reservationEndTime": cpi_result.get("reservationEndTime", ""),
        "billingFee": 0.0,
    })

    # Step 3: Emit RESERVATION analytics event
    pid = provider_id_from_saasplug_id(req.saasPlugId)
    if pid and reservation_status == "reserved":
        emit_analytics_event(
            pid, "RESERVATION",
            point_id=int(req.saasPlugId.partition("-")[2] or 0),
            user_id=user_id,
        )

    return reservation


@app.get("/api/v1/reservations/{reservationId}")
def get_reservation(reservationId: int, authorization: str = Header(...)) -> Any:
    validate_token(authorization)
    return call_reservation("GET", f"/api/v1/reservations/{reservationId}")


@app.get("/api/v1/reservations")
def list_reservations(
    userId: Optional[int] = Query(None),
    provider: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    authorization: str = Header(...),
) -> Any:
    validate_token(authorization)
    return call_reservation("GET", "/api/v1/reservations", query={
        "userId": userId, "provider": provider, "status": status,
    })


# ── Analytics (UC04, UC06) ───────────────────────────────────

@app.get("/api/v1/analytics/providers/{providerId}")
def get_provider_analytics(
    providerId: int,
    authorization: str = Header(...),
    **kwargs: Any,
) -> Any:
    claims = validate_token(authorization)
    require_role(claims, "provider", "operator")
    return call_analytics("GET", f"/api/v1/analytics/providers/{providerId}")


@app.get("/api/v1/analytics/global")
def get_global_analytics(
    authorization: str = Header(...),
    provider: Optional[str] = Query(None),
) -> Any:
    claims = validate_token(authorization)
    require_role(claims, "operator")
    return call_analytics("GET", "/api/v1/analytics/global", query={"provider": provider})


# ── Billing & Invoices (UC05) ────────────────────────────────

@app.get("/api/v1/invoices/providers/{providerId}")
def list_provider_invoices(providerId: int, authorization: str = Header(...)) -> Any:
    claims = validate_token(authorization)
    require_role(claims, "provider", "operator")
    return call_analytics("GET", f"/api/v1/invoices/providers/{providerId}")


@app.get("/api/v1/invoices/{invoiceId}")
def get_invoice(invoiceId: int, authorization: str = Header(...)) -> Any:
    claims = validate_token(authorization)
    require_role(claims, "provider", "operator")
    return call_analytics("GET", f"/api/v1/invoices/{invoiceId}")


@app.post("/api/v1/invoices/generate", status_code=201)
def generate_invoice(req: InvoiceGenerateRequest, authorization: str = Header(...)) -> Any:
    claims = validate_token(authorization)
    require_role(claims, "provider", "operator")
    return call_analytics("POST", "/api/v1/invoices/generate", req.model_dump())


@app.post("/api/v1/payments/invoices/{invoiceId}")
def pay_invoice(invoiceId: int, authorization: str = Header(...)) -> Any:
    claims = validate_token(authorization)
    require_role(claims, "provider", "operator")
    return call_analytics("POST", f"/api/v1/payments/invoices/{invoiceId}")


# ── Exports ───────────────────────────────────────────────────

@app.get("/api/v1/exports/providers/{providerId}/logs")
def export_provider_logs(
    providerId: int,
    authorization: str = Header(...),
    eventType: Optional[str] = Query(None),
) -> Any:
    claims = validate_token(authorization)
    require_role(claims, "provider", "operator")
    return call_analytics("GET", f"/api/v1/exports/providers/{providerId}/logs",
                          query={"eventType": eventType})
