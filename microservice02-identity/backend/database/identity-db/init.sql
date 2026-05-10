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
    subscription_status     subscription_status NOT NULL DEFAULT 'pending',
    subscription_started_at TIMESTAMP,
    subscription_ended_at   TIMESTAMP,
    api_base_url            VARCHAR(500),
    api_key_encrypted       TEXT,
    auth_type               VARCHAR(50) DEFAULT 'Bearer',
    registered_at           TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

ALTER TABLE provider ADD COLUMN IF NOT EXISTS contact_email VARCHAR(255);
ALTER TABLE provider ADD COLUMN IF NOT EXISTS vat_number VARCHAR(50);
ALTER TABLE provider ADD COLUMN IF NOT EXISTS subscription_status subscription_status NOT NULL DEFAULT 'pending';
ALTER TABLE provider ADD COLUMN IF NOT EXISTS subscription_started_at TIMESTAMP;
ALTER TABLE provider ADD COLUMN IF NOT EXISTS subscription_ended_at TIMESTAMP;
ALTER TABLE provider ADD COLUMN IF NOT EXISTS api_base_url VARCHAR(500);
ALTER TABLE provider ADD COLUMN IF NOT EXISTS api_key_encrypted TEXT;
ALTER TABLE provider ADD COLUMN IF NOT EXISTS auth_type VARCHAR(50) DEFAULT 'Bearer';
ALTER TABLE provider ADD COLUMN IF NOT EXISTS registered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP;
CREATE UNIQUE INDEX IF NOT EXISTS idx_provider_provider_name_unique ON provider(provider_name);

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

-- Seed data: 3 known providers (pre-activated for development)
-- Development passwords: redPlug123, greenPlug123, bluePlug123
INSERT INTO "user"(username, password_hash, email, role) VALUES
    ('redPlug',   '$2b$12$dyx1DtC1mpVcBcqPpZMKQOxCErwXeNWR0y5eyF1FMGyNU0efYsXkC', 'ops@redplug.gr',   'provider'),
    ('greenPlug', '$2b$12$BPKPZhIcpyytpES.qzc51OhvKzYymp93CKRUadj6NiUMjJ9vrtKqC', 'ops@greenplug.gr', 'provider'),
    ('bluePlug',  '$2b$12$RkPom3nICOb8BMSp2JSOL.wc8HmE6bw2G2qYAw8rkU47MkN/51gg2', 'ops@blueplug.gr',  'provider')
ON CONFLICT (username) DO UPDATE SET
    password_hash = EXCLUDED.password_hash,
    email = EXCLUDED.email,
    role = EXCLUDED.role;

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
ON CONFLICT (provider_name) DO UPDATE SET
    contact_email = EXCLUDED.contact_email,
    subscription_status = EXCLUDED.subscription_status,
    subscription_started_at = COALESCE(provider.subscription_started_at, EXCLUDED.subscription_started_at),
    api_base_url = EXCLUDED.api_base_url,
    auth_type = EXCLUDED.auth_type;
