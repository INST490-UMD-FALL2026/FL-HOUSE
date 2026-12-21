BEGIN;

CREATE TABLE IF NOT EXISTS pipeline_version (
    version      text PRIMARY KEY,
    git_sha      text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    note         text
);

CREATE TABLE IF NOT EXISTS snapshot (
    snapshot_id        text PRIMARY KEY,
    build_id           text NOT NULL,
    source_id          text NOT NULL,
    source_url         text,
    source_as_of_date  date,
    archive_sha256     text,
    bytes              bigint,
    retrieved_at       timestamptz NOT NULL,
    pipeline_version   text NOT NULL REFERENCES pipeline_version(version),
    note               text
);

CREATE TABLE IF NOT EXISTS county_registry (
    county text PRIMARY KEY CHECK (county ~ '^[a-z][a-z0-9_]{1,31}$'),
    county_fips text NOT NULL UNIQUE CHECK (county_fips ~ '^[0-9]{5}$'),
    dor_county_code smallint NOT NULL UNIQUE CHECK (dor_county_code BETWEEN 1 AND 99),
    UNIQUE (county, county_fips, dor_county_code)
);
INSERT INTO county_registry VALUES ('duval','12031',26),('leon','12073',47)
    ON CONFLICT (county) DO NOTHING;

CREATE TABLE IF NOT EXISTS parcel (
    parcel_sk          bigserial PRIMARY KEY,
    snapshot_id        text NOT NULL REFERENCES snapshot(snapshot_id) ON DELETE CASCADE,
    build_id           text NOT NULL,
    county             text NOT NULL,
    county_fips        text NOT NULL,
    dor_county_code    smallint NOT NULL,
    parcel_id          text NOT NULL,
    parcel_id_raw      text NOT NULL,
    dor_use_code       text,
    dor_uc_mapped      text,
    housing_membership text NOT NULL CHECK (housing_membership IN ('yes', 'no', 'unknown')),
    just_value         numeric(14, 2),
    assessed_value     numeric(14, 2),
    land_value         numeric(14, 2),
    assessment_year    integer,
    year_built         integer,
    living_area        integer,
    units              integer,
    owner_name_raw     text,
    owner_mailing_address text,
    homestead_exemption numeric,
    owner_type         text,
    owner_type_basis   text[],
    rental_status      text,
    rental_basis       text[],
    classification_version text,
    owner_mailing_city text,
    owner_mailing_state text,
    owner_mailing_zip  text,
    situs_address      text,
    tract_geoid        text,
    tier               text NOT NULL DEFAULT 'D' CHECK (tier IN ('A', 'B', 'C', 'D')),
    tier_reasons       text[] NOT NULL DEFAULT '{}',
    source_row_locator text NOT NULL,
    retrieved_at       timestamptz NOT NULL,
    source_as_of_date  date,
    pipeline_version   text NOT NULL,
    created_at         timestamptz NOT NULL DEFAULT now(),
    UNIQUE (snapshot_id, county, parcel_id),
    CONSTRAINT parcel_county_identity_fkey FOREIGN KEY (county,county_fips,dor_county_code)
        REFERENCES county_registry(county,county_fips,dor_county_code)
);

CREATE INDEX IF NOT EXISTS parcel_county_parcel_idx ON parcel (county, parcel_id);
CREATE INDEX IF NOT EXISTS parcel_build_idx         ON parcel (build_id);
CREATE INDEX IF NOT EXISTS parcel_build_county_parcel_idx ON parcel (build_id, county, parcel_id);
CREATE INDEX IF NOT EXISTS parcel_housing_idx       ON parcel (housing_membership);
CREATE INDEX IF NOT EXISTS parcel_dor_code_idx      ON parcel (dor_uc_mapped);
CREATE INDEX IF NOT EXISTS parcel_tract_idx         ON parcel (tract_geoid);
CREATE INDEX IF NOT EXISTS parcel_tier_idx          ON parcel (tier);

