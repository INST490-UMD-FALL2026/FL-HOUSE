CREATE TABLE IF NOT EXISTS product_release (
    build_id text PRIMARY KEY,
    prepared_at timestamptz NOT NULL DEFAULT now(),
    checks jsonb NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL,
    activated_at timestamptz
);
CREATE TABLE IF NOT EXISTS product_active (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    build_id text NOT NULL REFERENCES product_release(build_id)
);
