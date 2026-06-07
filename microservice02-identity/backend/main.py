"""
saasPlug - microservice02 - Identity Service
=============================================

Authentication, user management, and provider subscription lifecycle.
Handles EV user registration, login, JWT issuance, provider registration
(UC03), and subscription activate/deactivate/cancel flows.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Header, Query
from pydantic import BaseModel, Field

try:
    import bcrypt
except ImportError:
    bcrypt = None

try:
    import jwt as pyjwt
except ImportError:
    pyjwt = None

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:
    psycopg = None
    dict_row = None


DATABASE_URL = os.getenv("DATABASE_URL", "")
JWT_SECRET = os.getenv("JWT_SECRET", "saasplug-dev-secret-change-in-production")
JWT_ALGORITHM = "HS256"
JWT_EXPIRY_HOURS = int(os.getenv("JWT_EXPIRY_HOURS", "24"))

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


class UserProfile(BaseModel):
    userId: int
    username: str
    email: Optional[str] = None
    role: str
    createdAt: Optional[str] = None


class ProviderProfile(BaseModel):
    providerId: int
    userId: int
    providerName: str
    contactEmail: Optional[str] = None
    vatNumber: Optional[str] = None
    brandColor: str = "#64748b"
    subscriptionStatus: str
    subscriptionStartedAt: Optional[str] = None
    subscriptionEndedAt: Optional[str] = None
    registeredAt: Optional[str] = None


class LoginResponse(BaseModel):
    token: str
    userId: int
    username: str
    role: str
    providerId: Optional[int] = None


class TokenClaims(BaseModel):
    userId: int
    username: str
    role: str
    providerId: Optional[int] = None


# ── App ───────────────────────────────────────────────────────

app = FastAPI(
    title="saasPlug Identity Service",
    description="Authentication, user management, and provider subscription lifecycle.",
    version="1.0.0",
)


# ── Helpers ───────────────────────────────────────────────────

def db_connect():
    if not DATABASE_URL or psycopg is None:
        return None
    try:
        return psycopg.connect(DATABASE_URL, row_factory=dict_row)
    except psycopg.Error as exc:
        print(f"[identity] DB connect failed: {exc}")
        return None


def ensure_provider_schema(connection) -> None:
    with connection.cursor() as cur:
        cur.execute("ALTER TABLE provider ADD COLUMN IF NOT EXISTS brand_color VARCHAR(7) DEFAULT '#64748b'")
        cur.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_provider_vat_number_unique
            ON provider (LOWER(BTRIM(vat_number)))
            WHERE NULLIF(BTRIM(vat_number), '') IS NOT NULL
            """
        )
        cur.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_provider_api_base_url_unique
            ON provider (RTRIM(BTRIM(api_base_url), '/'))
            WHERE NULLIF(BTRIM(api_base_url), '') IS NOT NULL
            """
        )


def iso_from_db(value: Any) -> Optional[str]:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def hash_password(password: str) -> str:
    if bcrypt is None:
        raise HTTPException(500, "bcrypt not installed")
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    if bcrypt is None:
        raise HTTPException(500, "bcrypt not installed")
    return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))


def create_jwt(user_id: int, username: str, role: str, provider_id: Optional[int] = None) -> str:
    if pyjwt is None:
        raise HTTPException(500, "pyjwt not installed")
    payload = {
        "userId": user_id,
        "username": username,
        "role": role,
        "exp": datetime.now(timezone.utc) + timedelta(hours=JWT_EXPIRY_HOURS),
        "iat": datetime.now(timezone.utc),
    }
    if provider_id is not None:
        payload["providerId"] = provider_id
    return pyjwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_jwt(token: str) -> dict[str, Any]:
    if pyjwt is None:
        raise HTTPException(500, "pyjwt not installed")
    try:
        return pyjwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except pyjwt.ExpiredSignatureError:
        raise HTTPException(401, "Token expired")
    except pyjwt.InvalidTokenError:
        raise HTTPException(401, "Invalid token")


def row_to_user_profile(row: dict[str, Any]) -> UserProfile:
    return UserProfile(
        userId=row["user_id"],
        username=row["username"],
        email=row.get("email"),
        role=row["role"],
        createdAt=iso_from_db(row.get("created_at")),
    )


def row_to_provider_profile(row: dict[str, Any]) -> ProviderProfile:
    return ProviderProfile(
        providerId=row["provider_id"],
        userId=row["user_id"],
        providerName=row["provider_name"],
        contactEmail=row.get("contact_email"),
        vatNumber=row.get("vat_number"),
        brandColor=row.get("brand_color") or "#64748b",
        subscriptionStatus=row["subscription_status"],
        subscriptionStartedAt=iso_from_db(row.get("subscription_started_at")),
        subscriptionEndedAt=iso_from_db(row.get("subscription_ended_at")),
        registeredAt=iso_from_db(row.get("registered_at")),
    )


def get_provider_id_for_user(connection, user_id: int) -> Optional[int]:
    with connection.cursor() as cur:
        cur.execute("SELECT provider_id FROM provider WHERE user_id = %s", (user_id,))
        row = cur.fetchone()
        return row["provider_id"] if row else None


def resolve_provider_api_type(provider_name: str, api_type: Optional[str]) -> str:
    resolved = api_type or provider_name
    if resolved not in ALLOWED_PROVIDER_API_TYPES:
        allowed = ", ".join(sorted(ALLOWED_PROVIDER_API_TYPES))
        raise HTTPException(400, f"Invalid provider API type. Must be one of: {allowed}")
    return resolved


def normalize_brand_color(value: Optional[str]) -> str:
    color = (value or "#64748b").strip()
    if len(color) == 7 and color.startswith("#") and all(char in "0123456789abcdefABCDEF" for char in color[1:]):
        return color.lower()
    raise HTTPException(400, "brandColor must be a hex color like #1f6feb")


def normalize_vat_number(value: Optional[str]) -> Optional[str]:
    normalized = value.strip() if value else ""
    return normalized or None


def normalize_api_base_url(value: str) -> str:
    return value.strip().rstrip("/")


def provider_unique_violation_message(exc: Any) -> str:
    constraint_name = getattr(getattr(exc, "diag", None), "constraint_name", None)
    if constraint_name == "idx_provider_vat_number_unique":
        return "Tax/VAT ID already registered"
    if constraint_name == "idx_provider_api_base_url_unique":
        return "API base URL already registered"
    return "Provider name or email already registered"


# ── Endpoints ─────────────────────────────────────────────────

@app.get("/health")
@app.get("/api/v1/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "identity",
        "databaseConfigured": bool(DATABASE_URL),
    }


@app.post("/api/v1/auth/register", response_model=UserProfile, status_code=201)
def register_user(req: UserRegisterRequest) -> UserProfile:
    connection = db_connect()
    if connection is None:
        raise HTTPException(503, "Identity database unavailable")

    pw_hash = hash_password(req.password)
    try:
        with connection:
            with connection.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO "user"(username, password_hash, email, role)
                    VALUES (%s, %s, %s, 'ev_user')
                    RETURNING *
                    """,
                    (req.username, pw_hash, req.email),
                )
                row = cur.fetchone()
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, "Username or email already exists")
    except psycopg.Error as exc:
        raise HTTPException(500, f"Registration failed: {exc}") from exc
    finally:
        connection.close()

    return row_to_user_profile(row)


