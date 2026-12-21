import { useRef, type ReactNode } from "react";
import { useActiveIndex, useMedia, useReducedMotion } from "../hooks";
import { stopOf, useStepTrack } from "../app/stepScroll";
import "./Scrolly.css";

export type ScrollyBeat = {

  id?: string;
  kicker?: string;
  title: ReactNode;
  body: ReactNode;
};

export function Scrolly({
  beats,
  figure,
  label,
  side = "right",
}: {
  beats: ScrollyBeat[];

  figure: (active: number) => ReactNode;
  label: string;
  side?: "left" | "right";
}) {
  const reduced = useReducedMotion();

  const roomy = useMedia("(min-width: 1000px) and (min-height: 720px)");
  const pinned = roomy && !reduced;
  const [register, active] = useActiveIndex(beats.length, 0.62);

  const list = useRef<HTMLOListElement>(null);
  useStepTrack(
    () => [...(list.current?.querySelectorAll(":scope > .scrolly-beat") ?? [])].map(stopOf),
    pinned,
  );
  return (
    <div className={"scrolly" + (pinned ? " is-pinned" : " is-inline") + " is-" + side}>
      <ol className="scrolly-beats" ref={list}>
        {beats.map((beat, i) => (
          <li
            key={i}
            id={beat.id}
            tabIndex={beat.id ? -1 : undefined}
            ref={register(i)}
            className={"scrolly-beat" + (pinned && i === active ? " is-on" : "")}
          >
            {beat.kicker && <p className="label scrolly-kicker">{beat.kicker}</p>}
            <h4 className="display h-step">{beat.title}</h4>
            <div className="prose">{beat.body}</div>
            {!pinned && i === 0 && (
              <div className="scrolly-inline-figure">
                {figure(beats.length - 1)}
                {beats.length > 1 && (
                  <p className="note scrolly-inline-note">
                    The next {beats.length - 1 === 1 ? "step explains" : beats.length - 1 + " steps explain"}{" "}
                    this drawing.
                  </p>
                )}
              </div>
            )}
          </li>
        ))}
      </ol>
      {pinned && (
        <div className="scrolly-stage" role="region" aria-label={label}>
          {figure(active)}
        </div>
      )}
    </div>
  );
}
