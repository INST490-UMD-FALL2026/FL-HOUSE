export type SourceId = "state-roll" | "county" | "sunbiz" | "acs" | "tiger";
export type HandedId = "downloads" | "database" | "api" | "site" | "code";
export type Link = { label: string; url: string };
export type Catch = { fact: string; cite: string };
export type SourceFile = {
  file: string;
  url: string;
  bytes: number;
  published: string;
  downloaded: string;

  sha256?: string;
  receipt?: string;
  rows?: number;
};
export type Pulled = { what: string; detail: string; cite: string };
export type Refresh = {
  cadence: string;
  checkUrl: string;
  status: string;

  command?: string;
  what?: string;
};
export type RawColumn = {
  column: string;
  value: string;
  meaning?: string;
  hidden?: boolean;
};
export type DelimitedRecord = {
  columnCount: number;
  columns: RawColumn[];
  line: string;
  file?: string;
  downloaded?: string;
};
export type FixedField = {
  name: string;
  start: number;
  end: number;
  value: string;
  meaning: string;
};
export type FixedRecord = {
  file: string;
  recordNumber: number;
  recordLength: number;
  shown: string;
  hiddenCharacters: number;
  fields: FixedField[];
  hiddenNote: string;
};
export type SurveyRecord = {
  table: string;
  tableName: string;
  header: string;
  row: string;
  math: {
    renterHouseholds: number;
    notComputable: number;
    computable: number;
    burdenedParts: Record<string, number>;
    burdened30plus: number;
    share30plus: number;
    severe50plus: number;
    share50plus: number;
  };
  columnKey: Record<string, string>;
};
export type MapRecord = {
  floridaTracts: number;
  record: Record<string, string>;
};
export type Source = {
  id: SourceId;
  name: string;
  custodian: string;
  whatItIs: string;
  links: Link[];
  method: string;
  columns?: number;
  became: string;
  catches: Catch[];
  refresh: Refresh;
  onSite: string;
  handed: Record<HandedId, string>;
  files?: SourceFile[];
  pulled?: Pulled[];
  sha256?: string;
  rawRecord: DelimitedRecord | FixedRecord | SurveyRecord | MapRecord;
};
export type Connection = {
  from: SourceId;
  to: SourceId;
  id: string;
  example: string;
  explain: string;
};
export type HandedStep = {
  id: HandedId;
  title: string;
  short: string;
  plain: string;
  example?: string;
  links?: Link[];
};
export type AlsoChecked = {
  id: string;
  name: string;
  custodian: string;
  status: string;
  links: Link[];
  whatItIs: string;
  catches: Catch[];
};
export type SourcesContent = {
  about: string;
  workedExample: {
    county: string;
    tract: string;
    tractId: string;
    parcelId: string;
    recordedName: string;
    companyNumber: string;
    companyName: string;
  };
  totals: {
    publicOffices: number;
    coreSources: number;
    alsoChecked: number;
    feesPaid: number;
    tracts: number;
  };
  privacy: string;
  sources: Source[];
  connections: Connection[];
  handedSteps: HandedStep[];

  apiExample?: { request: string; excerpt: unknown; note: string };
  rebuild: { command?: string; what: string };
  alsoChecked: AlsoChecked[];
};

export const SOURCE_ORDER: SourceId[] = [
  "sunbiz",
  "state-roll",
  "county",
  "acs",
  "tiger",
];

export const SOURCE_COLOR: Record<SourceId, string> = {
  "state-roll": "var(--c-roll)",
  county: "var(--c-county)",
  sunbiz: "var(--c-sunbiz)",
  acs: "var(--c-acs)",
  tiger: "var(--c-tiger)",
};

export const isDelimited = (r: Source["rawRecord"]): r is DelimitedRecord =>
  "columns" in r && "line" in r;
export const isFixed = (r: Source["rawRecord"]): r is FixedRecord =>
  "fields" in r && "shown" in r;
export const isSurvey = (r: Source["rawRecord"]): r is SurveyRecord =>
  "math" in r && "row" in r;
export const isMapRecord = (r: Source["rawRecord"]): r is MapRecord =>
  "record" in r && "floridaTracts" in r;

export function sourceById(content: SourcesContent, id: SourceId) {
  const found = content.sources.find((s) => s.id === id);
  if (!found) throw new Error("Unknown source: " + id);
  return found;
}

export function fileSize(bytes: number) {
  if (!Number.isFinite(bytes) || bytes < 0) return "size unknown";
  const units = ["bytes", "KB", "MB", "GB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1000 && unit < units.length - 1) {
    value /= 1000;
    unit++;
  }
  return unit === 0
    ? value.toLocaleString("en-US") + " bytes"
    : value.toFixed(value >= 100 ? 0 : 1) + " " + units[unit];
}

const MONTHS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];

export function plainDate(value: string | undefined | null) {
  if (!value) return "date unknown";
  const iso = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
  if (iso) return MONTHS[+iso[2] - 1] + " " + +iso[3] + ", " + iso[1];
  const http = /^[A-Za-z]{3}, (\d{1,2}) ([A-Za-z]{3}) (\d{4})/.exec(value);
  if (http) {
    const month = MONTHS.find((m) => m.startsWith(http[2]));
    if (month) return month + " " + +http[1] + ", " + http[3];
  }
  return value;
}

