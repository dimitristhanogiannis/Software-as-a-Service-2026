import json
import os
from threading import Lock
from time import monotonic
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode
from urllib.request import Request, urlopen

import uvicorn
from fastapi import FastAPI, Request as FastAPIRequest
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:
    psycopg = None
    dict_row = None


PORT = int(os.getenv("PORT", "8080"))
TIMEOUT_SECONDS = float(os.getenv("PROVIDER_TIMEOUT_SECONDS", "10"))
CACHE_TTL_SECONDS = int(os.getenv("CACHE_TTL_SECONDS", "60"))
PROVIDER_LIST_CACHE_TTL_SECONDS = float(os.getenv("PROVIDER_LIST_CACHE_TTL_SECONDS", "5"))
POINT_DETAIL_CACHE_TTL_SECONDS = float(os.getenv("POINT_DETAIL_CACHE_TTL_SECONDS", "3"))
SOFTLAB_API_KEY = os.getenv("SOFTLAB_API_KEY", "")
DATABASE_URL = os.getenv("DATABASE_URL", "")

PROVIDERS = {
    "redPlug": {
        "base_url": os.getenv(
            "REDPLUG_API_URL",
            "https://davinci.softlab.ntua.gr/saas26/redPlug/api",
        ).rstrip("/"),
        "list_path": "/points",
    },
    "greenPlug": {
        "base_url": os.getenv(
            "GREENPLUG_API_URL",
            "https://davinci.softlab.ntua.gr/saas26/greenPlug/api",
        ).rstrip("/"),
        "list_path": "/chargingPoints",
    },
    "bluePlug": {
        "base_url": os.getenv(
            "BLUEPLUG_API_URL",
            "https://davinci.softlab.ntua.gr/saas26/bluePlug/api",
        ).rstrip("/"),
        "list_path": "/locations",
    },
}

PROVIDER_ENDPOINTS = {
    "redPlug": {"list_path": "/points"},
    "greenPlug": {"list_path": "/chargingPoints"},
    "bluePlug": {"list_path": "/locations"},
}

_provider_list_cache: dict[str, tuple[float, Any]] = {}
_provider_list_locks: dict[str, Lock] = {}
_provider_list_locks_guard = Lock()
_point_detail_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_point_detail_locks: dict[str, Lock] = {}
_point_detail_locks_guard = Lock()


class ApiError(Exception):
    def __init__(self, status_code: int, message: str, details: Any | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.details = details


app = FastAPI(title="Charging Points Interface Service", version="1.0.0")


@app.exception_handler(ApiError)
async def handle_api_error(_request: FastAPIRequest, exc: ApiError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": exc.message, "details": exc.details},
    )


@app.exception_handler(ValueError)
async def handle_value_error(_request: FastAPIRequest, exc: ValueError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"error": str(exc)})


@app.exception_handler(StarletteHTTPException)
async def handle_http_error(_request: FastAPIRequest, exc: StarletteHTTPException) -> JSONResponse:
    if exc.status_code == 404:
        return JSONResponse(status_code=404, content={"error": "Not found"})
    return JSONResponse(status_code=exc.status_code, content={"error": str(exc.detail)})


@app.exception_handler(Exception)
async def handle_unexpected_error(_request: FastAPIRequest, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content={"error": "Internal server error", "details": str(exc)},
    )


def db_connect():
    if not DATABASE_URL:
        return None
    if psycopg is None or dict_row is None:
        print("Warning: psycopg is not installed; running without CPI DB integration")
        return None
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def resolve_provider_api_type(provider_name: str, api_type: str | None = None) -> str:
    resolved = api_type or provider_name
    if resolved not in PROVIDER_ENDPOINTS:
        allowed = ", ".join(sorted(PROVIDER_ENDPOINTS))
        raise ApiError(400, f"Invalid provider API type. Must be one of: {allowed}")
    return resolved


def ensure_provider_config_schema(connection) -> None:
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE provider_config ADD COLUMN IF NOT EXISTS api_type VARCHAR(50)")


