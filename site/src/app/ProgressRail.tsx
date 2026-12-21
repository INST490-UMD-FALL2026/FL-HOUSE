import { useEffect, useRef, useState, type MouseEvent } from "react";
import {
  CHAPTERS,
  chapterRailPosition,
  nextStop,
  readingPosition,
  stepRailPosition,
} from "./chapters";
import { useMedia } from "../hooks";
import "./ProgressRail.css";
import { rememberPlace } from "./useJumps";

type State = { chapter: number; step: string | null; pct: number };

const lineFor = (height: number) => Math.min(220, height * 0.3);

function stepStatus(state: State, chapter: number, step: number): "done" | "now" | "ahead" {
  if (chapter < state.chapter) return "done";
  if (chapter > state.chapter || state.step == null) return "ahead";
  const at = CHAPTERS[chapter].steps.findIndex((s) => s.id === state.step);
  return at === step ? "now" : at > step ? "done" : "ahead";
}

function Outline({ state, onPick }: { state: State; onPick?: () => void }) {
  return (
    <ol className="rail-list">
      {CHAPTERS.map((chapter, i) => {
        const status = i === state.chapter ? "now" : i < state.chapter ? "done" : "ahead";
        return (
          <li key={chapter.id} className={"rail-ch is-" + status}>
            <a
              href={"#" + chapter.id}
              onClick={onPick}
              aria-current={status === "now" && state.step == null ? "location" : undefined}
            >
              <span className="rail-num" aria-hidden="true">
                {i + 1}
              </span>
              <span className="rail-ch-name">
                <span className="sr-only">Chapter {i + 1}: </span>
                {chapter.label}
                {status === "done" && <span className="sr-only"> (read)</span>}
              </span>
            </a>
            {chapter.steps.length > 0 && (
              <ol className="rail-steps">
                {chapter.steps.map((step, j) => {
                  const at = stepStatus(state, i, j);
                  return (
                    <li key={step.id} className={"rail-st is-" + at}>
                      <a
                        href={"#" + step.id}
                        onClick={onPick}
                        aria-current={at === "now" ? "location" : undefined}
                      >
                        {step.label}
                      </a>
                    </li>
                  );
                })}
              </ol>
            )}
          </li>
        );
      })}
    </ol>
  );
}

