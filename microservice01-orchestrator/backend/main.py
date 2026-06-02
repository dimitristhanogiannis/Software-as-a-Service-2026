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
import queue
import threading
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from fastapi import FastAPI, HTTPException, Header, Query, Request as FastAPIRequest
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field


# ── Service URLs ──────────────────────────────────────────────

IDENTITY_URL = os.getenv("IDENTITY_SERVICE_URL", "http://identity-backend:8080").rstrip("/")
CPI_URL = os.getenv("CHARGING_POINTS_INTERFACE_SERVICE_URL", "http://charging-points-interface-backend:8080").rstrip("/")
SEARCH_URL = os.getenv("SEARCH_POINTS_SERVICE_URL", "http://search-points-backend:8080").rstrip("/")
RESERVATION_URL = os.getenv("RESERVATION_SERVICE_URL", "http://reservation-backend:8080").rstrip("/")
ANALYTICS_URL = os.getenv("ANALYTICS_BILLING_SERVICE_URL", "http://analytics-billing-backend:8080").rstrip("/")

TIMEOUT = float(os.getenv("DOWNSTREAM_TIMEOUT_SECONDS", "15"))
CORS_ALLOW_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ALLOW_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8081,http://127.0.0.1:8081",
    ).split(",")
    if origin.strip()
]
CORS_ALLOW_ORIGIN_REGEX = os.getenv(
    "CORS_ALLOW_ORIGIN_REGEX",
    (
        r"https?://("
        r"localhost|127\.0\.0\.1|0\.0\.0\.0|"
        r"10(?:\.\d{1,3}){3}|"
        r"172\.(?:1[6-9]|2\d|3[0-1])(?:\.\d{1,3}){2}|"
        r"192\.168(?:\.\d{1,3}){2}"
        r")(?::\d+)?"
    ),
).strip() or None

ALLOWED_PROVIDER_API_TYPES = {"redPlug", "greenPlug", "bluePlug"}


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
    brandColor: Optional[str] = None
    apiBaseUrl: str
    apiKey: str
    authType: str = "Bearer"
    apiType: Optional[str] = None


class ReservationRequest(BaseModel):
    saasPlugId: str
    durationMinutes: int = Field(default=30, ge=1)


class ReservationStatusUpdateRequest(BaseModel):
    status: str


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

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ALLOW_ORIGINS,
    allow_origin_regex=CORS_ALLOW_ORIGIN_REGEX,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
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


def resolve_provider_api_type(provider_name: str, api_type: Optional[str]) -> str:
    resolved = api_type or provider_name
    if resolved not in ALLOWED_PROVIDER_API_TYPES:
        allowed = ", ".join(sorted(ALLOWED_PROVIDER_API_TYPES))
        raise HTTPException(400, f"Invalid provider API type. Must be one of: {allowed}")
    return resolved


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


def ev_user_claims_for_analytics(authorization: str | None) -> dict[str, Any] | None:
    if not authorization:
        return None
    try:
        claims = validate_token(authorization)
    except HTTPException as exc:
        print(f"[orchestrator] Analytics auth skipped: {exc.detail}")
        return None
    return claims if claims.get("role") == "ev_user" else None


def emit_analytics_event(provider_id: int, event_type: str,
                         point_id: int | None = None,
                         user_id: int | None = None,
                         metadata: str | None = None,
                         event_key: str | None = None,
                         event_time: str | None = None) -> None:
    analytics_event_queue.put({
        "providerId": provider_id,
        "eventType": event_type,
        "eventTime": event_time,
        "pointId": point_id,
        "userId": user_id,
        "metadata": metadata,
        "eventKey": event_key,
    })


def record_analytics_event(provider_id: int, event_type: str,
                           point_id: int | None = None,
                           user_id: int | None = None,
                           metadata: str | None = None,
                           event_key: str | None = None,
                           event_time: str | None = None) -> None:
    """Persist an analytics event synchronously when later work depends on it."""
    try:
        call_analytics("POST", "/api/v1/events", {
            "providerId": provider_id,
            "eventType": event_type,
            "eventTime": event_time,
            "pointId": point_id,
            "userId": user_id,
            "metadata": metadata,
            "eventKey": event_key,
        })
    except Exception as exc:
        print(f"[orchestrator] Analytics event emit failed: {exc}")