CREATE TABLE IF NOT EXISTS owner_observation (
    observation_id  bigserial PRIMARY KEY,
    snapshot_id     text NOT NULL REFERENCES snapshot(snapshot_id) ON DELETE CASCADE,
    county          text NOT NULL,
    parcel_id       text NOT NULL,
    line_no         integer,
    name_raw        text NOT NULL,
    name_normalized text NOT NULL,
    name_type       text,
    rule            text,
    source_row_locator text NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS owner_obs_parcel_idx ON owner_observation (snapshot_id, county, parcel_id);
CREATE INDEX IF NOT EXISTS owner_obs_name_idx   ON owner_observation (name_normalized);

CREATE TABLE IF NOT EXISTS exception (
    exception_id      bigserial PRIMARY KEY,
    snapshot_id       text REFERENCES snapshot(snapshot_id) ON DELETE CASCADE,
    category          text NOT NULL,
    county            text,
    parcel_id         text,
    source_id         text,
    row_locator       text,
    details           jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at        timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS exception_category_idx ON exception (category);
CREATE INDEX IF NOT EXISTS exception_snapshot_idx ON exception (snapshot_id);

CREATE TABLE IF NOT EXISTS pipeline_run (
    run_id          bigserial PRIMARY KEY,
    pipeline_version text NOT NULL,
    command         text NOT NULL,
    started_at      timestamptz NOT NULL,
    finished_at     timestamptz,
    status          text NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'ok', 'failed')),
    counts          jsonb NOT NULL DEFAULT '{}'::jsonb,
    error           text
);

COMMIT;

CREATE TABLE IF NOT EXISTS tract_acs (
    tract_geoid             text PRIMARY KEY,
    county                  text NOT NULL,
    county_fips             text NOT NULL,
    tract_name              text,
    acs_vintage             text NOT NULL,
    occupied_units          numeric,
    renter_units            numeric,
    population              numeric,
    median_grapi            numeric,
    median_grapi_moe        numeric,
    grapi_topcoded          boolean NOT NULL DEFAULT false,
    grapi_suppressed        boolean NOT NULL DEFAULT false,
    median_gross_rent       numeric,
    renter_median_income    numeric,
    b25070_total            numeric,
    b25070_not_computed     numeric,
    b25070_denominator      numeric,
    b25070_30_34            numeric,
    b25070_35_39            numeric,
    b25070_40_49            numeric,
    b25070_50plus           numeric,
    college_enrolled        numeric,
    snapshot_id             text REFERENCES snapshot(snapshot_id) ON DELETE CASCADE,
    source_row_locator      text,
    retrieved_at            timestamptz,
    source_as_of_date       date,
    pipeline_version        text NOT NULL,
    created_at              timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS tract_burden (
    tract_geoid             text PRIMARY KEY REFERENCES tract_acs(tract_geoid) ON DELETE CASCADE,
    formula_version         text NOT NULL,
    share30_pct             numeric,
    share30_moe_pp          numeric,
    share50_pct             numeric,
    share50_moe_pp          numeric,
    cv_grapi                numeric,
    cv_share30              numeric,
    rank_grapi              numeric,
    rank_share30            numeric,
    index_two_part          numeric,
    flag_cv_grapi           boolean NOT NULL DEFAULT false,
    flag_cv_share30         boolean NOT NULL DEFAULT false,
    flag_student25          boolean NOT NULL DEFAULT false,
    flag_low_renter_units   boolean NOT NULL DEFAULT false,
    housing_parcels         integer,
    housing_units           numeric,
    tier_a_parcels          integer,
    all_parcels             integer,
    snapshot_id             text,
    created_at              timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS entity_candidate (
    candidate_id    bigserial PRIMARY KEY,
    match_key       text NOT NULL,
    cor_number      text NOT NULL,
    cor_name        text NOT NULL,
    status          text,
    filing_type     text,
    snapshot_id     text REFERENCES snapshot(snapshot_id) ON DELETE CASCADE,
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (snapshot_id, match_key, cor_number)
);

CREATE INDEX IF NOT EXISTS entity_candidate_key_idx ON entity_candidate (match_key);

CREATE TABLE IF NOT EXISTS owner_link (
    link_id         bigserial PRIMARY KEY,
    snapshot_id     text NOT NULL,
    build_id        text NOT NULL,
    county          text NOT NULL,
    parcel_id       text NOT NULL,
    name_raw        text NOT NULL,
    match_key       text NOT NULL,
    match_status    text NOT NULL CHECK (match_status IN ('unique', 'ambiguous', 'none')),
    candidate_id    bigint REFERENCES entity_candidate(candidate_id),
    rules_version   text NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (build_id, county, parcel_id, match_key)
);

CREATE INDEX IF NOT EXISTS owner_link_parcel_idx ON owner_link (build_id, county, parcel_id);
CREATE INDEX IF NOT EXISTS owner_link_status_idx ON owner_link (match_status);
