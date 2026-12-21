import { useEffect, useMemo, useState } from "react";
import { useWorkspace } from "../../workspace";
import { Chapter, Section } from "../../ui/Chapter";
import { Scrolly } from "../../ui/Scrolly";
import { Figure, State } from "../../ui/Bits";
import { NameEvidence } from "../../ui/NameEvidence";
import { NameFootprint, NameTotals, useNameRecord } from "../../ui/NamePeek";
import { RowPager, useRows } from "../../ui/Rows";
import { Locator } from "../../viz/Locator";
import { ParcelMap } from "../../viz/ParcelMap";
import { cap, fmt, noHomeCount, short } from "../../lib/analysis";
import { EXAMPLES } from "../../lib/discovery";
import {
  excludedHouseholds,
  highRelativeError,
  longDate,
  onePlace,
  thresholdEvidence,
  tractCounts,
  type Threshold,
} from "../../lib/example";
import { fitBounds, geometryBounds, geometryPath, isGeometry, type Geometry } from "../../lib/geo";
import { HouseholdFigure } from "./HouseholdFigure";
import { HousingDefinitions } from "./HousingDefinitions";
import { TractAmong } from "./TractAmong";
import { useExample, type Example } from "./useExample";
import { useMedia, useReducedMotion, useViewportHeight } from "../../hooks";
import "./place.css";
import { failure } from "../../lib/failure";

function ExampleTools({ ex }: { ex: Example }) {
  return (
    <>
      <label className="field">
        <span>Tract</span>
        <select
          value={ex.eg.tract}
          onChange={(e) => ex.update({ tract: e.target.value, group: null, extent: "full" })}
        >
          {EXAMPLES.map((e) => (
            <option key={e.id} value={e.id}>
              {cap(e.county)} County · tract {short(e.id)}
            </option>
          ))}
        </select>
      </label>
      <div className="field">
        <span>Threshold</span>
        <div className="seg" role="group" aria-label="Rent threshold">
          {([30, 50] as const).map((t) => (
            <button
              key={t}
              type="button"
              aria-pressed={ex.eg.threshold === t}
              onClick={() => ex.update({ threshold: t })}
            >
              {t}% of income
            </button>
          ))}
        </div>
      </div>
    </>
  );
}

