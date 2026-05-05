-- ============================================================
-- Reservation Database  (PostgreSQL)
-- EV user reservations on charging points
-- ============================================================

CREATE TABLE IF NOT EXISTS provider (
    provider_id   INTEGER PRIMARY KEY,
    provider_name VARCHAR(255) NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS reservation (
    reservation_id         SERIAL PRIMARY KEY,
    provider_id            INTEGER NOT NULL
                           REFERENCES provider(provider_id) ON DELETE CASCADE,
    pointid                VARCHAR(20) NOT NULL,
    user_id                INTEGER NOT NULL,              -- ref. Identity Service
    status                 VARCHAR(20) NOT NULL,          -- reserved/failed/completed/cancelled
    reservationstarttime   TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    reservationendtime     TIMESTAMP NOT NULL,
    billing_fee            REAL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_res_user   ON reservation(user_id);
CREATE INDEX IF NOT EXISTS idx_res_point  ON reservation(provider_id, pointid);
CREATE INDEX IF NOT EXISTS idx_res_status ON reservation(status);

-- Seed: replica of providers
INSERT INTO provider(provider_id, provider_name) VALUES
    (1, 'redPlug'), (2, 'greenPlug'), (3, 'bluePlug')
ON CONFLICT DO NOTHING;
