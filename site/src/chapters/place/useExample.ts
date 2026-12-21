import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { SOURCES } from "../../content";
import { useWorkspace } from "../../workspace";
import { useNeighborhood, isMissing } from "../../app/queries";
import { EXAMPLES, readExample, type ExampleSelection } from "../../lib/discovery";
import { ownerParams, readSelection } from "../../lib/selection";
import { getJSON } from "../../lib/api";
import { loadTractNames } from "../../lib/example";
import type { OwnerDetail, Selection } from "../../types";

const PARAM: Record<keyof ExampleSelection, string> = {
  tract: "egTract",
  threshold: "egThreshold",
  group: "egGroup",
  extent: "egExtent",
  housing: "egHousing",
};

export function useExample() {
  const { data, rows } = useWorkspace();
  const [q] = useSearchParams();
  const navigate = useNavigate();
  const location = useLocation();
  const eg = readExample(q);
  const example = EXAMPLES.find((e) => e.id === eg.tract)!;
  const tract = rows.find((r) => r.tract_geoid === eg.tract) ?? null;
  const uncertainty = data.uncertainty.tracts[eg.tract] ?? null;

  const scope = useMemo(
    () =>
      readSelection(
        new URLSearchParams({
          county: example.county,
          tract: example.id,
          category: "all",
          local: "1",
          metric: eg.threshold === 50 ? "share50_pct" : "share30_pct",
        }),
        rows,
      ),
    [rows, example.county, example.id, eg.threshold],
  );

  const names = useQuery({
    queryKey: ["example-names", eg.tract, data.release_id],
    enabled: !!tract,
    staleTime: Infinity,
    queryFn: ({ signal }) => loadTractNames(scope, data.release_id, signal),
  });

  const followed = SOURCES.workedExample;
  const selectedGroup = eg.group
    ? (names.data?.find((g) => g.id === eg.group)?.id ?? null)
    : eg.tract === followed.tractId
      ? (names.data?.find((g) => g.name === followed.recordedName)?.id ?? null)
      : null;

  const geometry = useNeighborhood(data, tract ? eg.tract : null);

  const owner = useQuery({
    queryKey: ["example-owner", eg.tract, selectedGroup, data.release_id],
    enabled: !!selectedGroup,
    queryFn: async ({ signal }) => {
      const value = await getJSON<OwnerDetail>(
        "/owners/" +
          selectedGroup +
          "?" +
          ownerParams({ ...scope, group: selectedGroup }, data.release_id),
        signal,
      );
      if (
        value.release_id !== data.release_id ||
        value.group.id !== selectedGroup ||
        value.scope.tract_geoid !== eg.tract ||
        value.scope.county !== example.county ||
        value.scope.category !== "all"
      )
        throw new Error("These name records don't match this place and data release.");
      return value;
    },
  });

  function update(patch: Partial<ExampleSelection>) {
    const next = new URLSearchParams(q);
    for (const [key, value] of Object.entries(patch) as Array<
      [keyof ExampleSelection, ExampleSelection[keyof ExampleSelection]]
    >) {
      if (value === null) next.delete(PARAM[key]);
      else next.set(PARAM[key], String(value));
    }
    navigate(
      { pathname: "/workspace/", search: "?" + next, hash: location.hash },
      { preventScrollReset: true, replace: true },
    );
  }

  const selection = useMemo<Selection>(
    () => ({ ...scope, group: selectedGroup }),
    [scope, selectedGroup],
  );

  return {
    example,
    eg,
    tract,
    uncertainty,
    selection,
    names,
    owner,
    geometry,
    geometryMissing: isMissing(geometry.error),
    selectedGroup,
    selectedName: names.data?.find((g) => g.id === selectedGroup) ?? null,
    update,

    unknownRequestedName: !!eg.group && !!names.data && !selectedGroup,
  };
}
export type Example = ReturnType<typeof useExample>;