function SurveyFigure({ ex, stage }: { ex: Example; stage: number }) {
  const { data, rows } = useWorkspace();
  const tract = ex.tract!;
  const uncertainty = ex.uncertainty!;
  const values = thresholdEvidence(uncertainty, ex.eg.threshold);
  const active = values.find((v) => v.selected)!;

  const [view, setView] = useState<"picture" | "numbers">("picture");

  useEffect(() => setView("picture"), [stage]);

  const viewport = useViewportHeight();
  const roomy = useMedia("(min-width: 1000px) and (min-height: 720px)");
  const reduced = useReducedMotion();
  const pinned = roomy && !reduced;
  const fit = pinned ? viewport - (viewport < 760 ? 600 : viewport < 900 ? 575 : 650) : undefined;
  const period =
    typeof tract.context.acs_vintage === "string"
      ? tract.context.acs_vintage.replace("-", "–")
      : "period unavailable";
  const county = useMemo(
    () =>
      data.geo.features.filter(
        (f) => rows.find((r) => r.tract_geoid === f.properties.geoid)?.county === tract.county,
      ),
    [data, rows, tract.county],
  );
  return (
    <Figure
      className="survey-fig"
      label={
        <>
          <i className="dot" style={{ ["--sw" as string]: "var(--src-acs)" }} /> Census survey ·
          ACS {period} · table B25070
        </>
      }
      title={cap(tract.county) + " County · tract " + short(tract.tract_geoid)}
      tools={<ExampleTools ex={ex} />}
      foot={
        <div className="survey-foot">
          <div className="seg" role="group" aria-label="What this figure shows">
            <button type="button" aria-pressed={view === "picture"} onClick={() => setView("picture")}>
              The picture
            </button>
            <button type="button" aria-pressed={view === "numbers"} onClick={() => setView("numbers")}>
              The exact values
            </button>
          </div>
          <span>
            {view === "picture"
              ? "Switch to the exact values to see each count, its range and how the share is calculated."
              : "These are the numbers the picture is drawn from."}
          </span>
        </div>
      }
    >
      {view === "numbers" && (
        <div className="survey-exact">
          <div className="tbl-scroll" tabIndex={0} role="region" aria-label="Exact survey values">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Income spent on rent</th>
                  <th className="n">Households</th>
                  <th className="n">Share</th>
                  <th className="n">90% interval</th>
                </tr>
              </thead>
              <tbody>
                {values.map((v) => (
                  <tr key={v.threshold}>
                    <th>At least {v.threshold}%</th>
                    <td className="n">{v.estimate == null ? "Unavailable" : fmt(v.numerator)}</td>
                    <td className="n">{onePlace(v.estimate)}</td>
                    <td className="n">
                      {v.low == null ? "Unavailable" : onePlace(v.low) + " to " + onePlace(v.high)}
                    </td>
                  </tr>
                ))}
                <tr className="total">
                  <th>Households in the calculation</th>
                  <td className="n">{fmt(uncertainty.denominator)}</td>
                  <td className="n">100%</td>
                  <td className="n" />
                </tr>
              </tbody>
            </table>
          </div>
          <p className="note">
            Share = households at the threshold ÷ renter households whose rent could be
            compared with income. Rent includes utilities the household pays separately.
            The interval is the estimate plus or minus its 90% margin of error, which we
            calculate from the Census's replicate tables. We don't trim the ends, so an
            interval can run below 0% or above 100%.
          </p>
        </div>
      )}
      <div className="survey-picture" hidden={view !== "picture"}>
      <div className="survey-top">
        <div className={"survey-headline" + (stage >= 1 ? " is-on" : "")} aria-live="polite">
          {active.estimate == null ? (
            <p className="survey-none">
              The survey has no supported estimate at {ex.eg.threshold}% for this tract.
            </p>
          ) : (
            <>
              <p className="bignum survey-num">
                <span className="survey-about">About</span>
                {Math.round(active.estimate)}
                <span className="survey-pct">%</span>
              </p>
              <p className="survey-sentence">
                of renter households in the calculation spend{" "}
                <b>at least {ex.eg.threshold}% of their income</b> on rent and utilities.
              </p>
            </>
          )}
        </div>
        <div className="survey-locator">
          <Locator
            features={county}
            tract={tract.tract_geoid}
            label={
              "Where tract " + short(tract.tract_geoid) + " is in " + cap(tract.county) + " County"
            }
          />
          <p className="label">Where it is in {cap(tract.county)} County</p>
        </div>
      </div>
      <HouseholdFigure
        uncertainty={uncertainty}
        excluded={excludedHouseholds(tract, uncertainty)}
        threshold={ex.eg.threshold}
        stage={stage}
        fit={fit}
      />
      </div>
    </Figure>
  );
}