@app.post("/api/v1/auth/login", response_model=LoginResponse)
def login(req: LoginRequest) -> LoginResponse:
    connection = db_connect()
    if connection is None:
        raise HTTPException(503, "Identity database unavailable")

    try:
        with connection:
            with connection.cursor() as cur:
                cur.execute(
                    'SELECT * FROM "user" WHERE username = %s',
                    (req.username,),
                )
                row = cur.fetchone()
                if row is None:
                    raise HTTPException(401, "Invalid credentials")

                if not verify_password(req.password, row["password_hash"]):
                    raise HTTPException(401, "Invalid credentials")

                provider_id = None
                if row["role"] == "provider":
                    provider_id = get_provider_id_for_user(connection, row["user_id"])

    except HTTPException:
        raise
    except psycopg.Error as exc:
        raise HTTPException(500, f"Login failed: {exc}") from exc
    finally:
        connection.close()

    token = create_jwt(row["user_id"], row["username"], row["role"], provider_id)
    return LoginResponse(
        token=token,
        userId=row["user_id"],
        username=row["username"],
        role=row["role"],
        providerId=provider_id,
    )


@app.get("/api/v1/auth/validate", response_model=TokenClaims)
def validate_token(authorization: str = Header(...)) -> TokenClaims:
    token = authorization
    if token.lower().startswith("bearer "):
        token = token[7:]
    claims = decode_jwt(token)
    return TokenClaims(
        userId=claims["userId"],
        username=claims["username"],
        role=claims["role"],
        providerId=claims.get("providerId"),
    )


@app.get("/api/v1/users/{userId}", response_model=UserProfile)
def get_user(userId: int) -> UserProfile:
    connection = db_connect()
    if connection is None:
        raise HTTPException(503, "Identity database unavailable")

    try:
        with connection:
            with connection.cursor() as cur:
                cur.execute('SELECT * FROM "user" WHERE user_id = %s', (userId,))
                row = cur.fetchone()
    except psycopg.Error as exc:
        raise HTTPException(500, f"User lookup failed: {exc}") from exc
    finally:
        connection.close()

    if row is None:
        raise HTTPException(404, "User not found")
    return row_to_user_profile(row)


# ── Provider Management (UC03) ───────────────────────────────

