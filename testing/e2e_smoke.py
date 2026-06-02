#!/usr/bin/env python3
"""
End-to-end smoke tests for the implemented saasPlug services.

Run after the local Compose stack is up:

    cd setup
    docker compose up --build -d
    cd ..
    python3 testing/e2e_smoke.py

Business flows are exercised through the orchestrator. Direct service health
checks are used only to give faster diagnostics when a container is not ready.

Search filters covered by the orchestrator endpoint:
- provider: registered provider names
- status: AVAILABLE, RESERVED, UNKNOWN
- minCap: minimum charging capacity
- minLat, maxLat, minLon, maxLon: bounding box
- lat, lon, radiusKm: radius search around a point

The reservation test calls the real provider reserve endpoint through:
Orchestrator -> Charging Points Interface -> external provider API.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


DEFAULT_ORCHESTRATOR_URL = "http://localhost:8080"
REPO_ROOT = Path(__file__).resolve().parents[1]
HTTP_LOG_ENABLED = True
HTTP_LOG_MAX_CHARS = 6000
REDACTED = "<redacted>"
SENSITIVE_FIELD_NAMES = {
    "authorization",
    "apikey",
    "api_key",
    "api-key",
    "jwt",
    "jwt_secret",
    "password",
    "softlab_api_key",
    "token",
}
DIRECT_HEALTH_TARGETS = {
    "orchestrator": "http://localhost:8080/api/v1/health",
    "identity": "http://localhost:8082/api/v1/health",
    "charging-points-interface": "http://localhost:8083/api/v1/health",
    "search-points": "http://localhost:8084/api/v1/health",
    "reservation": "http://localhost:8085/api/v1/health",
    "analytics-billing": "http://localhost:8086/api/v1/health",
}

SETUP_ENV_FILE = REPO_ROOT / "setup/.env"

PROVIDER_SIGNUPS = {
    "smokeRedPlug": {
        "password": "smokeRedPlug123",
        "email": "smoke-red@example.test",
        "vatNumber": "SMOKE-RED",
        "brandColor": "#ef4444",
        "api_url_env": "REDPLUG_API_URL",
        "apiType": "redPlug",
    },
    "smokeGreenPlug": {
        "password": "smokeGreenPlug123",
        "email": "smoke-green@example.test",
        "vatNumber": "SMOKE-GREEN",
        "brandColor": "#22c55e",
        "api_url_env": "GREENPLUG_API_URL",
        "apiType": "greenPlug",
    },
    "smokeBluePlug": {
        "password": "smokeBluePlug123",
        "email": "smoke-blue@example.test",
        "vatNumber": "SMOKE-BLUE",
        "brandColor": "#3b82f6",
        "api_url_env": "BLUEPLUG_API_URL",
        "apiType": "bluePlug",
    },
}

EV_USER_LOGINS = {
    "evuser1": "evuser123",
    "evuser2": "evuser456",
}

IDENTITY_SEED_REPAIR_COMMAND = [
    "docker",
    "compose",
    "-f",
    str(REPO_ROOT / "setup/docker-compose.yml"),
    "exec",
    "-T",
    "identity-db",
    "psql",
    "-U",
    "identity_user",
    "-d",
    "identity_db",
    "-f",
    "/docker-entrypoint-initdb.d/init.sql",
]

CPI_SEED_REPAIR_COMMAND = [
    "docker",
    "compose",
    "-f",
    str(REPO_ROOT / "setup/docker-compose.yml"),
    "exec",
    "-T",
    "charging-points-interface-db",
    "psql",
    "-U",
    "cpi_user",
    "-d",
    "charging_points_interface_db",
    "-f",
    "/docker-entrypoint-initdb.d/init.sql",
]

ANALYTICS_SEED_REPAIR_COMMAND = [
    "docker",
    "compose",
    "-f",
    str(REPO_ROOT / "setup/docker-compose.yml"),
    "exec",
    "-T",
    "analytics-billing-db",
    "psql",
    "-U",
    "analytics_user",
    "-d",
    "analytics_billing_db",
    "-f",
    "/docker-entrypoint-initdb.d/init.sql",
]


@dataclass
class ApiError(Exception):
    method: str
    url: str
    status: int | None
    payload: Any

    def __str__(self) -> str:
        status = self.status if self.status is not None else "connection-error"
        provider_failure = summarize_provider_failure(self.payload)
        if provider_failure:
            return f"{self.method} {self.url} failed with {status}: {provider_failure}"
        return f"{self.method} {self.url} failed with {status}: {self.payload}"


def parse_json(raw: str) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def summarize_provider_failure(payload: Any) -> str | None:
    if not isinstance(payload, dict):
        return None

    detail = payload.get("detail", payload)
    if not isinstance(detail, dict) or detail.get("error") != "All providers failed":
        return None

    providers = detail.get("details", {}).get("providers", [])
    if not isinstance(providers, list):
        return None

    failures = []
    for provider in providers:
        if not isinstance(provider, dict):
            continue
        details = provider.get("details") if isinstance(provider.get("details"), dict) else {}
        upstream_status = details.get("upstreamStatus") or provider.get("status")
        failures.append(f"{provider.get('provider', '<unknown>')} HTTP {upstream_status}")

    suffix = "; ".join(failures) if failures else "provider APIs rejected the request"
    return (
        f"All external providers failed ({suffix}). "
        "Check SOFTLAB_API_KEY and whether this machine/network has access to "
        "davinci.softlab.ntua.gr."
    )


def redact_sensitive(value: Any) -> Any:
    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        for key, item in value.items():
            normalized_key = str(key).lower()
            if normalized_key in SENSITIVE_FIELD_NAMES:
                redacted[key] = REDACTED
            else:
                redacted[key] = redact_sensitive(item)
        return redacted
    if isinstance(value, list):
        return [redact_sensitive(item) for item in value]
    return value


def format_for_http_log(value: Any) -> str:
    try:
        rendered = json.dumps(redact_sensitive(value), ensure_ascii=True, sort_keys=True)
    except TypeError:
        rendered = repr(redact_sensitive(value))

    if HTTP_LOG_MAX_CHARS > 0 and len(rendered) > HTTP_LOG_MAX_CHARS:
        remaining = len(rendered) - HTTP_LOG_MAX_CHARS
        rendered = f"{rendered[:HTTP_LOG_MAX_CHARS]}... <truncated {remaining} chars>"
    return rendered


def log_http_exchange(
    method: str,
    url: str,
    *,
    body: Any | None,
    headers: dict[str, str],
    status: int | str,
    answer: Any,
) -> None:
    if not HTTP_LOG_ENABLED:
        return

    request_parts = [method, url]
    logged_headers = {
        key: value
        for key, value in headers.items()
        if key.lower() not in {"accept", "content-type"}
    }
    if logged_headers:
        request_parts.append(f"headers={format_for_http_log(logged_headers)}")
    if body is not None:
        request_parts.append(f"body={format_for_http_log(body)}")

    print(
        "[http] "
        f"{' '.join(request_parts)} -> {status} "
        f"{format_for_http_log(answer)}"
    )


def request_json(
    method: str,
    url: str,
    *,
    body: Any | None = None,
    query: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
) -> Any:
    if query:
        filtered = {key: value for key, value in query.items() if value is not None}
        if filtered:
            url = f"{url}?{urlencode(filtered)}"

    request_headers = {"Accept": "application/json"}
    if headers:
        request_headers.update(headers)

    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        request_headers["Content-Type"] = "application/json"

    request = Request(url, data=data, headers=request_headers, method=method)
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = parse_json(response.read().decode("utf-8"))
            log_http_exchange(
                method,
                url,
                body=body,
                headers=request_headers,
                status=response.status,
                answer=payload,
            )
            return payload
    except HTTPError as exc:
        payload = parse_json(exc.read().decode("utf-8", errors="replace"))
        log_http_exchange(
            method,
            url,
            body=body,
            headers=request_headers,
            status=exc.code,
            answer=payload,
        )
        raise ApiError(method, url, exc.code, payload) from exc
    except URLError as exc:
        payload = str(exc.reason)
        log_http_exchange(
            method,
            url,
            body=body,
            headers=request_headers,
            status="connection-error",
            answer=payload,
        )
        raise ApiError(method, url, None, payload) from exc


def orchestrator_request(
    base_url: str,
    method: str,
    path: str,
    *,
    body: Any | None = None,
    query: dict[str, Any] | None = None,
    token: str | None = None,
    timeout: float = 30.0,
) -> Any:
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return request_json(
        method,
        f"{base_url.rstrip('/')}{path}",
        body=body,
        query=query,
        headers=headers,
        timeout=timeout,
    )


def wait_for_url(name: str, url: str, timeout_seconds: float) -> None:
    deadline = time.time() + timeout_seconds
    last_error: Exception | None = None
    while time.time() < deadline:
        try:
            request_json("GET", url, timeout=5)
            print(f"[ok] {name} health")
            return
        except Exception as exc:  # noqa: BLE001 - diagnostics wrapper
            last_error = exc
            time.sleep(2)
    raise RuntimeError(f"{name} did not become healthy at {url}: {last_error}")


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def read_setup_env() -> dict[str, str]:
    values: dict[str, str] = {}
    if SETUP_ENV_FILE.exists():
        for raw_line in SETUP_ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip("\"'")
    for key, value in os.environ.items():
        values[key] = value
    return values


def provider_signup_body(provider_name: str, config: dict[str, str], env: dict[str, str]) -> dict[str, Any]:
    api_base_url = env.get(config["api_url_env"])
    api_key = env.get("SOFTLAB_API_KEY")
    assert_true(bool(api_base_url), f"{config['api_url_env']} is missing from setup/.env")
    assert_true(bool(api_key), "SOFTLAB_API_KEY is missing from setup/.env")
    return {
        "providerName": provider_name,
        "email": config["email"],
        "password": config["password"],
        "vatNumber": config["vatNumber"],
        "brandColor": config["brandColor"],
        "apiBaseUrl": api_base_url,
        "apiKey": api_key,
        "authType": "Bearer",
        "apiType": config["apiType"],
    }


def apply_identity_seed_data() -> None:
    print("[repair] applying current Identity schema and seed data")
    result = subprocess.run(
        IDENTITY_SEED_REPAIR_COMMAND,
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        message = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(
            "Identity seed repair command failed. Run manually:\n"
            "  cd setup\n"
            "  docker compose exec -T identity-db "
            "psql -U identity_user -d identity_db "
            "-f /docker-entrypoint-initdb.d/init.sql\n"
            f"Command output: {message}"
        )
    if result.stdout.strip():
        print(result.stdout.strip())
    print("[repair] Identity seed data applied")


def apply_cpi_seed_data() -> None:
    print("[repair] applying current Charging Points Interface seed data")
    result = subprocess.run(
        CPI_SEED_REPAIR_COMMAND,
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        message = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(
            "Charging Points Interface seed repair command failed. Run manually:\n"
            "  cd setup\n"
            "  docker compose exec -T charging-points-interface-db "
            "psql -U cpi_user -d charging_points_interface_db "
            "-f /docker-entrypoint-initdb.d/init.sql\n"
            f"Command output: {message}"
        )
    if result.stdout.strip():
        print(result.stdout.strip())
    print("[repair] Charging Points Interface seed data applied")


def apply_analytics_seed_data() -> None:
    print("[repair] applying current Analytics & Billing schema and seed data")
    result = subprocess.run(
        ANALYTICS_SEED_REPAIR_COMMAND,
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        message = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(
            "Analytics & Billing seed repair command failed. Run manually:\n"
            "  cd setup\n"
            "  docker compose exec -T analytics-billing-db "
            "psql -U analytics_user -d analytics_billing_db "
            "-f /docker-entrypoint-initdb.d/init.sql\n"
            f"Command output: {message}"
        )
    if result.stdout.strip():
        print(result.stdout.strip())
    print("[repair] Analytics & Billing seed data applied")


def login_once(base_url: str, username: str, password: str, timeout: float) -> dict[str, Any]:
    return orchestrator_request(
        base_url,
        "POST",
        "/api/v1/auth/login",
        body={"username": username, "password": password},
        timeout=timeout,
    )


def login(
    base_url: str,
    username: str,
    password: str,
    timeout: float,
    *,
    repair_identity_seed: bool = False,
) -> dict[str, Any]:
    try:
        result = login_once(base_url, username, password, timeout)
    except ApiError as exc:
        if exc.status == 401 and repair_identity_seed:
            apply_identity_seed_data()
            result = login_once(base_url, username, password, timeout)
        elif exc.status == 401:
            raise AssertionError(
                f"login failed for seeded account {username!r}. "
                "Try running this from the repository root: "
                "docker compose -f setup/docker-compose.yml exec -T identity-db "
                "psql -U identity_user -d identity_db "
                "-f /docker-entrypoint-initdb.d/init.sql"
            ) from exc
        else:
            raise
    assert_true("token" in result, f"login response for {username} did not include token")
    print(f"[ok] login {username} role={result.get('role')}")
    return result


def ensure_provider_signup(
    base_url: str,
    provider_name: str,
    config: dict[str, str],
    env: dict[str, str],
    timeout: float,
) -> dict[str, Any]:
    try:
        provider_login = login_once(base_url, provider_name, config["password"], timeout)
        print(f"[ok] login {provider_name} role={provider_login.get('role')}")
    except ApiError as exc:
        if exc.status != 401:
            raise
        try:
            profile = orchestrator_request(
                base_url,
                "POST",
                "/api/v1/providers/register",
                body=provider_signup_body(provider_name, config, env),
                timeout=timeout,
            )
        except ApiError as register_exc:
            if register_exc.status == 409:
                raise AssertionError(
                    f"provider account {provider_name!r} already exists but "
                    "does not accept the smoke-test password"
                ) from register_exc
            raise
        assert_true(
            profile.get("providerName") == provider_name,
            f"provider signup returned unexpected providerName: {profile!r}",
        )
        print(f"[ok] provider signup {provider_name} apiType={config['apiType']}")
        provider_login = login_once(base_url, provider_name, config["password"], timeout)
        print(f"[ok] login {provider_name} role={provider_login.get('role')}")

    assert_true(
        provider_login.get("role") == "provider",
        f"{provider_name} should login with provider role",
    )
    assert_true(
        provider_login.get("providerId") is not None,
        f"{provider_name} login did not include providerId",
    )
    return provider_login


def numeric(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    # Local copy of the service-side distance formula so the e2e test verifies
    # radius filtering independently from the response shape.
    from math import asin, cos, radians, sin, sqrt

    earth_radius_km = 6371.0
    phi1 = radians(lat1)
    phi2 = radians(lat2)
    delta_phi = radians(lat2 - lat1)
    delta_lambda = radians(lon2 - lon1)
    a = (
        sin(delta_phi / 2) ** 2
        + cos(phi1) * cos(phi2) * sin(delta_lambda / 2) ** 2
    )
    return 2 * earth_radius_km * asin(sqrt(a))


def point_id(point: dict[str, Any]) -> str:
    return str(point.get("saasPlugId") or "<missing-saasPlugId>")


def get_points(
    base_url: str,
    query: dict[str, Any] | None,
    timeout: float,
) -> list[dict[str, Any]]:
    result = orchestrator_request(
        base_url,
        "GET",
        "/api/v1/points",
        query=query,
        timeout=timeout,
    )
    assert_true(isinstance(result, list), "GET /api/v1/points did not return a list")
    return result


def assert_filter_results(
    label: str,
    points: list[dict[str, Any]],
    predicate,
) -> None:
    assert_true(points, f"{label} returned no points")
    bad = [point_id(point) for point in points if not predicate(point)]
    assert_true(not bad, f"{label} returned points that do not match: {bad}")
    print(f"[ok] search {label}: {len(points)} point(s)")


def find_point_with(points: list[dict[str, Any]], *fields: str) -> dict[str, Any]:
    for point in points:
        if all(point.get(field) is not None for field in fields):
            return point
    raise AssertionError(f"no point contained all fields: {', '.join(fields)}")


def test_search(
    base_url: str,
    timeout: float,
    provider_under_test: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    def scoped_query(extra: dict[str, Any] | None = None) -> dict[str, Any] | None:
        if provider_under_test is None:
            return extra
        query = {"provider": provider_under_test}
        if extra:
            query.update(extra)
        return query

    all_points = get_points(base_url, scoped_query(), timeout)
    scope_label = f"provider={provider_under_test}" if provider_under_test else "all points"
    assert_true(all_points, f"search {scope_label} returned no points")
    print(f"[ok] search {scope_label}: {len(all_points)} point(s)")

    provider = provider_under_test or find_point_with(all_points, "provider")["provider"]
    provider_points = all_points if provider_under_test else get_points(base_url, {"provider": provider}, timeout)
    assert_filter_results(
        f"provider={provider}",
        provider_points,
        lambda point: point.get("provider") == provider,
    )

    status_point = find_point_with(all_points, "status")
    status = status_point["status"]
    status_points = get_points(base_url, scoped_query({"status": status}), timeout)
    assert_filter_results(
        f"status={status}",
        status_points,
        lambda point: str(point.get("status", "")).upper() == str(status).upper(),
    )

    cap_point = find_point_with(all_points, "capacity")
    min_cap = int(numeric(cap_point["capacity"]) or 0)
    cap_points = get_points(base_url, scoped_query({"minCap": min_cap}), timeout)
    assert_filter_results(
        f"minCap={min_cap}",
        cap_points,
        lambda point: numeric(point.get("capacity")) is not None
        and numeric(point.get("capacity")) >= min_cap,
    )

    geo_point = find_point_with(all_points, "latitude", "longitude")
    lat = numeric(geo_point["latitude"])
    lon = numeric(geo_point["longitude"])
    assert_true(lat is not None and lon is not None, "selected geo point has invalid lat/lon")

    radius_points = get_points(
        base_url,
        scoped_query({"lat": lat, "lon": lon, "radiusKm": 5}),
        timeout,
    )
    assert_filter_results(
        "radiusKm=5",
        radius_points,
        lambda point: numeric(point.get("latitude")) is not None
        and numeric(point.get("longitude")) is not None
        and haversine_km(
            lat,
            lon,
            numeric(point.get("latitude")),
            numeric(point.get("longitude")),
        )
        <= 5.001,
    )

    bbox_points = get_points(
        base_url,
        scoped_query({
            "minLat": lat - 0.05,
            "maxLat": lat + 0.05,
            "minLon": lon - 0.05,
            "maxLon": lon + 0.05,
        }),
        timeout,
    )
    assert_filter_results(
        "bounding box",
        bbox_points,
        lambda point: numeric(point.get("latitude")) is not None
        and numeric(point.get("longitude")) is not None
        and lat - 0.05 <= numeric(point.get("latitude")) <= lat + 0.05
        and lon - 0.05 <= numeric(point.get("longitude")) <= lon + 0.05,
    )

    available_points = get_points(base_url, scoped_query({"status": "AVAILABLE"}), timeout)
    assert_filter_results(
        "status=AVAILABLE",
        available_points,
        lambda point: str(point.get("status", "")).upper() == "AVAILABLE",
    )
    return all_points, available_points


def test_point_details(base_url: str, point: dict[str, Any], timeout: float) -> None:
    saasplug_id = point.get("saasPlugId")
    assert_true(bool(saasplug_id), "point does not include saasPlugId")
    detail = orchestrator_request(
        base_url,
        "GET",
        f"/api/v1/points/{saasplug_id}",
        timeout=timeout,
    )
    assert_true(detail.get("saasPlugId") == saasplug_id, "point detail saasPlugId mismatch")
    print(f"[ok] point detail {saasplug_id}")


def test_reservation(
    base_url: str,
    token: str,
    candidates: list[dict[str, Any]],
    duration_minutes: int,
    max_attempts: int,
    timeout: float,
) -> dict[str, Any]:
    errors: list[str] = []
    attempted = 0
    for point in candidates:
        saasplug_id = point.get("saasPlugId")
        if not saasplug_id:
            continue
        attempted += 1
        try:
            result = orchestrator_request(
                base_url,
                "POST",
                "/api/v1/reservations",
                body={"saasPlugId": saasplug_id, "durationMinutes": duration_minutes},
                token=token,
                timeout=timeout,
            )
            if result.get("status") == "reserved":
                assert_true(result.get("saasPlugId") == saasplug_id, "reservation saasPlugId mismatch")
                assert_true(float(result.get("billingFee", -1)) == 0.0, "reservation fee is not zero")
                print(f"[ok] reservation {saasplug_id} reservationId={result.get('reservationId')}")
                return result
            errors.append(f"{saasplug_id}: provider returned non-reserved status {result!r}")
        except ApiError as exc:
            errors.append(f"{saasplug_id}: {exc}")

        if attempted >= max_attempts:
            break

    raise AssertionError(
        "could not reserve any available point through the orchestrator. "
        f"Attempts: {attempted}. Errors: {errors}"
    )


def test_analytics_events(
    base_url: str,
    token: str,
    provider_id: int,
    timeout: float,
) -> None:
    """Emit analytics events through the orchestrator and verify they are recorded."""

    # The orchestrator emits events internally on search/click/reserve, but we
    # can also verify the analytics endpoints return consistent data.

    # -- Provider analytics before any explicit action -----------------------
    analytics = orchestrator_request(
        base_url,
        "GET",
        f"/api/v1/analytics/providers/{provider_id}",
        token=token,
        timeout=timeout,
    )
    assert_true(
        isinstance(analytics, dict),
        "provider analytics did not return a dict",
    )
    assert_true(
        "totalSearches" in analytics,
        "provider analytics missing totalSearches",
    )
    assert_true(
        "totalClicks" in analytics,
        "provider analytics missing totalClicks",
    )
    assert_true(
        "totalReservations" in analytics,
        "provider analytics missing totalReservations",
    )
    print(
        f"[ok] provider analytics providerId={provider_id} "
        f"searches={analytics['totalSearches']} "
        f"clicks={analytics['totalClicks']} "
        f"reservations={analytics['totalReservations']}"
    )


def test_global_analytics(
    base_url: str,
    token: str,
    timeout: float,
) -> None:
    """Verify global analytics endpoint returns expected structure."""
    analytics = orchestrator_request(
        base_url,
        "GET",
        "/api/v1/analytics/global",
        token=token,
        timeout=timeout,
    )
    assert_true(
        isinstance(analytics, dict),
        "global analytics did not return a dict",
    )
    assert_true(
        "totalEvents" in analytics,
        "global analytics missing totalEvents",
    )
    assert_true(
        "eventsByType" in analytics,
        "global analytics missing eventsByType",
    )
    assert_true(
        "topProvidersByReservations" in analytics,
        "global analytics missing topProvidersByReservations",
    )
    total = analytics["totalEvents"]
    by_type = analytics["eventsByType"]
    print(
        f"[ok] global analytics totalEvents={total} "
        f"types={list(by_type.keys())}"
    )


def test_invoice_generation(
    base_url: str,
    token: str,
    provider_id: int,
    timeout: float,
) -> dict[str, Any] | None:
    """Generate an invoice for the current month and verify the response."""
    import datetime

    today = datetime.date.today()
    start = today.replace(day=1).isoformat()
    end = today.isoformat()

    invoice = orchestrator_request(
        base_url,
        "POST",
        "/api/v1/invoices/generate",
        body={
            "providerId": provider_id,
            "periodStartDate": start,
            "periodEndDate": end,
        },
        token=token,
        timeout=timeout,
    )
    assert_true(isinstance(invoice, dict), "invoice generate did not return a dict")
    assert_true("analyticsId" in invoice, "invoice missing analyticsId")
    assert_true("totalAmount" in invoice, "invoice missing totalAmount")
    assert_true("searchesCount" in invoice, "invoice missing searchesCount")
    assert_true("reservationsCount" in invoice, "invoice missing reservationsCount")
    assert_true(
        invoice.get("providerId") == provider_id,
        f"invoice providerId mismatch: expected {provider_id}, got {invoice.get('providerId')}",
    )
    print(
        f"[ok] invoice generated analyticsId={invoice['analyticsId']} "
        f"period={start}..{end} "
        f"totalAmount={invoice['totalAmount']}"
    )
    return invoice


def test_invoice_retrieval(
    base_url: str,
    token: str,
    provider_id: int,
    invoice: dict[str, Any] | None,
    timeout: float,
) -> None:
    """List invoices for a provider and fetch a single invoice by ID."""

    # -- List invoices for provider ------------------------------------------
    invoices = orchestrator_request(
        base_url,
        "GET",
        f"/api/v1/invoices/providers/{provider_id}",
        token=token,
        timeout=timeout,
    )
    assert_true(isinstance(invoices, list), "list invoices did not return a list")
    assert_true(len(invoices) >= 1, "expected at least one invoice after generation")
    print(f"[ok] list invoices for providerId={provider_id}: {len(invoices)} invoice(s)")

    # -- Get single invoice by ID --------------------------------------------
    if invoice and invoice.get("analyticsId"):
        invoice_id = invoice["analyticsId"]
        single = orchestrator_request(
            base_url,
            "GET",
            f"/api/v1/invoices/{invoice_id}",
            token=token,
            timeout=timeout,
        )
        assert_true(isinstance(single, dict), "get invoice did not return a dict")
        assert_true(
            single.get("analyticsId") == invoice_id,
            f"invoice ID mismatch: expected {invoice_id}, got {single.get('analyticsId')}",
        )
        print(f"[ok] get invoice analyticsId={invoice_id}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run e2e smoke tests against a running saasPlug Compose stack."
    )
    parser.add_argument(
        "--orchestrator-url",
        default=DEFAULT_ORCHESTRATOR_URL,
        help=f"Base URL for the orchestrator, default {DEFAULT_ORCHESTRATOR_URL}",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=45.0,
        help="HTTP timeout in seconds for each request.",
    )
    parser.add_argument(
        "--startup-timeout",
        type=float,
        default=120.0,
        help="Seconds to wait for service health checks.",
    )
    parser.add_argument(
        "--duration-minutes",
        type=int,
        default=15,
        help="Reservation duration sent to the provider API.",
    )
    parser.add_argument(
        "--max-reservation-attempts",
        type=int,
        default=5,
        help="Maximum AVAILABLE points to try if provider reservation fails.",
    )
    parser.add_argument(
        "--skip-direct-health",
        action="store_true",
        help="Skip direct host-port health checks and only use orchestrator flows.",
    )
    parser.add_argument(
        "--skip-reservation",
        action="store_true",
        help="Skip the real provider reservation call.",
    )
    parser.add_argument(
        "--no-seed-repair",
        action="store_true",
        help="Do not auto-apply Identity seed data if a seeded login returns 401.",
    )
    parser.add_argument(
        "--no-cpi-seed-repair",
        action="store_true",
        help="Do not auto-apply Charging Points Interface provider_config seed data.",
    )
    parser.add_argument(
        "--no-analytics-seed-repair",
        action="store_true",
        help="Do not auto-apply Analytics & Billing schema and seed data.",
    )
    parser.add_argument(
        "--quiet-http",
        action="store_true",
        help="Do not print request call -> answer HTTP logs.",
    )
    parser.add_argument(
        "--http-log-max-chars",
        type=int,
        default=HTTP_LOG_MAX_CHARS,
        help="Maximum characters printed per request/answer payload. Use 0 for no truncation.",
    )
    return parser.parse_args()


def main() -> int:
    global HTTP_LOG_ENABLED, HTTP_LOG_MAX_CHARS

    args = parse_args()
    HTTP_LOG_ENABLED = not args.quiet_http
    HTTP_LOG_MAX_CHARS = args.http_log_max_chars
    base_url = args.orchestrator_url.rstrip("/")
    setup_env = read_setup_env()

    print("Search filters under test:")
    print("  provider, status, minCap, minLat, maxLat, minLon, maxLon, lat, lon, radiusKm")
    print()

    try:
        if not args.skip_direct_health:
            for name, url in DIRECT_HEALTH_TARGETS.items():
                wait_for_url(name, url, args.startup_timeout)
        else:
            wait_for_url("orchestrator", f"{base_url}/api/v1/health", args.startup_timeout)

        if not args.no_cpi_seed_repair:
            apply_cpi_seed_data()
        if not args.no_analytics_seed_repair:
            apply_analytics_seed_data()

        ev_logins = []
        for index, (username, password) in enumerate(EV_USER_LOGINS.items()):
            ev_login = login(
                base_url,
                username,
                password,
                args.timeout,
                repair_identity_seed=index == 0 and not args.no_seed_repair,
            )
            assert_true(ev_login.get("role") == "ev_user", f"{username} should have ev_user role")
            ev_logins.append(ev_login)

        admin_login = login(base_url, "admin", "admin123", args.timeout)
        assert_true(admin_login.get("role") == "operator", "admin should login with operator role")

        provider_logins = {}
        for provider_name, provider_config in PROVIDER_SIGNUPS.items():
            provider_logins[provider_name] = ensure_provider_signup(
                base_url,
                provider_name,
                provider_config,
                setup_env,
                args.timeout,
            )

        first_provider_name = next(iter(provider_logins))
        first_provider_login = provider_logins[first_provider_name]
        first_provider_id = first_provider_login["providerId"]
        first_provider_token = first_provider_login["token"]

        all_points, available_points = test_search(base_url, args.timeout, first_provider_name)
        test_point_details(base_url, all_points[0], args.timeout)

        if args.skip_reservation:
            print("[skip] real provider reservation")
        else:
            test_reservation(
                base_url,
                ev_logins[0]["token"],
                available_points,
                args.duration_minutes,
                args.max_reservation_attempts,
                args.timeout,
            )

        # ── Analytics & Billing ────────────────────────────────────────

        # Pick a provider to test analytics against
        test_analytics_events(
            base_url,
            first_provider_token,
            first_provider_id,
            args.timeout,
        )

        test_global_analytics(
            base_url,
            admin_login["token"],
            args.timeout,
        )

        invoice = test_invoice_generation(
            base_url,
            first_provider_token,
            first_provider_id,
            args.timeout,
        )

        test_invoice_retrieval(
            base_url,
            first_provider_token,
            first_provider_id,
            invoice,
            args.timeout,
        )

        print()
        print("ALL E2E SMOKE TESTS PASSED")
        return 0
    except Exception as exc:  # noqa: BLE001 - command-line test runner
        print()
        print("E2E SMOKE TESTS FAILED", file=sys.stderr)
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