function SurveyScene({ ex }: { ex: Example }) {
  const tract = ex.tract!;
  const uncertainty = ex.uncertainty!;
  const values = thresholdEvidence(uncertainty, ex.eg.threshold);
  const [v30, v50] = values;
  const active = values.find((v) => v.selected)!;
  const excluded = excludedHouseholds(tract, uncertainty);
  const place = cap(tract.county) + " County tract " + short(tract.tract_geoid);
  const period =
    typeof tract.context.acs_vintage === "string"
      ? tract.context.acs_vintage.replace("-", "–")
      : "the survey's five-year period";
  const shaky = highRelativeError(uncertainty, ex.eg.threshold);
  const beats = [
    {
      id: "rent-estimate",
      kicker: "Step 1 of 7 · The place",
      title: "Start with one Census tract.",
      body: (
        <>
          <p>
            A Census tract is a small area the Census Bureau uses for statistics, usually
            home to a few thousand people. This one is {place}. The survey describes the
            tract as a whole and doesn't identify households or addresses.
          </p>
          <p>
            Each square is one renter household the Census estimates lives here,{" "}
            <b>{fmt(uncertainty.denominator)}</b> in all.
            {excluded != null && excluded > 0 && (
              <>
                {" "}
                Another {fmt(excluded)} renter households are left out because their rent
                can't be compared with their income (for example, they pay no cash rent
                or reported no income).
              </>
            )}
          </p>
          <p className="beat-aside">
            <b>Why tracts.</b> They are small enough to show differences between
            neighborhoods that a county-wide number hides, and the Census publishes rent
            and income for every one of them. Every map and ranking in chapter 4 is built
            from tracts like this one.
          </p>
        </>
      ),
    },
    {
      id: "rent-share",
      kicker: "Step 2 of 7 · The estimate",
      title:
        v30.estimate == null
          ? "The survey has no estimate at 30% for this tract."
          : `About ${Math.round(v30.estimate)}% spend at least 30% of their income on rent.`,
      body:
        v30.estimate == null ? (
          <p>
            Some tracts are too small or too uneven for the Census to publish a usable
            share. We show that as unavailable instead of filling in a number.
          </p>
        ) : (
          <>
            <p>
              The Census estimates that <b>{fmt(v30.numerator)}</b> of the{" "}
              {fmt(v30.denominator)} renter households here spend at least 30% of their
              income on rent and utilities. Housing research commonly calls a household
              rent-burdened at that level. With $100 of income, that is $30 or more.
            </p>
            <p className="beat-aside">
              <b>Where the estimate comes from.</b> The American Community Survey asks a
              sample of households every month. To have enough answers for an area this
              small, the Census pools five years of them, here {period}. So the number
              describes those years together, not this month's rents.
            </p>
          </>
        ),
    },
    {
      id: "what-is-counted",
      kicker: "Step 3 of 7 · Two thresholds",
      title: "The 50% group is inside the 30% group.",
      body: (
        <>
          {v50.estimate != null && (
            <p>
              At 50% of income, researchers call a household severely burdened. That is{" "}
              <b>{fmt(v50.numerator)}</b> households here, or {onePlace(v50.estimate)}.
            </p>
          )}
          <p>
            Every household above 50% is also above 30%, so the dark squares sit inside
            the lighter group. The two percentages count the same households twice if you
            add them, which is why we never do.
          </p>
          <p className="beat-aside">
            <b>Why show both.</b> The 30% line says how common the strain is. The 50%
            line says how deep it goes. A tract can be high on one and middling on the
            other, so chapter 4 lets you map either.
          </p>
          <fieldset className="scene-choice">
            <legend className="label">Which threshold should the figure lead with?</legend>
            <div className="seg">
              {([30, 50] as const).map((t: Threshold) => (
                <button
                  key={t}
                  type="button"
                  aria-pressed={ex.eg.threshold === t}
                  onClick={() => ex.update({ threshold: t })}
                >
                  At least {t}%
                </button>
              ))}
            </div>
          </fieldset>
        </>
      ),
    },
    {
      id: "rent-range",
      kicker: "Step 4 of 7 · The range",
      title: "The survey gives a range for each estimate.",
      body: (
        <>
          {active.low != null ? (
            <>
              <p>
                The Census asks a sample of households, so every estimate comes with a
                margin of error. For this tract, the true share at {ex.eg.threshold}% is
                most likely between <b>{onePlace(active.low)}</b> and{" "}
                <b>{onePlace(active.high)}</b>. We call that range the 90% interval, and
                the shaded band marks it. If the survey were run many times, about nine
                in ten of those ranges would catch the true share.
              </p>
              <p className="beat-aside">
                <b>How to use the range.</b> When two tracts' ranges overlap, the survey
                can't say which is really higher, even if their headline numbers are
                several points apart. Small tracts have wide ranges because fewer
                households were asked.
              </p>
            </>
          ) : (
            <p>The survey doesn't supply a margin of error for this estimate.</p>
          )}
          {shaky && (
            <p>
              We flag this estimate as shaky: its standard error is more than 30% of the
              estimate itself, so read it as a rough indication.
            </p>
          )}
          <p className="limit">
            <b>What this can't tell us.</b> The survey lets us compare rent burden between
            areas. It can't say what one household pays, and it doesn't say who owns the
            homes.
          </p>
        </>
      ),
    },
  ];
  return (
    <div className="wrap">
      <Scrolly
        beats={beats}
        label="The survey figure for the step being read"
        figure={(active) => <SurveyFigure ex={ex} stage={active} />}
      />
    </div>
  );
}

