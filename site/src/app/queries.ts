import { useQuery } from "@tanstack/react-query";
import { APIError, getJSON } from "../lib/api";
import type { Bootstrap, County } from "../types";

export type Neighborhood = {
  release_id: string;
  tract_geoid: string;
  county: County;
  geometry_source_date: string;
  record_as_of_date: string;
  counts: Record<string, number>;
  geo: {
    type: "FeatureCollection";
    features: Array<{
      type: "Feature";
      geometry: unknown;
      properties: {
        parcel_id: string;
        group_id: string;
        units: number | null;
        use_code: string;
        [key: string]: unknown;
      };
    }>;
  };
  groups: Array<{ id: string; name: string; parcels: number; known_units: number }>;
  limitations?: string[];
};

export function useNeighborhood(data: Bootstrap, tract: string | null, enabled = true) {
  return useQuery({
    queryKey: ["neighborhood", tract, data.release_id],
    enabled: enabled && !!tract,
    staleTime: Infinity,
    retry: (count, error) =>
      !(error instanceof APIError && error.status === 404) && count < 1,
    queryFn: async ({ signal }) => {
      const value = await getJSON<Neighborhood>(
        "/neighborhood/" + tract + "?release_id=" + data.release_id,
        signal,
      );
      if (value.release_id !== data.release_id || value.tract_geoid !== tract)
        throw new Error("These parcel outlines belong to a different place or data release.");
      return value;
    },
  });
}

export const isMissing = (error: unknown) =>
  error instanceof APIError && error.status === 404;
