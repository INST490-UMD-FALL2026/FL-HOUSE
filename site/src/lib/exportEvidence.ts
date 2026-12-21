import type { Bootstrap, Row, Selection, OwnerDetail } from "../types";
import { download, scenarios } from "./analysis";
import { ownerParams } from "./selection";
import { getJSON } from "./api";
import {
  populationJSON,
  assertPopulationCounty,
  type PopulationManifest,
  type PopulationCounty,
} from "./population";
import { derivationJSON } from "./derivation";
import { ownerTypeSensitivity } from "./ownershipComparison";
import { parcelMeta, parcelParams } from "./parcels";
import {
  researchJSON,
  salesComparison,
  type ResearchManifest,
  type SalesData,
  type ProfileList,
  type ProfileDetail,
} from "./research";
import {
  assertConcentrationManifest,
  concentrationJSON,
  loadConcentrationCounty,
} from "./concentration";
import { Told } from "./failure";

// Profiles are downloaded without their stored notes; the scope note describes the export.
function withoutNotes(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(withoutNotes);
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value)
        .filter(([key]) => key !== "limits" && key !== "review_status")
        .map(([key, inner]) => [key, withoutNotes(inner)]),
    );
  }
  return value;
}

export type ExportKind =
  | "places"
  | "owners"
  | "parcels"
  | "population"
  | "transfers"
  | "profiles"
  | "ranking"
  | "example";