def load_provider_configs() -> dict[str, dict[str, Any]]:
    configs = {
        provider: {
            "base_url": config["base_url"],
            "api_key": SOFTLAB_API_KEY,
            "auth_type": "Bearer",
            "is_active": True,
            "api_type": provider,
            "list_path": PROVIDER_ENDPOINTS[provider]["list_path"],
        }
        for provider, config in PROVIDERS.items()
    }

    try:
        connection = db_connect()
        if connection is None:
            return configs
        with connection:
            ensure_provider_config_schema(connection)
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT provider_name, base_url, api_key, auth_type, is_active, api_type
                    FROM provider_config
                    WHERE is_active = TRUE
                    """
                )
                rows = cursor.fetchall()
    except psycopg.Error as exc:
        print(f"Warning: could not load provider_config from DB: {exc}")
        return configs

    db_configs: dict[str, dict[str, Any]] = {}
    for row in rows:
        provider = row["provider_name"]
        try:
            api_type = resolve_provider_api_type(provider, row.get("api_type"))
        except ApiError:
            continue
        db_configs[provider] = {
            "base_url": row["base_url"].rstrip("/"),
            "api_key": row["api_key"] or SOFTLAB_API_KEY,
            "auth_type": row["auth_type"] or "Bearer",
            "is_active": row["is_active"],
            "api_type": api_type,
            "list_path": PROVIDER_ENDPOINTS[api_type]["list_path"],
        }
    return db_configs


def get_provider_config(provider: str) -> dict[str, Any]:
    configs = load_provider_configs()
    if provider not in configs:
        raise ApiError(400, f"Unknown or inactive provider: {provider}")
    return configs[provider]


def clear_provider_list_cache(provider: str | None = None) -> None:
    if provider is None:
        _provider_list_cache.clear()
        return
    _provider_list_cache.pop(provider, None)


def get_provider_list_lock(provider: str) -> Lock:
    with _provider_list_locks_guard:
        return _provider_list_locks.setdefault(provider, Lock())


def get_cached_provider_list(provider: str) -> Any | None:
    cached = _provider_list_cache.get(provider)
    if cached is None:
        return None
    cached_at, payload = cached
    if monotonic() - cached_at > PROVIDER_LIST_CACHE_TTL_SECONDS:
        clear_provider_list_cache(provider)
        return None
    return payload


def clear_point_detail_cache(saasplug_id: str | None = None, provider: str | None = None) -> None:
    if saasplug_id is not None:
        _point_detail_cache.pop(saasplug_id, None)
        return
    if provider is not None:
        prefix = f"{provider}-"
        for cached_id in list(_point_detail_cache):
            if cached_id.startswith(prefix):
                _point_detail_cache.pop(cached_id, None)
        return
    _point_detail_cache.clear()


def get_point_detail_lock(saasplug_id: str) -> Lock:
    with _point_detail_locks_guard:
        return _point_detail_locks.setdefault(saasplug_id, Lock())


def get_cached_point_detail(saasplug_id: str) -> dict[str, Any] | None:
    cached = _point_detail_cache.get(saasplug_id)
    if cached is None:
        return None
    cached_at, point = cached
    if monotonic() - cached_at > POINT_DETAIL_CACHE_TTL_SECONDS:
        clear_point_detail_cache(saasplug_id=saasplug_id)
        return None
    return point


def update_provider_last_checked(provider: str) -> None:
    try:
        connection = db_connect()
        if connection is None:
            return
        with connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE provider_config
                    SET last_checked_at = CURRENT_TIMESTAMP
                    WHERE provider_name = %s
                    """,
                    (provider,),
                )
    except psycopg.Error as exc:
        print(f"Warning: could not update provider last_checked_at: {exc}")


def parse_timestamp(value: Any) -> Any:
    if not value:
        return None
    return value


