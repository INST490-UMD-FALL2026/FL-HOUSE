import { ProgressRail } from "./ProgressRail";
import { useJumps } from "./useJumps";
import { useDisclosures } from "./useDisclosures";
import { useStepScroll } from "./stepScroll";
import { Opening } from "../chapters/opening/Opening";
import { SourcesChapter } from "../chapters/sources/SourcesChapter";
import { PlaceChapter } from "../chapters/place/PlaceChapter";
import { CompareChapter } from "../chapters/compare/CompareChapter";
import { RecordsChapter } from "../chapters/records/RecordsChapter";
import { DownloadsChapter } from "../chapters/downloads/DownloadsChapter";
import { Guard } from "../ui/Guard";
import { LinkNotice } from "../ui/LinkNotice";
import "./App.css";

export default function App() {
  useJumps();
  useDisclosures();
  useStepScroll();
  return (
    <div className="page">
      <a className="skip" href="#main">
        Skip to the page
      </a>
      <ProgressRail />
      <main id="main" tabIndex={-1}>
        <LinkNotice />
        <Guard what="The opening">
          <Opening />
        </Guard>
        <SourcesChapter />
        <PlaceChapter />
        <CompareChapter />
        <RecordsChapter />
        <DownloadsChapter />
      </main>
    </div>
  );
}
