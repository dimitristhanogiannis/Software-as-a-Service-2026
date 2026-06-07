-- ============================================================
-- Identity Service Database  (PostgreSQL)
-- Users (EV drivers), Providers, Operators (saasPlug admins)
-- ============================================================

DO $$
BEGIN
    CREATE TYPE user_role AS ENUM ('ev_user', 'provider', 'operator');
EXCEPTION
    WHEN duplicate_object THEN NULL;
END $$;

DO $$
BEGIN
    CREATE TYPE subscription_status AS ENUM ('pending', 'active', 'suspended', 'cancelled');
EXCEPTION
    WHEN duplicate_object THEN NULL;
END $$;

CREATE TABLE IF NOT EXISTS "user" (
    user_id       SERIAL PRIMARY KEY,
    username      VARCHAR(255) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    email         VARCHAR(255) UNIQUE,
    role          user_role NOT NULL,
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

ALTER TABLE "user" ADD COLUMN IF NOT EXISTS password_hash VARCHAR(255);
ALTER TABLE "user" ADD COLUMN IF NOT EXISTS email VARCHAR(255);
ALTER TABLE "user" ADD COLUMN IF NOT EXISTS role user_role;
ALTER TABLE "user" ADD COLUMN IF NOT EXISTS created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP;
CREATE UNIQUE INDEX IF NOT EXISTS idx_user_username_unique ON "user"(username);

-- Provider specialization
CREATE TABLE IF NOT EXISTS provider (
    provider_id             SERIAL PRIMARY KEY,
    user_id                 INTEGER NOT NULL UNIQUE
                            REFERENCES "user"(user_id) ON DELETE CASCADE,
    provider_name           VARCHAR(255) NOT NULL UNIQUE,
    vat_number              VARCHAR(50),
    contact_email           VARCHAR(255),
    brand_color             VARCHAR(7) DEFAULT '#64748b',
    subscription_status     subscription_status NOT NULL DEFAULT 'pending',
    subscription_started_at TIMESTAMP,
    subscription_ended_at   TIMESTAMP,
    api_base_url            VARCHAR(500),
    api_key_encrypted       TEXT,
    auth_type               VARCHAR(50) DEFAULT 'Bearer',
    registered_at           TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

ALTER TABLE provider ADD COLUMN IF NOT EXISTS contact_email VARCHAR(255);
ALTER TABLE provider ADD COLUMN IF NOT EXISTS brand_color VARCHAR(7) DEFAULT '#64748b';
ALTER TABLE provider ADD COLUMN IF NOT EXISTS vat_number VARCHAR(50);
ALTER TABLE provider ADD COLUMN IF NOT EXISTS subscription_status subscription_status NOT NULL DEFAULT 'pending';
ALTER TABLE provider ADD COLUMN IF NOT EXISTS subscription_started_at TIMESTAMP;
ALTER TABLE provider ADD COLUMN IF NOT EXISTS subscription_ended_at TIMESTAMP;
ALTER TABLE provider ADD COLUMN IF NOT EXISTS api_base_url VARCHAR(500);
ALTER TABLE provider ADD COLUMN IF NOT EXISTS api_key_encrypted TEXT;
ALTER TABLE provider ADD COLUMN IF NOT EXISTS auth_type VARCHAR(50) DEFAULT 'Bearer';
ALTER TABLE provider ADD COLUMN IF NOT EXISTS registered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP;
CREATE UNIQUE INDEX IF NOT EXISTS idx_provider_provider_name_unique ON provider(provider_name);
CREATE UNIQUE INDEX IF NOT EXISTS idx_provider_vat_number_unique
    ON provider (LOWER(BTRIM(vat_number)))
    WHERE NULLIF(BTRIM(vat_number), '') IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_provider_api_base_url_unique
    ON provider (RTRIM(BTRIM(api_base_url), '/'))
    WHERE NULLIF(BTRIM(api_base_url), '') IS NOT NULL;

-- Operator specialization (saasPlug admin)
CREATE TABLE IF NOT EXISTS operator (
    user_id       INTEGER PRIMARY KEY
                  REFERENCES "user"(user_id) ON DELETE CASCADE
);

-- Seed data: operator admin
-- Development password: admin123
INSERT INTO "user"(username, password_hash, email, role) VALUES
    ('admin', '$2b$12$JHxznNTGhV2EndbRQUYcC.Lq4PEnQk8yCpeTTn2qfO9M8Oa9x631u', 'admin@saasplug.gr', 'operator')
ON CONFLICT (username) DO UPDATE SET
    password_hash = EXCLUDED.password_hash,
    email = EXCLUDED.email,
    role = EXCLUDED.role;
INSERT INTO operator(user_id)
SELECT user_id FROM "user" WHERE username='admin'
ON CONFLICT DO NOTHING;

-- Seed data: example EV users
-- Development passwords: evuser123, evuser456
INSERT INTO "user"(username, password_hash, email, role) VALUES
    ('evuser1', '$2b$12$HXYdJsvm/.Z5o3khe1LFU.dHyLpZzZ25hprdHgPL67iEbs8C0k3Aq', 'evuser1@saasplug.gr', 'ev_user'),
    ('evuser2', '$2b$12$s2jQueEb1wOe1SZ1KEksnuDverYVBxRApaFytIJ1p7DYpdr6WMmjy', 'evuser2@saasplug.gr', 'ev_user')
ON CONFLICT (username) DO UPDATE SET
    password_hash = EXCLUDED.password_hash,
    email = EXCLUDED.email,
    role = EXCLUDED.role;