def cache_points(points: list[dict[str, Any]], raw_points_by_id: dict[str, Any]) -> None:
    if not points:
        return
    try:
        connection = db_connect()
        if connection is None:
            return
        with connection:
            with connection.cursor() as cursor:
                for point in points:
                    saasplug_id = point["saasPlugId"]
                    if saasplug_id not in raw_points_by_id:
                        continue
                    cursor.execute(
                        """
                        INSERT INTO cached_point(
                            pointid,
                            provider_name,
                            saasplug_id,
                            status,
                            lon,
                            lat,
                            cap,
                            price_per_kwh,
                            connector_type,
                            location_name,
                            address,
                            reservation_end_time,
                            cached_at,
                            raw_payload
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP, %s)
                        ON CONFLICT (provider_name, pointid) DO UPDATE
                        SET
                            saasplug_id = EXCLUDED.saasplug_id,
                            status = EXCLUDED.status,
                            lon = EXCLUDED.lon,
                            lat = EXCLUDED.lat,
                            cap = EXCLUDED.cap,
                            price_per_kwh = EXCLUDED.price_per_kwh,
                            connector_type = EXCLUDED.connector_type,
                            location_name = EXCLUDED.location_name,
                            address = EXCLUDED.address,
                            reservation_end_time = EXCLUDED.reservation_end_time,
                            cached_at = CURRENT_TIMESTAMP,
                            raw_payload = EXCLUDED.raw_payload
                        """,
                        (
                            str(point["originalId"]),
                            point["provider"],
                            saasplug_id,
                            point["status"],
                            point.get("longitude"),
                            point.get("latitude"),
                            point.get("capacity"),
                            point.get("pricePerKwh"),
                            point.get("connectorType"),
                            point.get("locationName"),
                            point.get("address"),
                            parse_timestamp(point.get("reservationEndTime")),
                            json.dumps(raw_points_by_id.get(saasplug_id), ensure_ascii=False),
                        ),
                    )
    except psycopg.Error as exc:
        print(f"Warning: could not cache points: {exc}")


def cached_row_to_point(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "saasPlugId": row["saasplug_id"],
        "originalId": int(row["pointid"]),
        "provider": row["provider_name"],
        "status": row["status"],
        "pricePerKwh": float(row["price_per_kwh"]) if row["price_per_kwh"] is not None else None,
        "capacity": row["cap"],
        "longitude": float(row["lon"]) if row["lon"] is not None else None,
        "latitude": float(row["lat"]) if row["lat"] is not None else None,
        "connectorType": row["connector_type"],
        "locationName": row["location_name"],
        "address": row["address"],
        "reservationEndTime": row["reservation_end_time"].isoformat() if row["reservation_end_time"] else None,
    }


