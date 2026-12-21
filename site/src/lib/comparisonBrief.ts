import type { Selection } from "../types";
import type { ComparisonEntry } from "./compare";
import { cap, fmt, short, useCodes } from "./analysis";
import { selectionParams } from "./selection";
import styles from "./comparisonBrief.css?inline";
import { Told } from "./failure";

export type ComparisonBriefInput = {
  entries: readonly ComparisonEntry[];
  metric: Selection["metric"];
  measure: {
    title: string;
    description: string;
    population: string;
    source: string;
    survey: boolean;
  };
  selection: Selection;

  capturedAt?: string;
  origin: string;
};

const escapeHTML = (value: unknown) =>
  String(value).replace(
    /[&<>"']/g,
    (character) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        character
      ]!,
  );
const value = (number: number | null, suffix = "") =>
  number === null || !Number.isFinite(number)
    ? "Unavailable"
    : fmt(number, 2) + suffix;
const range = (minimum: string, maximum: string, fallback: string) =>
  minimum || maximum
    ? `${minimum || "No minimum"} to ${maximum || "no maximum"}`
    : fallback;

export function comparisonPermalink(input: ComparisonBriefInput) {
  const origin = new URL(input.origin);
  if (!["http:", "https:"].includes(origin.protocol))
    throw new Told("The link back to the site couldn't be made.");
  const prefix = window.location.pathname.includes("/workspace") ? window.location.pathname.slice(0, window.location.pathname.indexOf("/workspace")) : "";
  const url = new URL(prefix + "/workspace/places", origin.origin);
  url.search = selectionParams({
    ...input.selection,
    pins: input.entries.map((entry) => entry.id),
    metric: input.metric,
  }).toString();
  return url.href;
}

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

function updated(capturedAt?: string) {
  const day = /^(\d{4})-(\d{2})-(\d{2})/.exec(capturedAt ?? "");
  const month = day ? MONTHS[Number(day[2]) - 1] : undefined;
  return day && month
    ? `The site's data was last updated ${month} ${Number(day[3])}, ${day[1]}.`
    : "The date the site's data was last updated isn't available.";
}