analytics_event_queue: queue.SimpleQueue[dict[str, Any]] = queue.SimpleQueue()


def analytics_event_worker() -> None:
    while True:
        event = analytics_event_queue.get()
        record_analytics_event(
            event["providerId"],
            event["eventType"],
            point_id=event.get("pointId"),
            user_id=event.get("userId"),
            metadata=event.get("metadata"),
            event_key=event.get("eventKey"),
            event_time=event.get("eventTime"),
        )


@app.on_event("startup")
def start_analytics_event_worker() -> None:
    threading.Thread(target=analytics_event_worker, name="analytics-event-worker", daemon=True).start()


# ── Provider ID lookup ────────────────────────────────────────

PROVIDER_NAME_TO_ID: dict[str, int] = {}
PROVIDER_ID_TO_NAME: dict[int, str] = {}


def remember_provider(provider: dict[str, Any]) -> None:
    provider_id = provider.get("providerId")
    provider_name = provider.get("providerName")
    if isinstance(provider_id, int) and isinstance(provider_name, str):
        PROVIDER_NAME_TO_ID[provider_name] = provider_id
        PROVIDER_ID_TO_NAME[provider_id] = provider_name


def refresh_provider_lookup() -> None:
    providers = call_identity("GET", "/api/v1/providers", query={"status": "active"})
    for provider in providers if isinstance(providers, list) else []:
        remember_provider(provider)


def provider_id_from_provider_name(provider_name: str) -> int | None:
    provider_id = PROVIDER_NAME_TO_ID.get(provider_name)
    if provider_id is not None:
        return provider_id
    try:
        refresh_provider_lookup()
    except Exception as exc:
        print(f"[orchestrator] Provider lookup refresh skipped: {exc}")
    return PROVIDER_NAME_TO_ID.get(provider_name)


def provider_name_from_provider_id(provider_id: int) -> str | None:
    provider_name = PROVIDER_ID_TO_NAME.get(provider_id)
    if provider_name is not None:
        return provider_name
    try:
        provider = call_identity("GET", f"/api/v1/providers/{provider_id}")
        remember_provider(provider)
    except Exception as exc:
        print(f"[orchestrator] Provider {provider_id} lookup skipped: {exc}")
    return PROVIDER_ID_TO_NAME.get(provider_id)


def provider_id_from_saasplug_id(saasplug_id: str) -> int | None:
    provider_name = str(saasplug_id).rpartition("-")[0]
    return provider_id_from_provider_name(provider_name)


def point_id_from_saasplug_id(saasplug_id: str) -> int | None:
    _, separator, point_id = str(saasplug_id).rpartition("-")
    if not separator:
        return None
    try:
        return int(point_id)
    except ValueError:
        return None


def sync_completed_reservations_for_invoice(provider_id: int, start_text: str, end_text: str) -> None:
    provider_name = provider_name_from_provider_id(provider_id)
    if not provider_name:
        return
    try:
        start = datetime.fromisoformat(start_text).date()
        end = datetime.fromisoformat(end_text).date()
    except ValueError:
        return
    try:
        reservations = call_reservation("GET", "/api/v1/reservations", query={
            "provider": provider_name,
            "status": "completed",
        })
    except Exception as exc:
        print(f"[orchestrator] Completed reservation sync skipped: {exc}")
        return

    for reservation in reservations if isinstance(reservations, list) else []:
        completed_at = parse_datetime(reservation.get("reservationEndTime"))
        if not completed_at or not (start <= completed_at.date() <= end):
            continue
        saasplug_id = str(reservation.get("saasPlugId") or "")
        record_analytics_event(
            provider_id,
            "RESERVATION",
            point_id=point_id_from_saasplug_id(saasplug_id),
            user_id=reservation.get("userId"),
            event_key=f"reservation:{reservation.get('reservationId')}",
            event_time=reservation.get("reservationEndTime"),
        )


