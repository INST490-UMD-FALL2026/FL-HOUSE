CREATE INDEX IF NOT EXISTS owner_link_build_key_idx
    ON owner_link (build_id, match_key);
