CREATE TABLE IF NOT EXISTS county_registry (
    county text PRIMARY KEY CHECK (county ~ '^[a-z][a-z0-9_]{1,31}$'),
    county_fips text NOT NULL UNIQUE CHECK (county_fips ~ '^[0-9]{5}$'),
    dor_county_code smallint NOT NULL UNIQUE CHECK (dor_county_code BETWEEN 1 AND 99),
    UNIQUE (county,county_fips,dor_county_code)
);
INSERT INTO county_registry VALUES ('duval','12031',26),('leon','12073',47)
    ON CONFLICT (county) DO NOTHING;
ALTER TABLE parcel DROP CONSTRAINT IF EXISTS parcel_county_check;
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='parcel'::regclass
                   AND conname='parcel_county_identity_fkey') THEN
        ALTER TABLE parcel ADD CONSTRAINT parcel_county_identity_fkey
            FOREIGN KEY(county,county_fips,dor_county_code)
            REFERENCES county_registry(county,county_fips,dor_county_code);
    END IF;
END $$;
