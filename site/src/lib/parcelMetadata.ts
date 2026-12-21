import { APIError, patient } from "./api.ts";
import type { County } from "../types";
export type MetadataManifest = {
  schema_version: "exact-parcel-metadata-v1";
  scope_kind: "retained_nonwithheld_exact_metadata";
  release_id: string;
  lookup_release_id: string;
  main_source_sha256: string;
  named_parcel_release_id: string;
  withholding_rule_version: string;
  dates: Record<string, string>;
  limitations: string[];
  lookup_mode: "county_and_exact_identifier_only";
  identity_scope: string;
};
export type ParcelMetadata = {
  county: County;
  parcel_id: string;
  source_presence: "both" | "nal_only" | "county_only";
  housing_membership: "yes" | "no" | "unknown";
  nal_use_code: string | null;
  nal_use_state: string;
  nal_units: number | null;
  nal_unit_state: string;
  county_use_code: string | null;
  county_crosswalk_code: string | null;
  county_use_state: string;
  county_unit_proxy: number | null;
  county_unit_state: string;
  source_code_relation:
    "same_code" | "different_code" | "unavailable_comparison";
  public_group_id: string | null;
  public_name: string | null;
  public_owner_type: "business" | "government" | "other_organization" | null;
  public_tract_geoid: string | null;
};
export type MetadataResult = Omit<
  MetadataManifest,
  "main_source_sha256" | "lookup_mode" | "identity_scope"