def provider_name_for_claims(claims: dict[str, Any]) -> str:
    provider_id = claims.get("providerId")
    if provider_id is None:
        raise HTTPException(403, "Provider account is missing providerId")
    provider = call_identity("GET", f"/api/v1/providers/{provider_id}")
    return provider["providerName"]


def enforce_provider_id_access(claims: dict[str, Any], provider_id: int) -> None:
    role = claims.get("role")
    if role == "operator":
        return
    if role == "provider" and claims.get("providerId") == provider_id:
        return
    raise HTTPException(403, "Provider account can only access its own billing data")


def enforce_reservation_access(claims: dict[str, Any], reservation: dict[str, Any]) -> None:
    role = claims.get("role")
    if role == "operator":
        return
    if role == "ev_user":
        if reservation.get("userId") != claims.get("userId"):
            raise HTTPException(403, "Reservation does not belong to this user")
        return
    if role == "provider":
        if reservation.get("provider") != provider_name_for_claims(claims):
            raise HTTPException(403, "Reservation does not belong to this provider")
        return
    raise HTTPException(403, "Unsupported role for reservation access")


def enrich_reservations_with_user_info(
    reservations: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Attach evUsername and evEmail to each reservation by looking up user IDs
    in the Identity service.  Unknown users are silently skipped."""
    user_ids = {r.get("userId") for r in reservations if r.get("userId")}
    if not user_ids:
        return reservations

    user_cache: dict[int, dict[str, Any]] = {}
    for uid in user_ids:
        try:
            profile = call_identity("GET", f"/api/v1/users/{uid}")
            user_cache[uid] = profile
        except Exception as exc:
            print(f"[orchestrator] User lookup {uid} skipped: {exc}")

    enriched = []
    for r in reservations:
        r_copy = dict(r)
        profile = user_cache.get(r.get("userId"))
        if profile:
            r_copy["evUsername"] = profile.get("username")
            r_copy["evEmail"] = profile.get("email")
        enriched.append(r_copy)
    return enriched


def status_from_call(name: str, base_url: str) -> dict[str, Any]:
    try:
        payload = call_service(base_url, "GET", "/api/v1/health")
        return {"name": name, "status": "ok", "details": payload}
    except HTTPException as exc:
        return {"name": name, "status": "down", "details": exc.detail}
    except Exception as exc:
        return {"name": name, "status": "down", "details": str(exc)}


def count_point_statuses(points: list[dict[str, Any]]) -> dict[str, int]:
    counts = {"AVAILABLE": 0, "RESERVED": 0, "UNKNOWN": 0}
    for point in points:
        status = str(point.get("status") or "UNKNOWN").upper()
        counts[status] = counts.get(status, 0) + 1
    return counts


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_now_naive_iso() -> str:
    return utc_now().replace(tzinfo=None).isoformat()


def parse_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    text = str(value)
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def latest_reservations_by_point() -> dict[str, dict[str, Any]]:
    """Return the latest local reservation row for each saasPlug point."""
    try:
        reservations = call_reservation("GET", "/api/v1/reservations")
    except HTTPException as exc:
        print(f"[orchestrator] Local reservation overlay skipped: {exc.detail}")
        return {}

    latest: dict[str, dict[str, Any]] = {}
    fallback_time = datetime.min.replace(tzinfo=timezone.utc)
    for reservation in reservations if isinstance(reservations, list) else []:
        saasplug_id = reservation.get("saasPlugId")
        if not saasplug_id:
            continue
        current_start = parse_datetime(reservation.get("reservationStartTime")) or fallback_time
        previous_start = parse_datetime(latest.get(saasplug_id, {}).get("reservationStartTime")) or fallback_time
        if saasplug_id not in latest or current_start >= previous_start:
            latest[saasplug_id] = reservation
    return latest


def apply_local_reservation_overlay(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Reconcile provider state with saasPlug's local hold lifecycle.

    Provider APIs can create holds but do not expose cancel/complete endpoints.
    The UI should still stop treating locally cancelled, completed, or expired
    holds as active reservations.
    """
    latest = latest_reservations_by_point()
    now = utc_now()
    reconciled: list[dict[str, Any]] = []
    for point in points:
        updated = dict(point)
        reservation = latest.get(updated.get("saasPlugId"))
        if reservation:
            reservation_status = str(reservation.get("status") or "").lower()
            reservation_end = parse_datetime(reservation.get("reservationEndTime"))
            if reservation_status == "reserved" and reservation_end and reservation_end > now:
                updated["status"] = "RESERVED"
                updated["reservationEndTime"] = reservation.get("reservationEndTime")
            elif updated.get("status") == "RESERVED" and (
                reservation_status in {"cancelled", "completed"}
                or (reservation_status == "reserved" and (reservation_end is None or reservation_end <= now))
            ):
                updated["status"] = "AVAILABLE"
                updated["reservationEndTime"] = None
        reconciled.append(updated)
    return reconciled


# ── Health ────────────────────────────────────────────────────

@app.get("/health")
@app.get("/api/v1/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "service": "orchestrator"}


@app.get("/api/v1/status/overview")
def status_overview(authorization: str = Header(...)) -> dict[str, Any]:
    claims = validate_token(authorization)
    require_role(claims, "operator")

    services = [
        {"name": "orchestrator", "status": "ok", "details": {"service": "orchestrator"}},
        status_from_call("identity", IDENTITY_URL),
        status_from_call("charging-points-interface", CPI_URL),
        status_from_call("search-points", SEARCH_URL),
        status_from_call("reservation", RESERVATION_URL),
        status_from_call("analytics-billing", ANALYTICS_URL),
    ]

    try:
        points = apply_local_reservation_overlay(call_cpi("GET", "/api/v1/points"))
        point_status_counts = count_point_statuses(points if isinstance(points, list) else [])
        point_status_error = None
    except HTTPException as exc:
        point_status_counts = {"AVAILABLE": 0, "RESERVED": 0, "UNKNOWN": 0}
        point_status_error = exc.detail

    try:
        external_apis = call_cpi("GET", "/api/v1/external-health")
        if not isinstance(external_apis, list):
            external_apis = []
        external_api_error = None
    except HTTPException as exc:
        external_apis = []
        external_api_error = exc.detail

    services_ok = all(service["status"] == "ok" for service in services)
    external_ok = external_api_error is None and all(api.get("status") == "ok" for api in external_apis)
    return {
        "overallStatus": "ok" if services_ok and external_ok and point_status_error is None else "degraded",
        "services": services,
        "externalApis": external_apis,
        "externalApiError": external_api_error,
        "pointStatusCounts": point_status_counts,
        "pointStatusError": point_status_error,
    }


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
    api_type = resolve_provider_api_type(req.providerName, req.apiType)
    request_body = req.model_dump()
    request_body["apiType"] = api_type

    # Step 1: Verify API connectivity via CPI before creating the Identity account.
    verify_result = call_cpi("POST", "/api/v1/providers/verify", {
        "providerName": req.providerName,
        "apiBaseUrl": req.apiBaseUrl,
        "apiKey": req.apiKey,
        "authType": req.authType,
        "apiType": api_type,
    })

    if not verify_result.get("verified"):
        raise HTTPException(400, {
            "error": "Provider API verification failed",
            "details": verify_result.get("error"),
        })

    # Step 2: Register in Identity (creates user + provider record, status=pending)
    provider_profile = call_identity("POST", "/api/v1/providers/register", request_body)
    provider_id = provider_profile["providerId"]
    provider_name = provider_profile["providerName"]

    # Step 3: Activate subscription in Identity
    call_identity("PATCH", f"/api/v1/providers/{provider_id}/activate")

    # Step 4: Register provider config in CPI
    call_cpi("POST", "/api/v1/providers/register", {
        "providerName": provider_name,
        "baseUrl": req.apiBaseUrl,
        "apiKey": req.apiKey,
        "authType": req.authType,
        "apiType": api_type,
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
    updated_profile = call_identity("GET", f"/api/v1/providers/{provider_id}")
    remember_provider(updated_profile)
    return updated_profile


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

    remember_provider(result)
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
    authorization: Optional[str] = Header(None),
) -> Any:
    # Fetch normalized points from CPI, then delegate search/filtering to
    # stateless Search Points. CPI may use its cached_point table internally.
    cpi_points = call_cpi("GET", "/api/v1/points", query={"provider": provider})
    cpi_points = apply_local_reservation_overlay(cpi_points if isinstance(cpi_points, list) else [])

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

    ev_claims = ev_user_claims_for_analytics(authorization)
    if ev_claims:
        # Track one search event per provider represented in an EV-user result.
        # Analytics persistence is queued
        # so the search response does not wait on billing writes.
        seen_provider_ids: set[int] = set()
        for point in (result if isinstance(result, list) else []):
            pname = point.get("provider")
            pid = provider_id_from_provider_name(pname) if isinstance(pname, str) else None
            if pid and pid not in seen_provider_ids:
                seen_provider_ids.add(pid)
                emit_analytics_event(pid, "SEARCH", user_id=ev_claims.get("userId"))

    return result


@app.get("/api/v1/points/{saasPlugId}")
def get_point(
    saasPlugId: str,
    trackClick: bool = Query(True),
    authorization: Optional[str] = Header(None),
) -> Any:
    result = call_cpi("GET", f"/api/v1/points/{saasPlugId}")
    result = apply_local_reservation_overlay([result])[0]

    # Emit CLICK analytics event
    pid = provider_id_from_saasplug_id(saasPlugId)
    ev_claims = ev_user_claims_for_analytics(authorization)
    if pid and trackClick and ev_claims:
        emit_analytics_event(
            pid,
            "CLICK",
            point_id=point_id_from_saasplug_id(saasPlugId),
            user_id=ev_claims.get("userId"),
        )

    return result


# ── Reservation (UC02) ───────────────────────────────────────

@app.post("/api/v1/reservations")
def create_reservation(req: ReservationRequest, authorization: str = Header(...)) -> Any:
    claims = validate_token(authorization)
    require_role(claims, "ev_user")
    user_id = claims["userId"]

    # Step 1: Reserve at provider via CPI
    cpi_result = call_cpi("POST", f"/api/v1/points/{req.saasPlugId}/reserve", {
        "durationMinutes": req.durationMinutes,
    })

    # Step 2: Persist reservation in Reservation service
    reservation_status = "reserved" if cpi_result.get("status") == "RESERVED" else "failed"
    reservation_body = {
        "saasPlugId": req.saasPlugId,
        "userId": user_id,
        "status": reservation_status,
        "reservationEndTime": cpi_result.get("reservationEndTime", ""),
        "billingFee": 0.0,
    }
    provider_id = provider_id_from_saasplug_id(req.saasPlugId)
    if provider_id is not None:
        reservation_body["providerId"] = provider_id

    reservation = call_reservation("POST", "/api/v1/reservations", reservation_body)

    return reservation


@app.get("/api/v1/reservations/{reservationId}")
def get_reservation(reservationId: int, authorization: str = Header(...)) -> Any:
    claims = validate_token(authorization)
    reservation = call_reservation("GET", f"/api/v1/reservations/{reservationId}")
    enforce_reservation_access(claims, reservation)
    return reservation


@app.patch("/api/v1/reservations/{reservationId}")
def update_reservation_status(
    reservationId: int,
    req: ReservationStatusUpdateRequest,
    authorization: str = Header(...),
) -> Any:
    claims = validate_token(authorization)
    require_role(claims, "ev_user")

    reservation = call_reservation("GET", f"/api/v1/reservations/{reservationId}")
    enforce_reservation_access(claims, reservation)

    requested_status = req.status.strip().lower()
    if requested_status not in {"cancelled", "completed"}:
        raise HTTPException(400, "Reservations can only be marked cancelled or completed")

    if reservation.get("status") != "reserved":
        raise HTTPException(400, "Only active reserved holds can be updated")

    result = call_reservation("PATCH", f"/api/v1/reservations/{reservationId}", {
        "status": requested_status,
        "reservationEndTime": utc_now_naive_iso(),
        "billingFee": 0.0,
    })
    if result.get("status") == "completed":
        pid = provider_id_from_saasplug_id(result.get("saasPlugId", ""))
        if pid:
            record_analytics_event(
                pid,
                "RESERVATION",
                point_id=point_id_from_saasplug_id(result.get("saasPlugId", "")),
                user_id=result.get("userId"),
                event_key=f"reservation:{result.get('reservationId')}",
                event_time=result.get("reservationEndTime"),
            )
    return result


@app.get("/api/v1/reservations")
def list_reservations(
    userId: Optional[int] = Query(None),
    provider: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    authorization: str = Header(...),
) -> Any:
    claims = validate_token(authorization)
    role = claims.get("role")
    if role == "ev_user":
        if userId is not None and userId != claims.get("userId"):
            raise HTTPException(403, "EV users can only list their own reservations")
        userId = claims["userId"]
    elif role == "provider":
        provider_name = provider_name_for_claims(claims)
        if provider is not None and provider != provider_name:
            raise HTTPException(403, "Providers can only list their own reservations")
        provider = provider_name
    elif role != "operator":
        raise HTTPException(403, "Unsupported role for reservation access")

    reservations = call_reservation("GET", "/api/v1/reservations", query={
        "userId": userId, "provider": provider, "status": status,
    })

    # Enrich with EV user contact info for providers and operators
    if role in ("provider", "operator") and isinstance(reservations, list):
        reservations = enrich_reservations_with_user_info(reservations)

    return reservations


# ── Analytics (UC04, UC06) ───────────────────────────────────

@app.get("/api/v1/analytics/providers/{providerId}")
def get_provider_analytics(
    providerId: int,
    authorization: str = Header(...),
) -> Any:
    claims = validate_token(authorization)
    require_role(claims, "provider", "operator")
    enforce_provider_id_access(claims, providerId)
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

@app.get("/api/v1/invoices")
def list_invoices(
    authorization: str = Header(...),
    paid: Optional[bool] = Query(None),
    sort: str = Query("newest"),
) -> Any:
    claims = validate_token(authorization)
    require_role(claims, "operator")
    return call_analytics("GET", "/api/v1/invoices", query={"paid": paid, "sort": sort})


@app.get("/api/v1/invoices/providers/{providerId}")
def list_provider_invoices(
    providerId: int,
    authorization: str = Header(...),
    paid: Optional[bool] = Query(None),
    sort: str = Query("newest"),
) -> Any:
    claims = validate_token(authorization)
    require_role(claims, "provider", "operator")
    enforce_provider_id_access(claims, providerId)
    return call_analytics("GET", f"/api/v1/invoices/providers/{providerId}",
                          query={"paid": paid, "sort": sort})


@app.get("/api/v1/invoices/{invoiceId}")
def get_invoice(invoiceId: int, authorization: str = Header(...)) -> Any:
    claims = validate_token(authorization)
    require_role(claims, "provider", "operator")
    invoice = call_analytics("GET", f"/api/v1/invoices/{invoiceId}")
    enforce_provider_id_access(claims, invoice.get("providerId"))
    return invoice


@app.post("/api/v1/invoices/generate", status_code=201)
def generate_invoice(req: InvoiceGenerateRequest, authorization: str = Header(...)) -> Any:
    claims = validate_token(authorization)
    require_role(claims, "provider", "operator")
    enforce_provider_id_access(claims, req.providerId)
    sync_completed_reservations_for_invoice(req.providerId, req.periodStartDate, req.periodEndDate)
    return call_analytics("POST", "/api/v1/invoices/generate", req.model_dump())


@app.post("/api/v1/payments/invoices/{invoiceId}")
def pay_invoice(invoiceId: int, authorization: str = Header(...)) -> Any:
    claims = validate_token(authorization)
    require_role(claims, "provider")
    invoice = call_analytics("GET", f"/api/v1/invoices/{invoiceId}")
    enforce_provider_id_access(claims, invoice.get("providerId"))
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
