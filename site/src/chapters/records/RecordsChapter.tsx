import { useWorkspace } from "../../workspace";
import { Chapter, Deferred, Section } from "../../ui/Chapter";
import { cap, fmt } from "../../lib/analysis";
import { ScopeBar } from "./ScopeBar";
import { NameRegister } from "./NameRegister";
import { Parcels } from "./Parcels";
import { ParcelLookup } from "./ParcelLookup";
import { AllNames } from "./AllNames";
import { Filings } from "./Filings";
import { Transfers } from "./Transfers";
import { DuvalBuyers } from "./DuvalBuyers";
import "./records.css";

export function RecordsChapter() {
  const { data, state } = useWorkspace();
  return (
    <Chapter
      id="search-records"
      n={5}
      title="Follow the records"
      lede={
        <p>
          This chapter lets you look through the records yourself. Search the{" "}
          {fmt(data.coverage.public_group_count)} organization names recorded as owners in the
          two counties, open
          the parcels behind a name, check a name against Florida's company registry (Sunbiz) and read
          the recorded transfers. Each tool says which records it covers and what it
          leaves out.
        </p>
      }
    >
      <div className="wrap">
        <ScopeBar />
      </div>

      <Section
        id="public-name-register"
        part="Tool"
        kicker="Names"
        title="Which organizations are on the records, and where"
        intro={
          <p>
            Start here. Search for an organization or sort by size, then choose a name
            to see its parcels by tract and whether a company filing shares the name.
            A tract picked on the map in the last chapter can narrow the list to that
            tract.
          </p>
        }
      >
        <Deferred id="public-name-register" minHeight={700}>
          <NameRegister />
        </Deferred>
      </Section>

      <Section
        id="parcel-records"
        part="Tool"
        kicker="Parcels"
        title="The parcels behind the names"
        intro={
          <p>
            A parcel is a piece of land with its own ID in county records. Look one up
            by its exact ID, or list every parcel under the name you selected. The whole
            matching list downloads as a spreadsheet.
          </p>
        }
      >
        <div className="stack" style={{ ["--gap" as string]: "1.75rem" }}>
          <Deferred id="parcel-records" minHeight={620}>
            <Parcels />
          </Deferred>
          <div id="broader-parcel-metadata" tabIndex={-1} className="anchor">
            <Deferred id="broader-parcel-metadata" minHeight={220}>
              <ParcelLookup />
            </Deferred>
          </div>
        </div>
      </Section>

      <Section
        id="name-population"
        part="Tool"
        kicker="The whole county"
        title="Organization names compared with every recorded name"
        intro={
          <p>
            The tools above only list organizations. That leaves out most owners, who
            are people. This tool counts every recorded name in{" "}
            {cap(state.county)} County, people included, without showing who they are, so
            you can see how big the organization-owned part really is.
          </p>
        }
      >
        <Deferred id="name-population" minHeight={640}>
          <AllNames />
        </Deferred>
      </Section>

      <Section
        id="filing-paths"
        part="Tool"
        kicker="Company filings"
        title="Check a name against the company registry"
        intro={
          <>
            <p>
              For the organization names with the most housing parcels in each county,
              we looked up the company filing with the same name and the filings
              connected to it by a shared officer name or address. A filing chain is a
              path from one filing to another through such a link, at most two steps
              long. A profile is everything we found this way for one name.
            </p>
            <p className="limit">
              <b>What this can't show.</b> True ownership of an LLC isn't public (see the
              dead end in chapter 2). A shared officer name or address is a reason to
              look closer. It doesn't establish that two companies have the same owner.
            </p>
          </>
        }
      >
        <Deferred id="filing-paths" minHeight={640}>
          <Filings />
        </Deferred>
      </Section>

      <Section
        id="transfer-records"
        part="Tool"
        kicker="Transfers"
        title="What the recorded transfers show"
        intro={
          <p>
            The county property appraisers publish each parcel's recorded transfers
            (deeds and similar documents). We counted them in three periods to see how
            the mix of names on them changed. The limits here are large, especially in
            Duval, so the tool states them before the numbers.
          </p>
        }
      >
        <div className="stack" style={{ ["--gap" as string]: "1.75rem" }}>
          <Deferred id="transfer-records" minHeight={560}>
            <Transfers />
          </Deferred>
          <div id="buyer-field-sensitivity" tabIndex={-1} className="anchor">
            <Deferred id="buyer-field-sensitivity" minHeight={360}>
              <DuvalBuyers />
            </Deferred>
          </div>
        </div>
      </Section>
    </Chapter>
  );
}
