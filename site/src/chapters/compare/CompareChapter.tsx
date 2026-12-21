import { useWorkspace } from "../../workspace";
import { Chapter, Deferred, Section } from "../../ui/Chapter";
import { cap, fmt } from "../../lib/analysis";
import { Atlas } from "./Atlas";
import { Pinned } from "./Pinned";
import { IndexScatter } from "./IndexScatter";
import { TractTable } from "./TractTable";
import { Ranking } from "./Ranking";
import { MeasureSpace } from "./MeasureSpace";
import "./compare.css";

export function CompareChapter() {
  const { rows, state } = useWorkspace();
  const tracts = rows.filter((r) => r.county === state.county).length;
  return (
    <Chapter
      id="compare-places"
      n={4}
      title="Compare places"
      lede={
        <p>
          The last chapter read one tract. This one puts every tract in a county on the
          same map: {fmt(tracts)} tracts in {cap(state.county)} County, or switch to the
          other county. Pick a tract to see its number, what the number is out of and how
          sure the survey is.
        </p>
      }
    >
      <Section
        id="county-atlas"
        kicker="The county map"
        title="One measure for every tract"
        intro={
          <p>
            Choose what the map shows. Two layers are survey estimates of rent burden,
            one counts parcels recorded to a business, one is an index our team proposed
            and one shows how concentrated the organization names are. They come from
            different sources and count different things, so compare tracts within a
            layer and not one layer's numbers against another's.
          </p>
        }
      >
        <div className="stack" style={{ ["--gap" as string]: "1.75rem" }}>
          <ol className="howto" aria-label="How to read the map">
            <li>
              <b>Darker means more.</b> On the rent-burden layers, a darker tract has a
              larger share of renter households paying that much of their income in rent.
            </li>
            <li>
              <b>Choose a tract for its number.</b> You get the number as a plain sentence,
              the count behind it and its likely range, because a survey of some
              households can't be exact.
            </li>
            <li>
              <b>Compare within one layer.</b> Two tracts whose ranges overlap may not
              really differ, and one layer's numbers don't measure the same thing as
              another's.
            </li>
          </ol>
          <Atlas />
          <Pinned />
          <TractTable />
          <Deferred minHeight={420}>
            <IndexScatter />
          </Deferred>
        </div>
      </Section>

      <Section
        id="ranking-sensitivity"
        kicker="A check on the index"
        title="How much does a ranking depend on its formula?"
        intro={
          <>
            <p>
              An index is one score made from more than one measure, so that places can
              be put in order. Ours uses two rent-burden measures from the survey: the
              typical renter's rent as a share of income (the median: half pay more,
              half pay less), and the share of renters paying 30% or more. On each
              measure a tract gets a score from 0 to 100 for where it stands among the
              tracts of both counties: near 100 is among the highest, near 0 among the
              lowest, 50 is the middle. The index is the average of its two scores.
            </p>
            <p>
              Counting the two equally was our choice, and a different choice gives a
              different order. So we made the list five ways, from counting only the
              first measure to counting only the second. A tract that stays near the top
              all five ways is high however you weigh it. A tract that moves a lot is
              only high under some formulas.
            </p>
          </>
        }
      >
        <Deferred id="ranking-sensitivity" minHeight={520}>
          <Ranking />
        </Deferred>
      </Section>

      <Section
        id="data-space"
        kicker="Another way to look"
        title="Three measures at once"
        intro={
          <p>
            The map shows one measure at a time. This view places each tract by three:
            its rent burden, its share of housing parcels recorded to a business and how
            many renter households the estimate is based on. A tract far to the right
            and high up, with few households behind it, deserves a second look before
            anyone cites it.
          </p>
        }
      >
        <Deferred id="data-space" minHeight={460}>
          <MeasureSpace />
        </Deferred>
      </Section>
    </Chapter>
  );
}