export function leadingNumber(text: string): number | null {
  const match = /^\s*([\d,]+)/.exec(text);
  if (!match) return null;
  const value = Number(match[1].replace(/,/g, ""));
  return Number.isFinite(value) ? value : null;
}

const WORDS = [
  "zero",
  "one",
  "two",
  "three",
  "four",
  "five",
  "six",
  "seven",
  "eight",
  "nine",
  "ten",
];

export const countWord = (n: number) =>
  Number.isInteger(n) && n >= 0 && n < WORDS.length ? WORDS[n] : n.toLocaleString("en-US");

const LOCATING = /(ADDR|ADDRESS|STREET|HOUSENBR|^ZIP|ZIPCD|LOCATION|^S_LEGAL$|OWN_CITY|OWN_STATE$)/i;
const BLANK = /^█*$/;

export function redactionProblems(content: SourcesContent): string[] {
  const problems: string[] = [];
  for (const source of content.sources) {
    const raw = source.rawRecord;
    if (isDelimited(raw)) {
      for (const c of raw.columns) {
        if (c.hidden && !BLANK.test(c.value))
          problems.push(source.id + "." + c.column + " is marked hidden but has a value");
        if (LOCATING.test(c.column) && c.value !== "" && !BLANK.test(c.value))
          problems.push(source.id + "." + c.column + " looks like an address and is not blanked");
      }
      const hidden = raw.columns.filter((c) => c.hidden).length;
      const blanks = raw.line.split(",").filter((part) => /^█+$/.test(part)).length;
      if (hidden !== blanks)
        problems.push(source.id + " raw line has " + blanks + " blanked fields, expected " + hidden);
    }
    if (isFixed(raw)) {
      const last = Math.max(...raw.fields.map((f) => f.end));
      if (raw.shown.length > last)
        problems.push(source.id + " shows characters past its last public field");
      if (raw.shown.length + raw.hiddenCharacters !== raw.recordLength)
        problems.push(source.id + " shown and hidden characters do not add up to the record length");
    }
  }
  return problems;
}

const DESCRIBES_PLACE = /^(S_LEGAL|LEGAL\d*|SUBDIVISION_NAME)$/i;
const MASK = "████████";

export function placeDescriptions(content: SourcesContent): string[] {
  const found: string[] = [];
  for (const source of content.sources) {
    const raw = source.rawRecord;
    if (!isDelimited(raw)) continue;
    for (const c of raw.columns)
      if (DESCRIBES_PLACE.test(c.column) && !BLANK.test(c.value)) found.push(source.id + "." + c.column);
  }
  return found;
}

export function guardContent(content: SourcesContent): SourcesContent {
  return {
    ...content,
    sources: content.sources.map((source) => {
      const raw = source.rawRecord;
      if (!isDelimited(raw)) return source;
      const mask = raw.columns.map((c) => DESCRIBES_PLACE.test(c.column) && !BLANK.test(c.value));
      if (!mask.some(Boolean)) return source;
      const parts = raw.line.split(",");

      const aligned = parts.length === raw.columns.length;
      return {
        ...source,
        rawRecord: {
          ...raw,
          columns: raw.columns.map((c, i) => (mask[i] ? { ...c, value: MASK, hidden: true } : c)),
          line: aligned ? parts.map((text, i) => (mask[i] ? MASK : text)).join(",") : MASK,
        },
      };
    }),
  };
}

export function splitRawLine(record: DelimitedRecord) {
  const parts = record.line.split(",");
  return parts.map((text, index) => ({
    index,
    text,
    column: record.columns[index]?.column ?? null,
    meaning: record.columns[index]?.meaning ?? null,
    hidden: !!record.columns[index]?.hidden,
  }));
}

export function blockToTract(block: string) {
  return block.slice(0, 11);
}

export function refreshStatus(status: string) {
  if (status === "automatic")
    return {
      tone: "good",
      label: "Automatic",
      text: "We can fetch the newest file in one step. It is saved next to the old copies, and nothing is overwritten.",
    };
  if (status === "manual")
    return {
      tone: "warn",
      label: "Own download script",
      text: "A separate download script fetches the newest file. It is saved next to the old copies, and nothing is overwritten.",
    };
  return { tone: "warn", label: status, text: "" };
}

export type RowSegment =
  | { kind: "kept"; column: RawColumn; n: number }
  | { kind: "sample"; column: RawColumn }
  | { kind: "gap"; count: number; names: string }
  | { kind: "hidden"; count: number };

export function rowSegments(record: DelimitedRecord): RowSegment[] {
  const out: RowSegment[] = [];
  let run: RawColumn[] = [];
  let kept = 0;
  const flush = () => {
    if (!run.length) return;
    const hidden = run.filter((c) => c.hidden || /^█+$/.test(c.value));
    const open = run.filter((c) => !hidden.includes(c));
    const sample = open.find((c) => c.value.trim() !== "");
    if (sample) out.push({ kind: "sample", column: sample });
    const rest = open.filter((c) => c !== sample);
    if (rest.length)
      out.push({ kind: "gap", count: rest.length, names: rest.map((c) => c.column).join(", ") });
    if (hidden.length) out.push({ kind: "hidden", count: hidden.length });
    run = [];
  };
  for (const column of record.columns) {
    if (column.meaning) {
      flush();
      out.push({ kind: "kept", column, n: ++kept });
    } else run.push(column);
  }
  flush();
  return out;
}
