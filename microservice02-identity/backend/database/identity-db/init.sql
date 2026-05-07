-- ============================================================
-- Identity Service Database  (PostgreSQL)
-- Users (EV drivers), Providers, Operators (saasPlug admins)
-- ============================================================

CREATE TYPE user_role AS ENUM ('ev_user', 'provider', 'operator');
CREATE TYPE subscription_status AS ENUM ('pending', 'active', 'suspended', 'cancelled');

CREATE TABLE IF NOT EXISTS "user" (
    user_id       SERIAL PRIMARY KEY,
    username      VARCHAR(255) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    email         VARCHAR(255) UNIQUE,
    role          user_role NOT NULL,
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Provider specialization
CREATE TABLE IF NOT EXISTS provider (
    provider_id             SERIAL PRIMARY KEY,
    user_id                 INTEGER NOT NULL UNIQUE
                            REFERENCES "user"(user_id) ON DELETE CASCADE,
    provider_name           VARCHAR(255) NOT NULL UNIQUE,
    vat_number              VARCHAR(50),
    contact_email           VARCHAR(255),
    subscription_status     subscription_status NOT NULL DEFAULT 'pending',
    subscription_started_at TIMESTAMP,
    subscription_ended_at   TIMESTAMP,
    api_base_url            VARCHAR(500),
    api_key_encrypted       TEXT,
    auth_type               VARCHAR(50) DEFAULT 'Bearer',
    registered_at           TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Operator specialization (saasPlug admin)
CREATE TABLE IF NOT EXISTS operator (
    user_id       INTEGER PRIMARY KEY
                  REFERENCES "user"(user_id) ON DELETE CASCADE
);

-- Seed data: operator admin
INSERT INTO "user"(username, password_hash, email, role) VALUES
    ('admin', '$2b$12$ADMIN_HASH_PLACEHOLDER', 'admin@saasplug.gr', 'operator')
ON CONFLICT DO NOTHING;

INSERT INTO operator(user_id)
SELECT user_id FROM "user" WHERE username='admin'
ON CONFLICT DO NOTHING;

-- Seed data: 3 known providers (pre-activated for development)
INSERT INTO "user"(username, password_hash, email, role) VALUES
    ('redPlug',   '$2b$12$RED_HASH_PLACEHOLDER',   'ops@redplug.gr',   'provider'),
    ('greenPlug', '$2b$12$GREEN_HASH_PLACEHOLDER', 'ops@greenplug.gr', 'provider'),
    ('bluePlug',  '$2b$12$BLUE_HASH_PLACEHOLDER',  'ops@blueplug.gr',  'provider')
ON CONFLICT DO NOTHING;

INSERT INTO provider(user_id, provider_name, contact_email, subscription_status,
                     subscription_started_at, api_base_url, auth_type)
SELECT u.user_id, u.username, u.email, 'active', CURRENT_TIMESTAMP,
       CASE u.username
           WHEN 'redPlug'   THEN 'https://davinci.softlab.ntua.gr/saas26/redPlug/api'
           WHEN 'greenPlug' THEN 'https://davinci.softlab.ntua.gr/saas26/greenPlug/api'
           WHEN 'bluePlug'  THEN 'https://davinci.softlab.ntua.gr/saas26/bluePlug/api'
       END,
       'Bearer'
FROM "user" u WHERE u.username IN ('redPlug','greenPlug','bluePlug')
ON CONFLICT DO NOTHING;