> & { item: ParcelMetadata };
const digest = /^[a-f0-9]{64}$/;
const fields = [
  "county",
  "parcel_id",
  "source_presence",
  "housing_membership",
  "nal_use_code",
  "nal_use_state",
  "nal_units",
  "nal_unit_state",
  "county_use_code",
  "county_crosswalk_code",
  "county_use_state",
  "county_unit_proxy",
  "county_unit_state",
  "source_code_relation",
  "public_group_id",
  "public_name",
  "public_owner_type",
  "public_tract_geoid",
];
function fail(): never {
  throw new Error(
    "The parcel record didn't match what was asked for, so it isn't shown.",
  );
}
function object(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value);
}
function closed(value: Record<string, unknown>, allowed: string[]) {
  if (Object.keys(value).some((key) => !allowed.includes(key))) fail();
}
function member(value: unknown, allowed: unknown[]) {
  if (!allowed.includes(value)) fail();
}
export function normalizeMetadataIdentifier(county: County, input: string) {
  const value = input.trim().toUpperCase();
  if (!value || value.length > 80 || !/^[A-Z0-9 ._/-]+$/.test(value))
    throw new Error(
      "Type the parcel ID using only letters, numbers, spaces, periods, underscores, slashes or hyphens.",
    );
  return county === "duval" ? value.replaceAll(" ", "") : value;
}
function identity(value: Record<string, unknown>, release: string) {
  if (
    value.schema_version !== "exact-parcel-metadata-v1" ||
    value.scope_kind !== "retained_nonwithheld_exact_metadata" ||
    value.release_id !== release ||
    !digest.test(String(value.lookup_release_id)) ||
    !digest.test(String(value.named_parcel_release_id))
  )
    fail();
  member(value.withholding_rule_version, [
    "source-field-withholding-v1",
    "source-field-withholding-v2",
  ]);
  if (
    !object(value.dates) ||
    Object.values(value.dates).some((v) => typeof v !== "string") ||
    !Array.isArray(value.limitations) ||
    value.limitations.some((v) => typeof v !== "string")
  )
    fail();
  const dates = value.dates as Record<string, unknown>;
  const dateKeys = [
    "nal_product",
    "assessment_basis",
    "duval_county_label",
    "leon_county_retained",
    "protection_observations",
    "field_effective_dates",
  ];
  closed(dates, dateKeys);
  if (dateKeys.some((key) => typeof dates[key] !== "string" || !dates[key]))
    fail();
}
export function assertMetadataManifest(
  value: unknown,
  release: string,
): MetadataManifest {
  if (!object(value)) fail();
  closed(value, [
    "schema_version",
    "scope_kind",
    "release_id",
    "lookup_release_id",
    "main_source_sha256",
    "named_parcel_release_id",
    "withholding_rule_version",
    "dates",
    "limitations",
    "lookup_mode",
    "identity_scope",
  ]);
  identity(value, release);
  if (
    !digest.test(String(value.main_source_sha256)) ||
    value.lookup_mode !== "county_and_exact_identifier_only" ||
    typeof value.identity_scope !== "string"
  )
    fail();
  return value as MetadataManifest;
}
export function assertMetadataResult(
  value: unknown,
  manifest: MetadataManifest,
  county: County,
  identifier: string,
): MetadataResult {
  if (!object(value)) fail();
  closed(value, [
    "schema_version",
    "scope_kind",
    "release_id",
    "lookup_release_id",
    "named_parcel_release_id",
    "withholding_rule_version",
    "item",
    "dates",
    "limitations",
  ]);
  identity(value, manifest.release_id);
  if (
    value.lookup_release_id !== manifest.lookup_release_id ||
    value.named_parcel_release_id !== manifest.named_parcel_release_id ||
    value.withholding_rule_version !== manifest.withholding_rule_version ||
    !object(value.item)
  )
    fail();
  if (
    Object.keys(manifest.dates).some(
      (key) =>
        (value.dates as Record<string, unknown>)[key] !== manifest.dates[key],
    )
  )
    fail();
  const row = value.item;
  closed(row, fields);
  if (
    fields.some((key) => !(key in row)) ||
    row.county !== county ||
    row.parcel_id !== normalizeMetadataIdentifier(county, identifier)
  )
    fail();
  member(row.source_presence, ["both", "nal_only", "county_only"]);
  member(row.housing_membership, ["yes", "no", "unknown"]);
  member(row.source_code_relation, [
    "same_code",
    "different_code",
    "unavailable_comparison",
  ]);
  for (const [key, pattern] of [
    ["nal_use_code", /^\d{3}$/],
    ["county_use_code", /^\d{4}$/],
    ["county_crosswalk_code", /^\d{3}$/],
  ] as const)
    if (
      row[key] !== null &&
      (typeof row[key] !== "string" || !pattern.test(row[key] as string))
    )
      fail();
  member(row.nal_use_state, [
    "three_digit_000_099",
    "blank",
    "invalid_non_numeric",
    "invalid_numeric_width",
    "outside_documented_000_099",
    "not_in_source",
  ]);
  member(row.county_use_state, [
    "four_digit_local",
    "blank",
    "invalid_format",
    "not_in_source",
  ]);
  member(row.nal_unit_state, [
    "positive",
    "zero",
    "missing",
    "invalid",
    "not_in_source",
  ]);
  member(row.county_unit_state, [
    "positive",
    "zero",
    "unavailable_no_RM_observation",
    "ambiguous_multiple_RM_per_building",
    "invalid_RM_value",
    "incomplete_blank_RM_value",
    "unavailable_in_retained_county_fieldset",
    "not_in_source",
  ]);
  for (const [key, stateKey] of [
    ["nal_units", "nal_unit_state"],
    ["county_unit_proxy", "county_unit_state"],
  ] as const) {
    const n = row[key],
      state = row[stateKey];
    if (n !== null && (!Number.isSafeInteger(n) || Number(n) < 0)) fail();
    if (state === "positive" && (n === null || Number(n) <= 0)) fail();
    if (state === "zero" && n !== 0) fail();
    if (state !== "positive" && state !== "zero" && n !== null) fail();
  }
  if (row.public_group_id === null) {
    if (
      row.public_name !== null ||
      row.public_owner_type !== null ||
      row.public_tract_geoid !== null
    )
      fail();
  } else {
    if (
      typeof row.public_group_id !== "string" ||
      !/^name_[a-f0-9]{24}$/.test(row.public_group_id) ||
      typeof row.public_name !== "string" ||
      !row.public_name ||
      row.public_name.length > 500
    )
      fail();
    member(row.public_owner_type, [
      "business",
      "government",
      "other_organization",
    ]);
    if (
      row.public_tract_geoid !== null &&
      (typeof row.public_tract_geoid !== "string" ||
        !/^\d{11}$/.test(row.public_tract_geoid))
    )
      fail();
  }
  if (county === "leon" && row.county_unit_proxy !== null) fail();
  if (
    row.source_presence === "county_only" &&
    (row.housing_membership !== "unknown" ||
      row.nal_use_state !== "not_in_source" ||
      row.nal_unit_state !== "not_in_source" ||
      row.public_group_id !== null)
  )
    fail();
  if (
    row.source_presence === "nal_only" &&
    row.county_use_state !== "not_in_source"
  )
    fail();
  return value as MetadataResult;
}
export async function metadataJSON(
  path: string,
  signal?: AbortSignal,
): Promise<unknown> {
  const response = await fetch("/api/investigation/parcel-metadata" + path, {
    signal: patient(signal),
    headers: { Accept: "application/json" },
  });
  if (!response.ok)
    throw new APIError(
      response.status,
      response.status === 404
        ? "No record for that exact ID."
        : response.status === 409
          ? "The data changed. Reload the page."
          : response.status === 422
            ? "Check the county and the parcel ID."
            : "The parcel record didn't load. Try again.",
    );
  try {
    return await response.json();
  } catch {
    return fail();
  }
}