export function comparisonBriefHTML(input: ComparisonBriefInput) {
  const { entries, measure, selection, capturedAt } = input;
  if (!entries.length)
    throw new Told("Add at least one tract to the comparison first.");
  if (entries.length > 3) throw new Told("A comparison holds up to three tracts.");
  const permalink = comparisonPermalink(input);
  const context = [
    [
      "County and tract",
      `${cap(selection.county)} County${selection.tract ? `, tract ${short(selection.tract)} selected (${selection.tract})` : ", no tract selected"}`,
    ],
    [
      "Parcel list",
      selection.local && selection.tract
        ? `Only tract ${short(selection.tract)}`
        : "Whole county; the selected tract is highlighted but isn't a filter",
    ],
    [
      "Kind of organization and property type",
      `${selection.category === "all" ? "All organizations" : selection.category.replaceAll("_", " ")}; ${selection.useCode ? `${useCodes[selection.useCode] ?? "Housing type"} (use code ${selection.useCode})` : "all housing types"}`,
    ],
    ["Name search", selection.q || "None"],
    [
      "Size filters",
      `Housing parcels: ${range(selection.minParcels, selection.maxParcels, "no size filter")}; recorded homes: ${range(selection.minUnits, selection.maxUnits, "no size filter")}`,
    ],
    [
      "Ranking",
      selection.excludeStudents
        ? "Tracts where a quarter or more of residents are students are left out of the ranking. The values on this page are unchanged."
        : "Student-heavy tracts are included in the ranking. Nothing is left out of this comparison.",
    ],
  ];
  const rows = entries
    .map(
      (entry, index) => `<tbody data-tract="${escapeHTML(entry.id)}"><tr>
    <th scope="row"><span class="brief-order">${index + 1}.</span> ${escapeHTML(entry.county)} County, tract ${escapeHTML(short(entry.id))}<small>${escapeHTML(entry.id)}</small></th>
    <td class="brief-number" data-label="${measure.survey ? "Estimate" : "Share"}">${escapeHTML(value(entry.estimate, "%"))}</td>
    ${measure.survey ? `<td data-label="90% margin of error (points)">${escapeHTML(entry.margin === null ? "Unavailable" : "±" + value(entry.margin))}</td><td data-label="90% interval (not trimmed)">${escapeHTML(entry.low === null || entry.high === null ? "Unavailable" : value(entry.low, "%") + " to " + value(entry.high, "%"))}</td>` : `<td colspan="2" data-label="Interval">None<br /><small>Counted from property records</small></td>`}
    <td class="brief-number" data-label="Out of">${escapeHTML(entry.denominator === null ? "Unavailable" : fmt(entry.denominator))}</td>
    </tr><tr class="brief-row-note"><td colspan="5">${escapeHTML(entry.reason)}${entry.clipped ? " This interval runs past the 0–100% scale. We show it as calculated." : ""}</td></tr></tbody>`,
    )
    .join("");
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"><title>FL-HOUSE tract comparison: ${escapeHTML(measure.title)}</title><style>${styles}</style></head><body>
    <div class="brief-tools" aria-label="What to do with this page"><p>This page was made on your computer. Print it, or choose “Save as PDF” in the print dialog.</p><button type="button" id="print-brief">Print or save as PDF</button></div>
    <main class="comparison-brief" aria-label="Tract comparison">
      <header><p class="brief-kicker">FL-HOUSE · TRACT COMPARISON · ${entries.length} ${entries.length === 1 ? "TRACT" : "TRACTS"}</p><h1>${escapeHTML(measure.title)}</h1><p>${escapeHTML(measure.description)}</p></header>
      <section class="brief-comparison" aria-label="Comparison values"><table><caption>In the order the tracts were added. Percentages are rounded to two decimals.</caption><thead><tr><th scope="col">Tract</th><th scope="col">${measure.survey ? "Estimate" : "Share"}</th><th scope="col">${measure.survey ? "90% margin of error (points)" : "Interval"}</th><th scope="col">${measure.survey ? "90% interval (not trimmed)" : ""}</th><th scope="col">Out of</th></tr></thead>${rows}</table>
      <p class="brief-population"><b>Out of:</b> ${measure.survey ? "the renter households the Census estimates could be compared with income. That is an estimate of households, not the number of households surveyed. The margin of error is in percentage points." : "housing parcels in each tract. These are parcels, not households, tenants or rental homes. Counts from property records have no survey margin of error."}</p></section>
      <section class="brief-context" aria-labelledby="brief-context-title"><h2 id="brief-context-title">Settings on the site when this page was made</h2><p><b>The records filters below don't change these tract values.</b> They are listed so the same view can be reopened. Tracts in a comparison can come from both counties.</p><dl>${context.map(([label, text]) => `<div><dt>${escapeHTML(label)}</dt><dd>${escapeHTML(text)}</dd></div>`).join("")}</dl></section>
      <section class="brief-limits" aria-labelledby="brief-limits-title"><h2 id="brief-limits-title">Sources and how to read this</h2><p><b>${escapeHTML(measure.source)}</b>. ${updated(capturedAt)}</p><p>${measure.survey ? "The interval shows sampling error only. When two intervals overlap, the survey can't tell those tracts apart, and the overlap alone isn't a test of whether they differ. A tract estimate isn't a fact about any one property." : "We classify owners from the recorded name alone. A business classification is a lead to check, not verified ownership and not proof a home is rented. Counts from property records have no survey interval."} These numbers describe places. They don't show what causes what. A missing estimate stays missing, and a recorded zero stays zero.</p></section>
      <footer><h2>Link back to the site</h2><p>It reopens the site with these settings. It shows whatever data the site has when you open it, so check the date above before reusing a number.</p><a class="brief-permalink" href="${escapeHTML(permalink)}">${escapeHTML(permalink)}</a></footer>
    </main></body></html>`;
}

export function openComparisonBrief(html: string) {
  const popup = window.open("", "_blank");
  if (!popup) return false;
  popup.opener = null;
  popup.document.open();
  popup.document.write(html);
  popup.document.close();
  popup.document
    .getElementById("print-brief")
    ?.addEventListener("click", () => popup.print());
  popup.focus();

  void popup.document.fonts.ready.then(() => {
    if (!popup.closed) popup.print();
  });
  return true;
}

export function saveComparisonBrief(html: string) {

  const document = html.replace(
    /<button type="button" id="print-brief">Print or save as PDF<\/button>/,
    "",
  );
  const url = URL.createObjectURL(
    new Blob([document], { type: "text/html;charset=utf-8" }),
  );
  const link = window.document.createElement("a");
  link.href = url;
  link.download = "flhouse-pinned-comparison.html";
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
