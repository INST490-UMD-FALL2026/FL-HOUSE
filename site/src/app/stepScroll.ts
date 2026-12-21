import { useEffect, useRef } from "react";

type Track = () => number[];
const tracks = new Set<Track>();

export function nextStepAt(
  lists: number[][],
  y: number,
  dir: 1 | -1,
  viewport: number,
  slack = 4,
): { list: number; step: number } | null {
  for (let list = 0; list < lists.length; list++) {
    const stops = lists[list];
    if (stops.length < 2) continue;
    const first = stops[0];
    const last = stops[stops.length - 1];

    if (y < first - viewport * 0.6 || y > last + viewport * 0.6) continue;
    if (dir > 0) {
      const step = stops.findIndex((s) => s > y + slack);
      if (step >= 0) return { list, step };
    } else {
      for (let step = stops.length - 1; step >= 0; step--)
        if (stops[step] < y - slack) return { list, step };
    }

    return null;
  }
  return null;
}

export function nextStop(
  lists: number[][],
  y: number,
  dir: 1 | -1,
  viewport: number,
  slack = 4,
): number | null {
  const at = nextStepAt(lists, y, dir, viewport, slack);
  return at ? lists[at.list][at.step] : null;
}

export function isNewGesture(t: {
  now: number;
  lastWheelAt: number;
  endedAt: number;
  size: number;
  lastSize: number;
}): boolean {
  return t.now - t.lastWheelAt > 130 || (t.now - t.endedAt > 180 && t.size >= 40 && t.size > t.lastSize * 1.15);
}

function scrollsInside(target: EventTarget | null, dy: number): boolean {
  let node = target instanceof Element ? target : null;
  while (node && node !== document.body && node !== document.documentElement) {
    const style = getComputedStyle(node);
    if (/(auto|scroll)/.test(style.overflowY) && node.scrollHeight > node.clientHeight + 1) {
      if (dy > 0 && node.scrollTop + node.clientHeight < node.scrollHeight - 1) return true;
      if (dy < 0 && node.scrollTop > 0) return true;
    }
    node = node.parentElement;
  }
  return false;
}

export function stopOf(step: Element): number {
  const pad = parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0;
  const margin = parseFloat(getComputedStyle(step).scrollMarginTop) || 0;
  return Math.round(step.getBoundingClientRect().top + window.scrollY - margin - pad);
}

export function useStepTrack(stops: () => number[], on: boolean) {
  const latest = useRef(stops);
  latest.current = stops;
  useEffect(() => {
    if (!on) return;
    const track: Track = () => latest.current();
    tracks.add(track);
    return () => {
      tracks.delete(track);
    };
  }, [on]);
}

export function useStepScroll() {
  useEffect(() => {
    let frame = 0;
    let moving = false;
    let endedAt = 0;
    let lastWheelAt = 0;
    let lastSize = 0;

    const measure = () => [...tracks].map((t) => t()).filter((s) => s.length > 1);

    const target = (dir: 1 | -1): (() => number | null) | null => {
      const all = [...tracks];
      const at = nextStepAt(
        all.map((t) => t()),
        window.scrollY,
        dir,
        window.innerHeight,
      );
      if (!at) return null;
      const track = all[at.list];
      return () => (tracks.has(track) ? (track()[at.step] ?? null) : null);
    };
    const inStory = () => {
      const y = window.scrollY;
      return measure().some((s) => y >= s[0] - 4 && y <= s[s.length - 1] + 4);
    };

    const stop = () => {
      if (frame) cancelAnimationFrame(frame);
      frame = 0;
      if (moving) endedAt = performance.now();
      moving = false;
    };
    const go = (aim: () => number | null) => {
      const first = aim();
      if (first == null) return;
      let to: number = first;
      let from = window.scrollY;
      const distance = Math.abs(to - from);
      if (distance < 2 || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
        window.scrollTo(0, to);
        endedAt = performance.now();
        return;
      }
      const duration = Math.min(900, Math.max(480, distance * 0.55));
      const started = performance.now();
      moving = true;
      const tick = (now: number) => {
        const p = Math.min(1, (now - started) / duration);
        const eased = p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2;

        const now_ = aim();
        if (now_ != null && now_ !== to) {
          from += now_ - to;
          to = now_;
        }
        window.scrollTo(0, from + (to - from) * eased);
        if (p < 1) frame = requestAnimationFrame(tick);
        else stop();
      };
      frame = requestAnimationFrame(tick);
    };

    const onWheel = (event: WheelEvent) => {
      if (event.defaultPrevented || event.ctrlKey || event.metaKey) return;
      if (!event.deltaY || Math.abs(event.deltaX) > Math.abs(event.deltaY)) return;
      if (scrollsInside(event.target, event.deltaY)) return;
      const now = performance.now();
      const size = Math.abs(event.deltaY) * (event.deltaMode === 1 ? 16 : 1);

      const fresh = isNewGesture({ now, lastWheelAt, endedAt, size, lastSize });
      lastWheelAt = now;
      lastSize = size;
      if (moving) {
        event.preventDefault();
        return;
      }

      if (!fresh && now - endedAt < 900 && inStory()) {
        event.preventDefault();
        return;
      }
      const aim = target(event.deltaY > 0 ? 1 : -1);
      if (!aim) return;
      event.preventDefault();
      go(aim);
    };

    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return;
      const dir =
        event.key === "PageDown" || event.key === "ArrowDown" || (event.key === " " && !event.shiftKey)
          ? 1
          : event.key === "PageUp" || event.key === "ArrowUp" || (event.key === " " && event.shiftKey)
            ? -1
            : 0;
      if (!dir) {
        if (moving) stop();
        return;
      }
      const el = event.target instanceof HTMLElement ? event.target : null;

      if (
        el &&
        (el.isContentEditable ||
          /^(INPUT|TEXTAREA|SELECT|BUTTON|SUMMARY|A)$/.test(el.tagName) ||
          el.closest("[role='tablist'], .choro, .pmap, pre, .tbl-scroll"))
      )
        return;
      const aim = target(dir);
      if (!aim) return;
      event.preventDefault();
      if (!moving) go(aim);
    };

    const takeOver = () => stop();

    window.addEventListener("wheel", onWheel, { passive: false });
    window.addEventListener("keydown", onKey);
    window.addEventListener("pointerdown", takeOver, { passive: true });
    window.addEventListener("touchstart", takeOver, { passive: true });
    return () => {
      stop();
      window.removeEventListener("wheel", onWheel);
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("pointerdown", takeOver);
      window.removeEventListener("touchstart", takeOver);
    };
  }, []);
}