def get_cached_points(provider_filter: str | None, status_filter: str | None) -> list[dict[str, Any]]:
    try:
        connection = db_connect()
        if connection is None:
            return []
        clauses = ["cached_at >= CURRENT_TIMESTAMP - (%s * INTERVAL '1 second')"]
        params: list[Any] = [CACHE_TTL_SECONDS]
        if provider_filter:
            clauses.append("provider_name = %s")
            params.append(provider_filter)
        if status_filter:
            clauses.append("status = %s")
            params.append(normalize_status(status_filter))
        where = " AND ".join(clauses)
        with connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    SELECT *
                    FROM cached_point
                    WHERE {where}
                    ORDER BY provider_name, pointid
                    """,
                    params,
                )
                return [cached_row_to_point(row) for row in cursor.fetchall()]
    except psycopg.Error as exc:
        print(f"Warning: could not read cached points: {exc}")
        return []


def normalize_status(value: Any) -> str:
    raw = str(value or "").strip().lower()
    if not raw:
        return "UNKNOWN"
    if any(term in raw for term in ("reserved", "held", "busy", "occupied", "unavailable")):
        return "RESERVED"
    if any(term in raw for term in ("available", "free", "idle", "open")):
        return "AVAILABLE"
    return "UNKNOWN"


def make_saasplug_id(provider: str, original_id: Any) -> str:
    return f"{provider}-{original_id}"


def parse_saasplug_id(saasplug_id: str) -> tuple[str, int]:
    provider, separator, original_id = saasplug_id.rpartition("-")
    if not separator or provider not in load_provider_configs():
        raise ApiError(400, "Invalid saasPlugId format")
    try:
        return provider, int(original_id)
    except ValueError as exc:
        raise ApiError(400, "Invalid saasPlugId point id") from exc


def provider_headers() -> dict[str, str]:
    return build_provider_headers(SOFTLAB_API_KEY, "Bearer")


def build_provider_headers(api_key: str | None, auth_type: str | None) -> dict[str, str]:
    headers = {"Accept": "application/json"}
    if api_key:
        auth_value = api_key
        if (auth_type or "").lower() == "bearer" and not auth_value.lower().startswith("bearer "):
            auth_value = f"Bearer {auth_value}"
        headers["authorization"] = auth_value
    return headers


def perform_provider_request(
    provider: str,
    provider_config: dict[str, Any],
    method: str,
    path: str,
    body: Any | None = None,
    query: dict[str, Any] | None = None,
) -> Any:
    base_url = provider_config["base_url"]
    url = f"{base_url}{path}"
    if query:
        url = f"{url}?{urlencode(query)}"

    data = None
    headers = build_provider_headers(provider_config.get("api_key"), provider_config.get("auth_type"))
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"

    request = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            payload = response.read().decode("utf-8")
            update_provider_last_checked(provider)
            return json.loads(payload) if payload else None
    except HTTPError as exc:
        error_body = exc.read().decode("utf-8", errors="replace")
        raise ApiError(
            502,
            f"{provider} returned HTTP {exc.code}",
            {"provider": provider, "upstreamStatus": exc.code, "body": error_body},
        ) from exc
    except URLError as exc:
        raise ApiError(
            502,
            f"Could not reach {provider}",
            {"provider": provider, "reason": str(exc.reason)},
        ) from exc
    except json.JSONDecodeError as exc:
        raise ApiError(502, f"{provider} returned invalid JSON") from exc


def call_provider(provider: str, method: str, path: str, body: Any | None = None, query: dict[str, Any] | None = None) -> Any:
    provider_config = get_provider_config(provider)
    is_list_request = method == "GET" and body is None and not query and path == provider_config["list_path"]
    if not is_list_request or PROVIDER_LIST_CACHE_TTL_SECONDS <= 0:
        return perform_provider_request(provider, provider_config, method, path, body, query)

    cached = get_cached_provider_list(provider)
    if cached is not None:
        return cached

    with get_provider_list_lock(provider):
        cached = get_cached_provider_list(provider)
        if cached is not None:
            return cached
        payload = perform_provider_request(provider, provider_config, method, path, body, query)
        _provider_list_cache[provider] = (monotonic(), payload)
        return payload


def get_nested(data: dict[str, Any], *keys: str) -> Any:
    current: Any = data
    for key in keys:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def get_geo_pair(value: Any) -> tuple[Any | None, Any | None]:
    if isinstance(value, list) and len(value) >= 2:
        return value[0], value[1]
    return None, None


def normalize_point(provider: str, raw: dict[str, Any], api_type: str | None = None) -> dict[str, Any]:
    api_type = resolve_provider_api_type(provider, api_type)
    if api_type == "redPlug":
        original_id = raw.get("pointid")
        return {
            "saasPlugId": make_saasplug_id(provider, original_id),
            "originalId": original_id,
            "provider": provider,
            "status": normalize_status(raw.get("status")),
            "pricePerKwh": None,
            "capacity": raw.get("cap"),
            "longitude": raw.get("long"),
            "latitude": raw.get("lat"),
            "connectorType": raw.get("connector"),
            "locationName": raw.get("locationName"),
            "address": raw.get("address"),
            "reservationEndTime": raw.get("reservationendtime"),
        }

    if api_type == "greenPlug":
        original_id = raw.get("id")
        return {
            "saasPlugId": make_saasplug_id(provider, original_id),
            "originalId": original_id,
            "provider": provider,
            "status": normalize_status(raw.get("state")),
            "pricePerKwh": raw.get("kwhRateEur"),
            "capacity": raw.get("cap"),
            "longitude": get_nested(raw, "coords", "long"),
            "latitude": get_nested(raw, "coords", "lat"),
            "connectorType": raw.get("connector"),
            "locationName": raw.get("locationName"),
            "address": raw.get("address"),
            "reservationEndTime": raw.get("reservedUntil"),
        }

    if api_type == "bluePlug":
        original_id = raw.get("chargerId")
        longitude, latitude = get_geo_pair(raw.get("geo"))
        return {
            "saasPlugId": make_saasplug_id(provider, original_id),
            "originalId": original_id,
            "provider": provider,
            "status": normalize_status(raw.get("currentStatus")),
            "pricePerKwh": raw.get("pricePerKwh"),
            "capacity": raw.get("cap"),
            "longitude": longitude,
            "latitude": latitude,
            "connectorType": raw.get("connector"),
            "locationName": raw.get("locationName"),
            "address": raw.get("address"),
            "reservationEndTime": raw.get("reservationEnd"),
        }

    raise ApiError(400, f"Unknown provider: {provider}")


def normalize_reservation(provider: str, raw: dict[str, Any], api_type: str | None = None) -> dict[str, Any]:
    api_type = resolve_provider_api_type(provider, api_type)
    if api_type == "redPlug":
        original_id = raw.get("pointid")
        return {
            "saasPlugId": make_saasplug_id(provider, original_id),
            "status": normalize_status(raw.get("status")),
            "reservationEndTime": raw.get("reservationendtime"),
            "pricePerKwh": None,
            "longitude": raw.get("long"),
            "latitude": raw.get("lat"),
            "costIncurred": None,
        }

    if api_type == "greenPlug":
        original_id = raw.get("id")
        return {
            "saasPlugId": make_saasplug_id(provider, original_id),
            "status": normalize_status(raw.get("state")),
            "reservationEndTime": raw.get("reservedUntil"),
            "pricePerKwh": raw.get("kwhRateEur"),
            "longitude": get_nested(raw, "coords", "long"),
            "latitude": get_nested(raw, "coords", "lat"),
            "costIncurred": None,
        }

    if api_type == "bluePlug":
        original_id = raw.get("chargerId")
        longitude, latitude = get_geo_pair(raw.get("geo"))
        return {
            "saasPlugId": make_saasplug_id(provider, original_id),
            "status": normalize_status(raw.get("currentStatus")),
            "reservationEndTime": raw.get("reservationEnd"),
            "pricePerKwh": raw.get("pricePerKwh"),
            "longitude": longitude,
            "latitude": latitude,
            "costIncurred": None,
        }

    raise ApiError(400, f"Unknown provider: {provider}")


def list_points(provider_filter: str | None, status_filter: str | None) -> list[dict[str, Any]]:
    active_configs = load_provider_configs()
    providers = [provider_filter] if provider_filter else list(active_configs)
    if any(provider not in active_configs for provider in providers):
        raise ApiError(400, "Invalid provider filter")

    points: list[dict[str, Any]] = []
    raw_points_by_id: dict[str, Any] = {}
    provider_errors: list[dict[str, Any]] = []
    for provider in providers:
        try:
            raw_points = call_provider(provider, "GET", active_configs[provider]["list_path"])
        except ApiError as exc:
            cached_points = get_cached_points(provider, None)
            if cached_points:
                points.extend(cached_points)
                continue
            if provider_filter:
                raise
            provider_errors.append(
                {
                    "provider": provider,
                    "status": exc.status_code,
                    "message": exc.message,
                    "details": exc.details,
                }
            )
            print(f"Warning: skipping provider {provider}: {exc.message}")
            continue
        if not isinstance(raw_points, list):
            if provider_filter:
                raise ApiError(502, f"{provider} list endpoint did not return an array")
            provider_errors.append(
                {
                    "provider": provider,
                    "status": 502,
                    "message": f"{provider} list endpoint did not return an array",
                }
            )
            print(f"Warning: skipping provider {provider}: list endpoint did not return an array")
            continue
        api_type = active_configs[provider]["api_type"]
        normalized_points = [normalize_point(provider, point, api_type) for point in raw_points]
        for normalized_point, raw_point in zip(normalized_points, raw_points):
            raw_points_by_id[normalized_point["saasPlugId"]] = raw_point
        points.extend(normalized_points)

    if not points and provider_errors:
        raise ApiError(502, "All providers failed", {"providers": provider_errors})

    cache_points(points, raw_points_by_id)

    if status_filter:
        normalized_filter = normalize_status(status_filter)
        points = [point for point in points if point["status"] == normalized_filter]
    return points


def get_point(saasplug_id: str, force_refresh: bool = False) -> dict[str, Any]:
    provider, original_id = parse_saasplug_id(saasplug_id)
    api_type = get_provider_config(provider)["api_type"]
    if not force_refresh and POINT_DETAIL_CACHE_TTL_SECONDS > 0:
        cached = get_cached_point_detail(saasplug_id)
        if cached is not None:
            return cached

    with get_point_detail_lock(saasplug_id):
        if not force_refresh and POINT_DETAIL_CACHE_TTL_SECONDS > 0:
            cached = get_cached_point_detail(saasplug_id)
            if cached is not None:
                return cached

        if api_type == "redPlug":
            raw = call_provider(provider, "GET", f"/point/{original_id}")
        elif api_type == "greenPlug":
            raw = call_provider(provider, "GET", f"/chargingPoints/{original_id}")
        else:
            raw = call_provider(provider, "GET", f"/location/{original_id}/status")
        point = normalize_point(provider, raw, api_type)
        if POINT_DETAIL_CACHE_TTL_SECONDS > 0:
            _point_detail_cache[saasplug_id] = (monotonic(), point)
        return point


def reserve_point(saasplug_id: str, duration_minutes: int) -> dict[str, Any]:
    if duration_minutes < 1:
        raise ApiError(400, "durationMinutes must be greater than zero")

    provider, original_id = parse_saasplug_id(saasplug_id)
    api_type = get_provider_config(provider)["api_type"]
    if api_type == "redPlug":
        raw = call_provider(provider, "POST", f"/reserve/{original_id}/{duration_minutes}")
    elif api_type == "greenPlug":
        raw = call_provider(provider, "POST", f"/chargingPoints/{original_id}/reservations", {"duration": duration_minutes})
    else:
        raw = call_provider(provider, "POST", f"/location/{original_id}/hold", query={"minutes": duration_minutes})
    response = normalize_reservation(provider, raw, api_type)
    clear_provider_list_cache(provider)
    clear_point_detail_cache(saasplug_id=saasplug_id)
    try:
        refreshed_point = get_point(response["saasPlugId"], force_refresh=True)
        response["status"] = refreshed_point["status"]
        response["reservationEndTime"] = refreshed_point["reservationEndTime"] or response["reservationEndTime"]
    except ApiError:
        pass
    return response


def check_external_provider_health() -> list[dict[str, Any]]:
    active_configs = load_provider_configs()
    results: list[dict[str, Any]] = []
    for provider, config in active_configs.items():
        try:
            raw_points = call_provider(provider, "GET", config["list_path"])
            results.append(
                {
                    "provider": provider,
                    "status": "ok",
                    "pointCount": len(raw_points) if isinstance(raw_points, list) else None,
                    "error": None,
                }
            )
        except ApiError as exc:
            results.append(
                {
                    "provider": provider,
                    "status": "down",
                    "pointCount": None,
                    "error": exc.message,
                }
            )
    return results


def verify_provider_api(
    provider_name: str,
    api_base_url: str,
    api_key: str,
    auth_type: str,
    api_type: str | None = None,
) -> dict[str, Any]:
    """Test connectivity to a provider's external API."""
    resolved_api_type = resolve_provider_api_type(provider_name, api_type)
    list_path = PROVIDER_ENDPOINTS[resolved_api_type]["list_path"]
    url = f"{api_base_url.rstrip('/')}{list_path}"
    headers = build_provider_headers(api_key, auth_type)

    request = Request(url, headers=headers, method="GET")
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            payload = response.read().decode("utf-8")
            data = json.loads(payload)
            if not isinstance(data, list):
                return {"verified": False, "pointCount": 0, "error": "Expected array response"}
            return {"verified": True, "pointCount": len(data), "error": None}
    except (HTTPError, URLError, json.JSONDecodeError) as exc:
        return {"verified": False, "pointCount": 0, "error": str(exc)}


