-- ============================================================
-- Identity Service Database  (PostgreSQL)
-- Users (EV drivers), Providers, Operators (saasPlug admins)
-- ============================================================

CREATE TYPE user_role AS ENUM ('ev_user', 'provider', 'operator');

CREATE TABLE IF NOT EXISTS "user" (
    user_id       SERIAL PRIMARY KEY,
    username      VARCHAR(255) NOT NULL UNIQUE,
    password      VARCHAR(255),                -- nullable for Google-OAuth EV users
    email         VARCHAR(255) UNIQUE,
    google_sub    VARCHAR(255) UNIQUE,         -- Google OAuth subject (EV users)
    role          user_role NOT NULL,
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Provider specialization
CREATE TABLE IF NOT EXISTS provider (
    provider_id   SERIAL PRIMARY KEY,
    user_id       INTEGER NOT NULL UNIQUE
                  REFERENCES "user"(user_id) ON DELETE CASCADE,
    provider_name VARCHAR(255) NOT NULL UNIQUE,
    vat_number    VARCHAR(50),
    contact_email VARCHAR(255),
    registered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Operator specialization (saasPlug admin)
CREATE TABLE IF NOT EXISTS operator (
    user_id       INTEGER PRIMARY KEY
                  REFERENCES "user"(user_id) ON DELETE CASCADE
);

-- Seed data
INSERT INTO "user"(username, password, email, role) VALUES
    ('admin', 'admin_hashed_pw', 'admin@saasplug.gr', 'operator')
ON CONFLICT DO NOTHING;

INSERT INTO operator(user_id)
SELECT user_id FROM "user" WHERE username='admin'
ON CONFLICT DO NOTHING;

INSERT INTO "user"(username, password, email, role) VALUES
    ('redPlug',   'redpw',   'ops@redplug.gr',   'provider'),
    ('greenPlug', 'greenpw', 'ops@greenplug.gr', 'provider'),
    ('bluePlug',  'bluepw',  'ops@blueplug.gr',  'provider')
ON CONFLICT DO NOTHING;

INSERT INTO provider(user_id, provider_name, contact_email)
SELECT user_id, username, email FROM "user"
WHERE username IN ('redPlug','greenPlug','bluePlug')
ON CONFLICT DO NOTHING;