@app.post("/api/v1/providers/register", response_model=ProviderProfile, status_code=201)
def register_provider(req: ProviderRegisterRequest) -> ProviderProfile:
    resolve_provider_api_type(req.providerName, req.apiType)
    brand_color = normalize_brand_color(req.brandColor)
    vat_number = normalize_vat_number(req.vatNumber)
    api_base_url = normalize_api_base_url(req.apiBaseUrl)

    connection = db_connect()
    if connection is None:
        raise HTTPException(503, "Identity database unavailable")

    pw_hash = hash_password(req.password)
    try:
        with connection:
            ensure_provider_schema(connection)
            with connection.cursor() as cur:
                # Create user account with provider role
                cur.execute(
                    """
                    INSERT INTO "user"(username, password_hash, email, role)
                    VALUES (%s, %s, %s, 'provider')
                    RETURNING *
                    """,
                    (req.providerName, pw_hash, req.email),
                )
                user_row = cur.fetchone()

                # Create provider record
                cur.execute(
                    """
                    INSERT INTO provider(
                        user_id, provider_name, contact_email, vat_number, brand_color,
                        subscription_status, api_base_url, api_key_encrypted, auth_type
                    )
                    VALUES (%s, %s, %s, %s, %s, 'pending', %s, %s, %s)
                    RETURNING *
                    """,
                    (
                        user_row["user_id"],
                        req.providerName,
                        req.email,
                        vat_number,
                        brand_color,
                        api_base_url,
                        req.apiKey,  # In production, encrypt this
                        req.authType,
                    ),
                )
                provider_row = cur.fetchone()
    except psycopg.errors.UniqueViolation as exc:
        raise HTTPException(409, provider_unique_violation_message(exc))
    except psycopg.Error as exc:
        raise HTTPException(500, f"Provider registration failed: {exc}") from exc
    finally:
        connection.close()

    return row_to_provider_profile(provider_row)


@app.get("/api/v1/providers", response_model=list[ProviderProfile])
def list_providers(status: Optional[str] = Query(None)) -> list[ProviderProfile]:
    connection = db_connect()
    if connection is None:
        raise HTTPException(503, "Identity database unavailable")

    try:
        with connection:
            ensure_provider_schema(connection)
            with connection.cursor() as cur:
                if status:
                    cur.execute(
                        "SELECT * FROM provider WHERE subscription_status = %s ORDER BY provider_id",
                        (status,),
                    )
                else:
                    cur.execute("SELECT * FROM provider ORDER BY provider_id")
                rows = cur.fetchall()
    except psycopg.Error as exc:
        raise HTTPException(500, f"Provider list failed: {exc}") from exc
    finally:
        connection.close()

    return [row_to_provider_profile(row) for row in rows]


@app.get("/api/v1/providers/{providerId}", response_model=ProviderProfile)
def get_provider(providerId: int) -> ProviderProfile:
    connection = db_connect()
    if connection is None:
        raise HTTPException(503, "Identity database unavailable")

    try:
        with connection:
            ensure_provider_schema(connection)
            with connection.cursor() as cur:
                cur.execute("SELECT * FROM provider WHERE provider_id = %s", (providerId,))
                row = cur.fetchone()
    except psycopg.Error as exc:
        raise HTTPException(500, f"Provider lookup failed: {exc}") from exc
    finally:
        connection.close()

    if row is None:
        raise HTTPException(404, "Provider not found")
    return row_to_provider_profile(row)


def _update_subscription_status(provider_id: int, new_status: str) -> ProviderProfile:
    connection = db_connect()
    if connection is None:
        raise HTTPException(503, "Identity database unavailable")

    timestamp_col = None
    if new_status == "active":
        timestamp_col = "subscription_started_at"
    elif new_status in ("suspended", "cancelled"):
        timestamp_col = "subscription_ended_at"

    try:
        with connection:
            ensure_provider_schema(connection)
            with connection.cursor() as cur:
                if timestamp_col:
                    cur.execute(
                        f"""
                        UPDATE provider
                        SET subscription_status = %s, {timestamp_col} = CURRENT_TIMESTAMP
                        WHERE provider_id = %s
                        RETURNING *
                        """,
                        (new_status, provider_id),
                    )
                else:
                    cur.execute(
                        """
                        UPDATE provider SET subscription_status = %s
                        WHERE provider_id = %s RETURNING *
                        """,
                        (new_status, provider_id),
                    )
                row = cur.fetchone()
    except psycopg.Error as exc:
        raise HTTPException(500, f"Status update failed: {exc}") from exc
    finally:
        connection.close()

    if row is None:
        raise HTTPException(404, "Provider not found")
    return row_to_provider_profile(row)


@app.patch("/api/v1/providers/{providerId}/activate", response_model=ProviderProfile)
def activate_provider(providerId: int) -> ProviderProfile:
    return _update_subscription_status(providerId, "active")


@app.patch("/api/v1/providers/{providerId}/deactivate", response_model=ProviderProfile)
def deactivate_provider(providerId: int) -> ProviderProfile:
    return _update_subscription_status(providerId, "suspended")


@app.patch("/api/v1/providers/{providerId}/cancel", response_model=ProviderProfile)
def cancel_provider(providerId: int) -> ProviderProfile:
    return _update_subscription_status(providerId, "cancelled")