function ThreeCounts({ ex }: { ex: Example }) {
  const { data } = useWorkspace();
  const tract = ex.tract!;
  const feature = data.geo.features.find((f) => f.properties.geoid === tract.tract_geoid);
  const neighborhood = ex.geometry.data ?? null;
  const publicParcels = ex.names.data
    ? ex.names.data.reduce((sum, g) => sum + g.parcels, 0)
    : null;
  const counts = tractCounts(data, tract, publicParcels, neighborhood?.geometry_source_date ?? null);
  const drawn = useMemo(() => {
    if (!feature || !isGeometry(feature.geometry)) return null;
    const bounds = geometryBounds([feature.geometry]);
    if (!bounds) return null;
    const fit = fitBounds(bounds, 300, 190, 6);
    return {
      outline: geometryPath(feature.geometry, fit),
      parcels: (neighborhood?.geo.features ?? [])
        .filter((f) => isGeometry(f.geometry))
        .map((f) => ({ id: f.properties.parcel_id, d: geometryPath(f.geometry as Geometry, fit, 2) })),
    };
  }, [feature, neighborhood]);
  const panels = [
    {
      source: "acs",
      label: "Census survey · ACS " + counts.surveyPeriod,
      value: counts.households,
      unit: "renter households in the rent calculation",
      text: "An estimate of households. The survey publishes no locations, so the outline is empty.",
      art: "dashed",
      foot: "Outline only. Household locations aren't published.",
    },
    {
      source: "roll",
      label: "Property roll · assessed " + longDate(counts.assessmentDate),
      value: counts.units,
      unit: "recorded homes",
      text: "Homes recorded on the tract's housing parcels. A recorded home isn't a household, and it doesn't show that anyone rents it.",
      art: "solid",
      foot: noHomeCount(counts.missingUnitParcels),
    },
    {
      source: "roll",
      label: "Property roll · assessed " + longDate(counts.assessmentDate),
      value: counts.parcels,
      unit: "housing parcels",
      text: "A parcel is a piece of land with its own ID in county records. It could hold one home or many.",
      art: "parcels",
      foot:
        counts.publicParcels == null
          ? "Counting the parcels recorded to organizations…"
          : `${fmt(counts.publicParcels)} of ${fmt(counts.parcels)} are recorded to an organization` +
            (drawn?.parcels.length
              ? " and are outlined here" +
                (counts.geometryDate ? " (shapes from " + longDate(counts.geometryDate) + ")." : ".")
              : ex.geometryMissing
                ? ". We have no checked parcel shapes for this tract."
                : "."),
    },
  ];
  return (
    <Figure
      label={"Tract " + short(tract.tract_geoid) + " · one boundary, three counts"}
      title="Each source counts something different inside the same outline"
      foot={
        <>
          The outlines match because the place is the same. The numbers count different
          things, so they can't be added together or divided into each other.
        </>
      }
    >
      <ol className="counts3">
        {panels.map((p, i) => (
          <li key={i}>
            <p className="label">
              <i className="dot" style={{ ["--sw" as string]: `var(--src-${p.source})` }} /> {p.label}
            </p>
            <p className="bignum counts3-num">{p.value == null ? "—" : fmt(p.value)}</p>
            <p className="counts3-unit">{p.unit}</p>
            <p className="small counts3-text">{p.text}</p>
            {drawn && (
              <svg viewBox="0 0 300 190" className={"counts3-art is-" + p.art} aria-hidden="true">
                <path d={drawn.outline} className="counts3-outline" />
                {p.art === "parcels" &&
                  drawn.parcels.map((parcel) => (
                    <path key={parcel.id} d={parcel.d} className="counts3-parcel" />
                  ))}
              </svg>
            )}
            <p className="small muted">{p.foot}</p>
          </li>
        ))}
      </ol>
    </Figure>
  );
}

