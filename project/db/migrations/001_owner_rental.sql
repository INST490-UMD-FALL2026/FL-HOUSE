ALTER TABLE parcel ADD COLUMN IF NOT EXISTS owner_mailing_address text;
ALTER TABLE parcel ADD COLUMN IF NOT EXISTS homestead_exemption numeric;
ALTER TABLE parcel ADD COLUMN IF NOT EXISTS owner_type text;
ALTER TABLE parcel ADD COLUMN IF NOT EXISTS owner_type_basis text[];
ALTER TABLE parcel ADD COLUMN IF NOT EXISTS rental_status text;
ALTER TABLE parcel ADD COLUMN IF NOT EXISTS rental_basis text[];
ALTER TABLE parcel ADD COLUMN IF NOT EXISTS classification_version text;