export async function exportEvidence(
  kind: ExportKind,
  {
    data,
    rows,
    selection: state,
  }: { data: Bootstrap; rows: Row[]; selection: Selection },
) {
  if (kind === "places" && state.mapLayer === "name_distribution") {
    const manifest = assertConcentrationManifest(
      await concentrationJSON("/manifest", data.release_id, null),
      data.release_id,
    );
    const counties = [
      ...new Set([
        state.county,
        ...state.pins
          .map((id) => rows.find((r) => r.tract_geoid === id)?.county)
          .filter((c): c is Selection["county"] => !!c),
      ]),
    ];
    const evidence = await Promise.all(
      counties.map((county) =>
        loadConcentrationCounty(
          manifest,
          county,
          state.nameCohort || "all_public_organizations",
        ),
      ),
    );
    download(
      "flhouse-recorded-name-distribution.json",
      JSON.stringify(
        {
          schema: "recorded-name-map-export-v1",
          exported_at: new Date().toISOString(),
          selection: state,
          manifest,
          evidence,
          scope_note:
            "Every tract in the selected county and in the counties of the tracts you added to the comparison. The score counts only parcels whose organization name the site shows; coverage counts all housing parcels. These are counts, not survey estimates, and they don't show who controls a property, whether it is rented or whether any law was broken. The owner-type, name search and transfer filters don't apply.",
        },
        null,
        2,
      ),
    );
    return;
  }
  if (kind === "population") {
    const manifest = await populationJSON<PopulationManifest>(
      "/manifest",
      data.release_id,
      null,
    );
    const housing = state.populationHousing || "baseline_six_codes";
    const population = assertPopulationCounty(
      await populationJSON<PopulationCounty>(
        "/county?" +
          new URLSearchParams({
            county: state.county,
            housing_scope: housing,
          }),
        data.release_id,
        manifest.population_id,
      ),
      state.county,
      housing,
    );
    download(
      "flhouse-" + state.county + "-" + housing + "-population.json",
      JSON.stringify(
        {
          schema: "flhouse-population-export-v1",
          exported_at: new Date().toISOString(),
          manifest,
          selection: state,
          population,
          scope_note:
            "Counts of recorded names across the whole county. The name filters on the page don't apply. People's names are left out. A recorded name isn't a confirmed owner.",
        },
        null,
        2,
      ),
    );
    return;
  }
  if (kind === "parcels") {
    const manifest = await parcelMeta(data.release_id);
    const response = await fetch(
      "/api/investigation/parcels/export.csv?" +
        parcelParams(state, data.release_id, manifest.parcel_release_id),
    );
    if (!response.ok)
      throw new Told(
        response.status === 409
          ? "The data was updated while this page was open. Reload the page, then download again."
          : "We couldn't make the parcel download right now. Try again in a moment.",
      );
    if (
      response.headers.get("X-Investigation-Release") !== data.release_id ||
      response.headers.get("X-Parcel-Release") !== manifest.parcel_release_id
    )
      throw new Told(
        "The data was updated while this page was open. Reload the page, then download again.",
      );
    if (!response.headers.get("content-type")?.includes("text/csv"))
      throw new Told("The parcel download came back in a form we didn't expect, so we didn't save it. Try again.");
    download(
      "flhouse-public-parcels-" +
        (state.parcelScope === "group" && state.group
          ? "group-" + state.group
          : state.county) +
        ".csv",
      await response.text(),
      "text/csv",
    );
    return;
  }
  if (kind === "transfers" || kind === "profiles") {
    const manifest = await researchJSON<ResearchManifest>(
      "/manifest",
      data.release_id,
      null,
    );
    if (kind === "transfers") {
      const sales = await researchJSON<SalesData>(
        "/sales/" + state.county,
        data.release_id,
        manifest.research_id,
      );
      const requested = state.transferCohort || "all_recorded_event_keys";
      const cohort = sales.cohort_definitions?.[requested]
        ? requested
        : "all_recorded_event_keys";
      const scope = state.transferScope || "all_uses";
      const comparison = salesComparison(
        sales.cohorts || [],
        scope,
        cohort,
        state.transferDenominator === "classified",
      );
      const conditional =
        state.county === "duval" && state.derivationView === "open"
          ? await derivationJSON(data.release_id)
          : null;
      download(
        "flhouse-recorded-transfers-" + state.county + ".json",
        JSON.stringify(
          {
            schema: "flhouse-research-export-v1",
            exported_at: new Date().toISOString(),
            manifest,
            selection: {
              ...state,
              transferCohort: cohort,
              transferScope: scope,
            },
            comparison,
            sales,
            conditional_recorded_field_sensitivity: conditional
              ? {
                  selection: {
                    scenario:
                      state.derivationScenario || "strict_evidence_only",
                    scope: state.derivationScope || "retained_current_housing",
                    cohort: state.derivationCohort || "all_recorded_event_keys",
                    period: state.derivationPeriod || "2023-2026 partial",
                  },
                  evidence: conditional,
                }
              : null,
            scope_note:
              "Every transfer we kept for the county. The tract, name and property filters don't apply. Name categories are guesses from the name, not confirmed buyers. The Duval buyer check, if included, is a separate guess based on the next recorded seller.",
          },
          null,
          2,
        ),
      );
    } else {
      const profiles = await researchJSON<ProfileList>(
        "/profiles?county=" + state.county,
        data.release_id,
        manifest.research_id,
      );
      const selected = profiles.items.find((p) => p.group_id === state.group);
      const detail = selected
        ? await researchJSON<ProfileDetail>(
            "/profiles/" + encodeURIComponent(selected.profile_id),
            data.release_id,
            manifest.research_id,
          )
        : null;
      download(
        "flhouse-company-research-" + state.county + ".json",
        JSON.stringify(
          {
            schema: "flhouse-research-export-v1",
            exported_at: new Date().toISOString(),
            manifest,
            selection: state,
            profiles: withoutNotes(profiles),
            selected_profile: withoutNotes(detail),
            scope_note:
              "The 25 organization names in the county with the most housing parcels, and a summary of the selected profile. The full lists of chains and filing rows are on the site, not in this file. Nothing here confirms who controls a company, and profiles can't be added together.",
          },
          null,
          2,
        ),
      );
    }
    return;
  }
  const owner = state.group
    ? await getJSON<OwnerDetail>(
        "/owners/" + state.group + "?" + ownerParams(state, data.release_id),
      )
    : null;

  if (owner && (owner.release_id !== data.release_id || owner.group.id !== state.group))
    throw new Told("The data was updated while this page was open. Reload the page, then download again.");
  const record = {
    schema: "flhouse-investigation-v2",
    exported_at: new Date().toISOString(),
    release_id: data.release_id,
    source: data.meta,
    selection: state,
    coverage: data.coverage,
    selected_tract:
      data.tracts.find((t) => t.tract_geoid === state.tract) || null,
    owner_type_sensitivity: ownerTypeSensitivity(rows, state),
    corrected_uncertainty: state.tract
      ? data.uncertainty.tracts[state.tract]
      : null,
    pinned_tracts: state.pins.map((id) => ({
      tract: data.tracts.find((t) => t.tract_geoid === id),
      corrected_uncertainty: data.uncertainty.tracts[id],
    })),
    uncertainty_provenance: {
      method: data.uncertainty.method,
      sources: data.uncertainty.sources,
    },
    recorded_name_evidence: owner,
    weight_scenarios:
      kind === "ranking"
        ? scenarios(rows, state.county, state.excludeStudents)
        : null,
    limits:
      "Name groups, company matches and owner types are set by rule from the records. These records don't show who really owns a company, what tenants experience or what causes what.",
  };
  download(
    "flhouse-investigation-" + (state.tract || state.county) + ".json",
    JSON.stringify(record, null, 2),
  );
}