function NamesAndMap({ ex }: { ex: Example }) {
  const { data } = useWorkspace();
  const [query, setQuery] = useState("");
  const tract = ex.tract!;
  const feature = data.geo.features.find((f) => f.properties.geoid === tract.tract_geoid) ?? null;
  const all = ex.names.data ?? [];
  const needle = query.trim().toLocaleLowerCase("en-US");
  const shown = all.filter((g) => g.name.toLocaleLowerCase("en-US").includes(needle));
  const most = Math.max(1, ...all.map((g) => g.parcels));
  const selected = ex.selectedName;
  const neighborhood = ex.geometry.data ?? null;
  const list = useRows(shown, {
    reset: tract.tract_geoid + "|" + needle,
    show: shown.findIndex((g) => g.id === ex.selectedGroup),
  });
  return (
    <Figure
      className="names-fig"
      label={
        <>
          <i className="dot" style={{ ["--sw" as string]: "var(--src-roll)" }} /> Property roll ·{" "}
          {ex.example.label}
        </>
      }
      title="Organization names on the tract's housing parcels"
      tools={
        <div className="seg" role="group" aria-label="Map view">
          <button
            type="button"
            aria-pressed={ex.eg.extent === "full"}
            onClick={() => ex.update({ extent: "full" })}
          >
            Whole tract
          </button>
          <button
            type="button"
            disabled={!selected || !neighborhood}
            aria-pressed={ex.eg.extent === "selected"}
            onClick={() => ex.update({ extent: "selected" })}
          >
            Zoom to name
          </button>
        </div>
      }
      foot={
        neighborhood ? (
          <>
            Property records as of {longDate(neighborhood.record_as_of_date)}; parcel shapes
            from {longDate(neighborhood.geometry_source_date)}. These are land outlines,
            not buildings, and a blank area doesn't mean the land is empty.
          </>
        ) : (
          "Parcel shapes are checked one tract at a time. The name list works without them."
        )
      }
    >
      <div className="names-grid">
        <div className="names-map">
          {neighborhood ? (
            <ParcelMap
              tract={feature}
              neighborhood={neighborhood}
              selected={ex.selectedGroup}
              onSelect={(group) => ex.update({ group, extent: "full" })}
              closeup={ex.eg.extent === "selected" && !!selected}
              label={
                "Parcel outlines in " +
                ex.example.label +
                ". The highlighted parcels belong to the selected name. Use the list to choose a name."
              }
            />
          ) : ex.geometry.isPending ? (
            <State>Drawing the parcel outlines…</State>
          ) : ex.geometryMissing ? (
            <State>
              We have no checked parcel outlines for this tract, so there is no map here.
              That doesn't mean there are no parcels: the list still shows every
              organization name.
            </State>
          ) : (
            <State error onRetry={() => void ex.geometry.refetch()}>
              The parcel outlines didn't load.
            </State>
          )}
          <ul className="legend names-legend">
            <li>
              <i className="sw" style={{ ["--sw" as string]: "var(--signal)" }} /> selected name
            </li>
            <li>
              <i
                className="sw"
                style={{
                  ["--sw" as string]: "var(--data-wash)",
                  ["--sw-line" as string]: "var(--data-mid)",
                }}
              />{" "}
              other organization names
            </li>
            <li>
              <i className="sw names-sw-tract" /> tract boundary
            </li>
          </ul>
        </div>
        <div className="names-list">
          <label className="field">
            <span>
              {ex.names.data ? fmt(all.length) + " organization names · search" : "Loading names"}
            </span>
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Type part of a name"
            />
          </label>
          {ex.names.error ? (
            <State error onRetry={() => void ex.names.refetch()}>
              {failure(ex.names.error, "The names in this tract")}
            </State>
          ) : (
            <ol className="names-rows" aria-label="Organization names, most parcels first">
              {list.rows.map((g) => (
                <li key={g.id}>
                  <button
                    type="button"
                    aria-pressed={ex.selectedGroup === g.id}
                    onClick={() => ex.update({ group: g.id, extent: "full" })}
                  >
                    <span className="names-name">{g.name}</span>
                    <b className="num">{fmt(g.parcels)}</b>
                    <span className="names-bar" aria-hidden="true">
                      <i style={{ width: (100 * g.parcels) / most + "%" }} />
                    </span>
                  </button>
                </li>
              ))}
              {!ex.names.isPending && !shown.length && (
                <li className="names-empty">No organization name matches that search.</li>
              )}
            </ol>
          )}
          <RowPager rows={list} label="Pages of organization names" unit="names" />
          <div className="names-picked" aria-live="polite">
            {selected ? (
              <>
                <p className="label">Selected name</p>
                <p className="names-picked-name">{selected.name}</p>
                <p className="small">
                  <b>
                    {fmt(selected.parcels)} {selected.parcels === 1 ? "parcel" : "parcels"}
                  </b>{" "}
                  and {fmt(selected.known_units)} recorded{" "}
                  {selected.known_units === 1 ? "home" : "homes"} in this tract. Home counts can
                  be incomplete.
                </p>
              </>
            ) : (
              <p className="small">
                {ex.unknownRequestedName
                  ? "The name in this link isn't on this tract's list, and we haven't picked another one for you."
                  : "Choose a name to highlight its parcels on the map."}
              </p>
            )}
          </div>
        </div>
      </div>
    </Figure>
  );
}