export function ProgressRail() {
  const roomy = useMedia("(min-width: 1360px) and (min-height: 640px)");
  const side = useMedia("(min-width: 1100px)");
  const mode = roomy ? "outline" : side ? "slim" : "top";
  const nav = useRef<HTMLElement>(null);
  const [state, setState] = useState<State>({ chapter: 0, step: null, pct: 0 });
  const [open, setOpen] = useState(false);

  const [back, setBack] = useState<{ y: number; label: string } | null>(null);
  const backRef = useRef<{ y: number; left: boolean } | null>(null);

  useEffect(() => {
    let frame = 0;
    const measure = () => {
      frame = 0;
      const tops: Record<string, number | null> = {};
      for (const chapter of CHAPTERS) {
        tops[chapter.id] =
          document.getElementById(chapter.id)?.getBoundingClientRect().top ?? null;
        for (const step of chapter.steps)
          tops[step.id] =
            document.getElementById(step.id)?.getBoundingClientRect().top ?? null;
      }
      const root = document.documentElement;
      const scrollable = root.scrollHeight - window.innerHeight;
      const reading = readingPosition(
        CHAPTERS,
        tops,
        root.scrollHeight - window.scrollY,
        lineFor(window.innerHeight),
        scrollable > 0 ? window.scrollY / scrollable : 0,
        window.innerHeight,
      );
      const from = backRef.current;
      if (from) {
        const away = Math.abs(window.scrollY - from.y);
        if (away > window.innerHeight * 0.75) from.left = true;
        else if (from.left && away < 160) {
          backRef.current = null;
          setBack(null);
        }
      }
      nav.current?.style.setProperty("--fill", String(reading.rail));
      nav.current?.style.setProperty("--read", String(reading.read));
      const pct = Math.round(reading.read * 100);
      setState((old) =>
        old.chapter === reading.chapter && old.step === reading.step && old.pct === pct
          ? old
          : { chapter: reading.chapter, step: reading.step, pct },
      );
    };
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(measure);
    };
    measure();
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);

    const growth = new ResizeObserver(schedule);
    growth.observe(document.body);
    return () => {
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
      growth.disconnect();
      if (frame) cancelAnimationFrame(frame);
    };
  }, []);

  useEffect(() => {
    if (mode !== "top") setOpen(false);
  }, [mode]);
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setOpen(false);
      nav.current?.querySelector<HTMLElement>(".rail-menu")?.focus();
    };
    const onDown = (event: PointerEvent) => {
      if (!nav.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onDown);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onDown);
    };
  }, [open]);

  const current = CHAPTERS[state.chapter];
  const currentStep = current.steps.find((s) => s.id === state.step);

  const place = currentStep?.id ?? current.id;
  useEffect(() => rememberPlace(place), [place]);
  const here = current.label + (currentStep ? " · " + currentStep.label : "");

  const remember = (event: MouseEvent<HTMLElement>) => {
    const link = (event.target as Element).closest?.("a[href^='#']");
    if (!link) return;
    backRef.current = { y: window.scrollY, left: false };
    setBack({ y: window.scrollY, label: here });
  };
  const goBack = () => {
    if (!back) return;
    window.scrollTo({ top: back.y });
    backRef.current = null;
    setBack(null);
  };
  const backButton = back && (
    <button type="button" className="rail-back" onClick={goBack}>
      <span className="label">Go back to where you were</span>
      <b>{back.label}</b>
      <span className="rail-back-go" aria-hidden="true">
        ↩
      </span>
    </button>
  );
  const next = nextStop(CHAPTERS, state.chapter, state.step);
  const nextLabel = next
    ? next.step
      ? next.label
      : `Chapter ${next.chapter + 1} · ${next.label}`
    : null;

  if (mode === "outline")
    return (
      <nav
        ref={nav}
        className="rail rail-outline"
        aria-label="Page progress and contents"
        onClickCapture={remember}
      >
        <div className="rail-headline">
          <a className="rail-mark" href="#top" aria-label="FL-HOUSE, back to the start">
            FL-HOUSE
          </a>
          <p className="rail-read" aria-hidden="true">
            <b>{state.pct}%</b> read
          </p>
        </div>
        <span className="rail-bar" aria-hidden="true">
          <span className="rail-fill" />
        </span>
        <p className="label rail-title">On this page · choose a part to go to it</p>
        <Outline state={state} />
        {backButton}
        {next ? (
          <a className="rail-next" href={"#" + next.id}>
            <span className="label">Next</span>
            <b>{nextLabel}</b>
            <span className="rail-next-go" aria-hidden="true">
              ↓
            </span>
          </a>
        ) : (
          <a className="rail-next" href="#top">
            <span className="label">End of the page</span>
            <b>Back to the start</b>
            <span className="rail-next-go" aria-hidden="true">
              ↑
            </span>
          </a>
        )}
      </nav>
    );

  const wide = mode === "slim";
  const axis = wide ? "top" : "left";
  return (
    <nav
      ref={nav}
      className={"rail " + (wide ? "rail-side" : "rail-top") + (back ? " has-back" : "")}
      aria-label="Page progress and chapters"
      onClickCapture={remember}
    >
      <a className="rail-mark" href="#top" aria-label="FL-HOUSE, back to the start">
        FL-HOUSE
      </a>
      <div className="rail-track">
        <span className="rail-line" aria-hidden="true">
          <span className="rail-fill" />
        </span>
        <ol className="rail-dots">
          {CHAPTERS.map((chapter, i) => {
            const status =
              i === state.chapter ? "now" : i < state.chapter ? "done" : "ahead";
            return (
              <li
                key={chapter.id}
                className={"rail-chapter is-" + status}
                style={{ [axis]: chapterRailPosition(CHAPTERS, i) * 100 + "%" }}
              >
                <a

                  href={wide ? "#" + chapter.id : undefined}
                  aria-current={status === "now" ? "location" : undefined}
                >
                  <span className="rail-num" aria-hidden="true">
                    {i + 1}
                  </span>
                  <span className="rail-label">
                    <span className="sr-only">Chapter {i + 1}: </span>
                    {chapter.label}
                  </span>
                </a>
              </li>
            );
          })}
          {wide &&
            CHAPTERS.flatMap((chapter, i) =>
              chapter.steps.map((step, j) => {
                const at = stepStatus(state, i, j);
                return (
                  <li
                    key={step.id}
                    className={
                      "rail-step" + (at !== "ahead" ? " is-done" : "") + (at === "now" ? " is-now" : "")
                    }
                    style={{ top: stepRailPosition(CHAPTERS, i, j) * 100 + "%" }}
                  >
                    <a href={"#" + step.id}>
                      <span className="rail-pip" aria-hidden="true" />
                      <span className="rail-label">{step.label}</span>
                    </a>
                  </li>
                );
              }),
            )}
        </ol>
        {wide && (
          <p
            key={current.id + (state.step ?? "")}
            className={"rail-here" + (state.chapter >= CHAPTERS.length / 2 ? " is-up" : "")}
            style={{ top: chapterRailPosition(CHAPTERS, state.chapter) * 100 + "%" }}
            aria-hidden="true"
          >
            {current.label}
            {currentStep ? <span> · {currentStep.label}</span> : null}
          </p>
        )}
      </div>
      {wide && back && (
        <button
          type="button"
          className="rail-back is-small"
          onClick={goBack}
          aria-label={"Go back to where you were: " + back.label}
          title={"Go back to where you were: " + back.label}
        >
          ↩
        </button>
      )}
      <p className="rail-read" aria-hidden="true">
        <b>{state.pct}%</b>
        <span>read</span>
      </p>
      {!wide && (
        <>
          <button
            type="button"
            className="rail-menu"
            aria-expanded={open}
            aria-controls="rail-contents"
            onClick={() => setOpen(!open)}
          >
            Contents
            <span aria-hidden="true">{open ? " ✕" : " ▾"}</span>
          </button>
          <p className="rail-where" aria-hidden="true">
            <b>{state.chapter + 1}</b>
            {current.label}
            {currentStep ? <span> · {currentStep.label}</span> : null}
            {nextLabel && !back && <span className="rail-where-next">Next: {nextLabel}</span>}
          </p>
          {back && (
            <button type="button" className="rail-back is-bar" onClick={goBack}>
              ↩ Back to where you were
            </button>
          )}
          {open && (
            <div id="rail-contents" className="rail-sheet">
              <p className="label rail-title">On this page · {state.pct}% read</p>
              <Outline state={state} onPick={() => setOpen(false)} />
            </div>
          )}
        </>
      )}
    </nav>
  );
}
