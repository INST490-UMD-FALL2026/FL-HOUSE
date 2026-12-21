export type Step = { id: string; label: string };
export type Chapter = {
  id: string;

  label: string;
  steps: Step[];
};

export const CHAPTERS: Chapter[] = [
  { id: "top", label: "Start", steps: [] },
  {
    id: "sources",
    label: "Where this data comes from",
    steps: [
      { id: "source-explorer", label: "The five sources" },
      { id: "one-record", label: "Follow one record" },
      { id: "handed", label: "What we're giving SPLC" },
      { id: "also-checked", label: "Other data we checked" },
    ],
  },
  {
    id: "understand",
    label: "Read one place",

    steps: [
      { id: "rent-estimate", label: "The place" },
      { id: "rent-share", label: "The estimate" },
      { id: "what-is-counted", label: "Two thresholds" },
      { id: "rent-range", label: "The range" },
      { id: "neighborhood-records", label: "Property records" },
      { id: "follow-records", label: "Name and company filing" },
      { id: "housing-accounting", label: "What counts as housing" },
    ],
  },
  {
    id: "compare-places",
    label: "Compare places",
    steps: [
      { id: "county-atlas", label: "County map" },
      { id: "ranking-sensitivity", label: "How rankings change" },
      { id: "data-space", label: "Three measures at once" },
    ],
  },
  {
    id: "search-records",
    label: "Follow the records",
    steps: [
      { id: "public-name-register", label: "Organization names" },
      { id: "parcel-records", label: "Parcels" },
      { id: "name-population", label: "All recorded names" },
      { id: "filing-paths", label: "Company filings" },
      { id: "transfer-records", label: "Transfers" },
    ],
  },
  {
    id: "downloads",
    label: "Downloads",
    steps: [],
  },
];

export const CHAPTER_IDS = CHAPTERS.map((c) => c.id);

export type Stop = { id: string; label: string; chapter: number; step: boolean };

export const stops = (chapters: Chapter[]): Stop[] =>
  chapters.flatMap((c, i) => [
    { id: c.id, label: c.label, chapter: i, step: false },
    ...c.steps.map((s) => ({ id: s.id, label: s.label, chapter: i, step: true })),
  ]);

export function nextStop(chapters: Chapter[], chapter: number, step: string | null): Stop | null {
  const all = stops(chapters);
  const here = all.findIndex((s) => s.id === (step ?? chapters[chapter]?.id));
  return here < 0 ? null : (all[here + 1] ?? null);
}

export function partOf(chapters: Chapter[], id: string): { index: number; count: number } | null {
  for (const chapter of chapters) {
    const at = chapter.steps.findIndex((s) => s.id === id);
    if (at >= 0) return { index: at + 1, count: chapter.steps.length };
  }
  return null;
}

export function whereIs(chapters: Chapter[], id: string): { n: number; chapter: string; step: string | null } | null {
  const stop = stops(chapters).find((s) => s.id === id);
  if (!stop) return null;
  return { n: stop.chapter + 1, chapter: chapters[stop.chapter].label, step: stop.step ? stop.label : null };
}

export type Reading = {

  chapter: number;

  step: string | null;

  read: number;

  rail: number;
};

export const chapterRailPosition = (chapters: Chapter[], index: number) =>
  index / chapters.length;

export function stepRailPosition(
  chapters: Chapter[],
  chapterIndex: number,
  stepIndex: number,
) {
  const count = chapters[chapterIndex].steps.length;
  return (chapterIndex + (stepIndex + 1) / (count + 1)) / chapters.length;
}

export function readingPosition(
  chapters: Chapter[],
  tops: Record<string, number | null | undefined>,
  end: number,
  line: number,
  read: number,
  viewport = line,
): Reading {
  const anchors: Array<{ top: number; pos: number }> = [];
  let chapter = 0;
  let step: string | null = null;
  chapters.forEach((c, i) => {
    const top = tops[c.id];
    if (top == null) return;
    anchors.push({ top, pos: chapterRailPosition(chapters, i) });
    if (top <= line) {
      chapter = i;
      step = null;
    }
    c.steps.forEach((s, j) => {
      const stepTop = tops[s.id];
      if (stepTop == null) return;
      anchors.push({ top: stepTop, pos: stepRailPosition(chapters, i, j) });
      if (stepTop <= line && chapter === i) step = s.id;
    });
  });

  anchors.push({ top: end - Math.max(0, viewport - line), pos: 1 });

  if (anchors.length > 1)
    anchors[0].top = Math.min(anchors[0].top + line, Math.max(anchors[0].top, anchors[1].top));

  for (let i = 1; i < anchors.length; i++)
    if (anchors[i].top < anchors[i - 1].top) anchors[i].top = anchors[i - 1].top;
  let rail = 0;
  for (let i = 0; i < anchors.length - 1; i++) {
    const a = anchors[i];
    const b = anchors[i + 1];
    if (line < a.top) break;
    const t = b.top > a.top ? Math.min(1, (line - a.top) / (b.top - a.top)) : 1;
    rail = a.pos + (b.pos - a.pos) * t;
  }
  const clampedRead = Math.min(1, Math.max(0, read));
  if (clampedRead >= 0.999) {
    rail = 1;

    for (let i = chapters.length - 1; i >= 0; i--)
      if (tops[chapters[i].id] != null) {
        if (chapter !== i) step = null;
        chapter = i;
        break;
      }
  }
  return { chapter, step, read: clampedRead, rail: Math.min(1, Math.max(0, rail)) };
}