function NameAcross({ ex }: { ex: Example }) {
  const county = ex.example.county;
  const record = useNameRecord(ex.selectedGroup, county);
  const detail = record.data?.group.id === ex.selectedGroup ? record.data : null;
  return (
    <Figure
      className="across"
      label={
        <>
          <i className="dot" style={{ ["--sw" as string]: "var(--src-roll)" }} /> Property roll ·{" "}
          {cap(county)} County
        </>
      }
      title={
        ex.selectedName
          ? `${ex.selectedName.name} in the rest of ${cap(county)} County`
          : "The selected name in the rest of the county"
      }
      foot={
        <>
          Chapter 5, Follow the records, lists every organization name this way, with a
          search box and the parcels behind each name.
        </>
      }
    >
      {!ex.selectedGroup ? (
        <State>
          Choose an organization name in the list above to see where else in the county it
          is recorded.
        </State>
      ) : record.error ? (
        <State error onRetry={() => void record.refetch()}>
          {failure(record.error, "This name's county record")}
        </State>
      ) : !detail ? (
        <State>Counting this name's parcels across the county…</State>
      ) : (
        <div className="across-body">
          <NameTotals detail={detail} county={county} />
          <NameFootprint detail={detail} county={county} tract={ex.eg.tract} tractLabel="this example's tract" />
          <p className="note">
            A name on parcels in several tracts shows that the same spelling was recorded
            there. It doesn't show one owner behind them.
          </p>
        </div>
      )}
    </Figure>
  );
}

function CarryOn({ ex }: { ex: Example }) {
  const { state, set } = useWorkspace();
  const tract = ex.tract!;
  const metric = ex.eg.threshold === 50 ? "share50_pct" : "share30_pct";
  const inUse =
    state.tract === ex.eg.tract &&
    state.group === ex.selectedGroup &&
    state.local &&
    state.metric === metric;
  return (
    <div className="example-carry">
      <div>
        <p className="label">Keep it for the chapters below</p>
        <p className="small" role="status">
          {inUse ? (
            <>
              <b>Set.</b> The map in chapter 4 and the name list in chapter 5 now open on
              tract {short(tract.tract_geoid)}
              {ex.selectedName ? " and " + ex.selectedName.name : ""}. Nothing on the page moved.
            </>
          ) : (
            <>
              The tools further down start on a whole county. This sets them to tract{" "}
              {short(tract.tract_geoid)}
              {ex.selectedName ? " and " + ex.selectedName.name : ""} without moving you from
              here.
            </>
          )}
        </p>
      </div>
      <div className="row">
        <button
          type="button"
          className="btn solid"
          aria-pressed={inUse}
          disabled={inUse}
          onClick={() =>
            set({
              county: ex.example.county,
              tract: ex.eg.tract,
              group: ex.selectedGroup,
              local: true,
              category: "all",
              metric,
              mapLayer: "measure",
              q: "",
              useCode: "",
              minParcels: "",
              maxParcels: "",
              minUnits: "",
              maxUnits: "",
              page: 1,
            })
          }
        >
          {inUse ? "In use in chapters 4 and 5" : "Use this tract and name in chapters 4 and 5"}
        </button>
      </div>
    </div>
  );
}