def register_provider_config(
    provider_name: str,
    base_url: str,
    api_key: str | None,
    auth_type: str,
    provider_id: int | None,
    api_type: str | None = None,
) -> None:
    """Create a provider_config row in CPI DB."""
    resolved_api_type = resolve_provider_api_type(provider_name, api_type)
    connection = db_connect()
    if connection is None:
        raise ApiError(503, "CPI database unavailable")
    try:
        with connection:
            ensure_provider_config_schema(connection)
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO provider_config(provider_name, base_url, api_key, auth_type, is_active, provider_id, api_type)
                    VALUES (%s, %s, %s, %s, TRUE, %s, %s)
                    ON CONFLICT (provider_name) DO UPDATE SET
                        base_url = EXCLUDED.base_url,
                        api_key = EXCLUDED.api_key,
                        auth_type = EXCLUDED.auth_type,
                        is_active = TRUE,
                        provider_id = EXCLUDED.provider_id,
                        api_type = EXCLUDED.api_type
                    """,
                    (provider_name, base_url, api_key, auth_type, provider_id, resolved_api_type),
                )
    except psycopg.Error as exc:
        raise ApiError(500, f"Provider config registration failed: {exc}") from exc
    clear_provider_list_cache(provider_name)
    clear_point_detail_cache(provider=provider_name)


def set_provider_active(provider_name: str, is_active: bool) -> None:
    """Activate or deactivate a provider_config row."""
    connection = db_connect()
    if connection is None:
        raise ApiError(503, "CPI database unavailable")
    try:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE provider_config SET is_active = %s WHERE provider_name = %s",
                    (is_active, provider_name),
                )
                if cursor.rowcount == 0:
                    raise ApiError(404, f"Provider config not found: {provider_name}")
    except ApiError:
        raise
    except psycopg.Error as exc:
        raise ApiError(500, f"Provider config update failed: {exc}") from exc
    clear_provider_list_cache(provider_name)
    clear_point_detail_cache(provider=provider_name)


async def read_json_body(request: FastAPIRequest) -> dict[str, Any]:
    raw_body = await request.body()
    if not raw_body:
        return {}
    try:
        body = json.loads(raw_body.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise ApiError(400, "Invalid JSON request body") from exc
    if not isinstance(body, dict):
        raise ApiError(400, "JSON request body must be an object")
    return body


@app.get("/health")
@app.get("/api/v1/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/v1/providers")
def list_providers() -> list[dict[str, Any]]:
    providers = load_provider_configs()
    return [
        {
            "provider": provider,
            "baseUrl": config["base_url"],
            "authType": config["auth_type"],
            "apiType": config["api_type"],
            "isActive": config["is_active"],
        }
        for provider, config in providers.items()
    ]


@app.get("/api/v1/external-health")
def external_health() -> list[dict[str, Any]]:
    return check_external_provider_health()


@app.get("/api/v1/points")
def points(request: FastAPIRequest) -> list[dict[str, Any]]:
    query = parse_qs(request.url.query)
    provider = first_query_value(query, "provider")
    status = first_query_value(query, "status")
    return list_points(provider, status)


@app.post("/api/v1/points/{saasplug_id}/reserve")
async def reserve(saasplug_id: str, request: FastAPIRequest) -> dict[str, Any]:
    body = await read_json_body(request)
    duration = int(body.get("durationMinutes", 60))
    return await run_in_threadpool(reserve_point, saasplug_id, duration)


@app.get("/api/v1/points/{saasplug_id}")
def point(saasplug_id: str) -> dict[str, Any]:
    return get_point(saasplug_id)


@app.post("/api/v1/providers/verify")
async def verify_provider(request: FastAPIRequest) -> dict[str, Any]:
    body = await read_json_body(request)
    return await run_in_threadpool(
        verify_provider_api,
        body.get("providerName", ""),
        body.get("apiBaseUrl", ""),
        body.get("apiKey", ""),
        body.get("authType", "Bearer"),
        body.get("apiType"),
    )


@app.post("/api/v1/providers/register", status_code=201)
async def register_provider(request: FastAPIRequest) -> dict[str, str]:
    body = await read_json_body(request)
    await run_in_threadpool(
        register_provider_config,
        body.get("providerName", ""),
        body.get("baseUrl", ""),
        body.get("apiKey"),
        body.get("authType", "Bearer"),
        body.get("providerId"),
        body.get("apiType"),
    )
    return {"status": "registered"}


@app.patch("/api/v1/providers/{provider_name}/activate")
def activate_provider(provider_name: str) -> dict[str, str]:
    set_provider_active(provider_name, True)
    return {"status": "activated", "provider": provider_name}


@app.patch("/api/v1/providers/{provider_name}/deactivate")
def deactivate_provider(provider_name: str) -> dict[str, str]:
    set_provider_active(provider_name, False)
    return {"status": "deactivated", "provider": provider_name}


def first_query_value(query: dict[str, list[str]], key: str) -> str | None:
    values = query.get(key)
    return values[0] if values else None


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=PORT)
