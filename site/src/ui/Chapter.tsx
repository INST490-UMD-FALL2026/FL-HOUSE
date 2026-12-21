import { Suspense, useEffect, useState, type ReactNode } from "react";
import { useNear } from "../hooks";
import { CHAPTERS, partOf } from "../app/chapters";
import "./Chapter.css";
import { Guard } from "./Guard";

export function Chapter({
  id,
  n,
  title,
  lede,
  children,
}: {
  id: string;
  n: number;
  title: string;
  lede?: ReactNode;
  children: ReactNode;
}) {
  const parts = CHAPTERS.find((c) => c.id === id)?.steps ?? [];
  return (
    <section
      id={id}
      className={"chapter" + (n % 2 ? " tone-band" : "")}
      aria-labelledby={id + "-title"}
      tabIndex={-1}
    >
      <div className="chapter-top plate">
        <header className="wrap chapter-head">
          <p className="chapter-n">
            <span className="label">
              Chapter {n} of {CHAPTERS.length}
            </span>
            <span className="chapter-ticks" aria-hidden="true">
              {CHAPTERS.map((c, i) => (
                <i key={c.id} className={i < n ? "is-on" : undefined} />
              ))}
            </span>
          </p>
          <h2 className="display h-chapter" id={id + "-title"}>
            {title}
          </h2>
          {lede && <div className="lede chapter-lede">{lede}</div>}
        </header>
        {parts.length > 0 && (
          <div className="chapter-parts">
            <div className="wrap">
            <p className="label" id={id + "-parts"}>
              In this chapter
            </p>
            <ol aria-labelledby={id + "-parts"}>
              {parts.map((part, i) => (
                <li key={part.id}>
                  <span className="chapter-part-n">{i + 1}</span>
                  {part.label}
                </li>
              ))}
            </ol>
            </div>
          </div>
        )}
      </div>
      <Guard what={title}>{children}</Guard>
    </section>
  );
}

export function Section({
  id,
  kicker,
  title,
  children,
  intro,
  wide = false,
  part = "Part",
}: {
  id: string;
  kicker?: string;
  title: string;
  intro?: ReactNode;
  children: ReactNode;
  wide?: boolean;

  part?: string;
}) {
  const at = partOf(CHAPTERS, id);
  return (
    <section
      id={id}
      className={"section" + (wide ? " section-wide" : "")}
      aria-labelledby={id + "-title"}
      tabIndex={-1}
    >
      <header className="wrap section-head">
        <div>
          {(kicker || at) && (
            <p className="label section-kicker">
              {at && (
                <span className="section-part">
                  {part} {at.index} of {at.count}
                </span>
              )}
              {kicker}
            </p>
          )}
          <h3 className="display h-section" id={id + "-title"}>
            {title}
          </h3>
        </div>
        {intro && <div className="prose section-intro">{intro}</div>}
      </header>
      <div className="wrap section-body">
        <Guard what={title}>{children}</Guard>
      </div>
    </section>
  );
}

export function Deferred({
  id,
  minHeight = 360,
  children,
  label = "Loading this part…",
}: {
  id?: string;
  minHeight?: number;
  children: ReactNode;
  label?: string;
}) {
  const [ref, near] = useNear<HTMLDivElement>("900px");
  const [forced, setForced] = useState(false);
  useEffect(() => {
    if (!id) return;
    const check = () => {
      if (window.location.hash === "#" + id) setForced(true);
    };
    check();
    window.addEventListener("hashchange", check);
    return () => window.removeEventListener("hashchange", check);
  }, [id]);
  const ready = near || forced;
  const waiting = (
    <p className="deferred-wait label" role="status" style={{ minHeight }}>
      {label}
    </p>
  );
  return (
    <div ref={ref} className="deferred">
      {ready ? <Suspense fallback={waiting}>{children}</Suspense> : waiting}
    </div>
  );
}