export function PlaceChapter() {
  const { data } = useWorkspace();
  const ex = useExample();
  if (!ex.tract || !ex.uncertainty)
    return (
      <Chapter id="understand" n={3} title="Read one place">
        <div className="wrap">
          <State error>This example tract isn't in the current data.</State>
        </div>
      </Chapter>
    );
  const tract = ex.tract;
  const owner = ex.owner.data?.group.id === ex.selectedGroup ? ex.owner.data : null;
  return (
    <Chapter
      id="understand"
      n={3}
      title="Read one place"
      lede={
        <p>
          Before comparing {fmt(data.tracts.length)} tracts, it helps to read one slowly.
          We follow a single tract through the survey, the property records and one
          company filing, and say at each step what the numbers count.
        </p>
      }
    >
      <SurveyScene ex={ex} />

      <Section
        id="neighborhood-records"
        part="Step"
        kicker="The property records"
        title="The same tract in the county's property records"
        intro={
          <p>
            The survey counts households but doesn't say where they live. The property
            roll lists parcels of land instead: one row per parcel, with the homes
            recorded on it and the name on the record. The tract boundary is the only
            thing the two sources share. No household is linked to a parcel.
          </p>
        }
      >
        <div className="stack" style={{ ["--gap" as string]: "2rem" }}>
          <ThreeCounts ex={ex} />
          <div className="names-intro prose">
            <p>
              <b>Who is on the records.</b> We only show names of organizations:
              companies, governments and other groups. Parcels recorded to a person
              aren't listed or drawn, so parts of the map are blank on purpose.
            </p>
          </div>
          <NamesAndMap ex={ex} />
        </div>
      </Section>

      <Section
        id="follow-records"
        part="Step"
        kicker="The company filing"
        title="From a recorded name to a company filing"
        intro={
          <>
            <p>
              A name on a property record can match a company registered with the state
              of Florida. That match is where research starts.
            </p>
            <p className="limit">
              <b>What a match can't tell us.</b> It doesn't show who owns, controls or
              manages the parcels, or who rents them.
            </p>
          </>
        }
      >
        {owner ? (
          <>
            <NameEvidence data={data} detail={owner} />
          </>
        ) : ex.owner.error ? (
          <State error onRetry={() => void ex.owner.refetch()}>
            {failure(ex.owner.error, "This name's record")}
          </State>
        ) : ex.selectedGroup || ex.names.isPending ? (
          <State>Loading the records for the selected name…</State>
        ) : (
          <State>
            Choose an organization name in the list above to see whether a company filing
            shares its name.
          </State>
        )}
        <div className="example-further">
          <div className="example-further-head">
            <p className="label">Take this example further</p>
            <p className="prose">
              Two questions usually come next: is this tract unusual, and does this name
              turn up anywhere else? Both answers are below. The chapters that follow ask
              the same questions for every tract and every name.
            </p>
          </div>
          <div className="example-further-grid">
            <TractAmong ex={ex} />
            <NameAcross ex={ex} />
          </div>
          <CarryOn ex={ex} />
        </div>
      </Section>

      <Section
        id="housing-accounting"
        part="Step"
        kicker="The definition behind the counts"
        title="What counts as housing in these records"
        intro={
          <p>
            Every parcel count on this page depends on which property types we treat as
            housing. The state gives each parcel a use code. We count six of them. The
            drawings show why a parcel count and a home count can be so different: one
            apartment complex is a single parcel, while every condo is its own. These
            counts are for all of {cap(tract.county)} County.
          </p>
        }
      >
        <HousingDefinitions
          county={ex.example.county}
          housing={ex.eg.housing}
          onChange={(housing) => ex.update({ housing })}
        />
      </Section>
    </Chapter>
  );
}
