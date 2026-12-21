export type OutsideLink = { label: string; url: string; what?: string };

const NOTES: Record<string, string> = {
  "Tax Roll Data Files":
    "The state's download folder: a ZIP file of each county's roll for each year.",
  "2026 file layout guide (PDF)":
    "The state's guide to these files. It says what each column holds.",
  "Data Portal": "The front page for all of the Department of Revenue's property data.",
  "Duval data offerings": "The Duval County appraiser's list of files anyone can download.",
  "Leon downloads": "The Leon County appraiser's download page for its roll and sales files.",
  "Tallahassee-Leon GIS open data":
    "The city and county's shared site for map data, such as parcel outlines.",
  "Data downloads": "The company registry's page about its bulk files and how to get them.",
  "Quarterly data": "The page for the full company file, which is replaced every three months.",
  "Field definitions":
    "The registry's own list of the fields in a company record and where each one sits.",
  "ACS Summary File":
    "The Census Bureau's folder of survey tables for this five-year period, one file per table.",
  "Margin-of-error (replicate) tables":
    "The Census page for the extra tables used to work out a margin of error.",
  "Florida tract file": "The file itself: the outline of every Census tract in Florida.",
};

export function siteOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\d?\./, "");
  } catch {
    return "";
  }
}

export function kindOf(url: string): string {
  const path = url.split(/[?#]/)[0].toLowerCase();
  if (path.endsWith(".pdf")) return "PDF";
  if (path.endsWith(".zip")) return "ZIP file, downloads";
  if (/\.(xlsx?|csv)$/.test(path) || /\/api\/excel\//.test(path)) return "Spreadsheet, downloads";
  return "Web page";
}

export function describeLink(link: OutsideLink): { what: string | null; kind: string; site: string } {
  return {
    what: link.what ?? NOTES[link.label] ?? null,
    kind: kindOf(link.url),
    site: siteOf(link.url),
  };
}
