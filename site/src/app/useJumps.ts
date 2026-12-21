import { useEffect, useRef } from "react";
import { useLocation } from "react-router-dom";

const TAKES_OVER = ["wheel", "touchstart", "keydown", "pointerdown"] as const;

export function holdOnTarget(id: string, focus: boolean): () => void {
  const started = performance.now();
  let frame = 0;
  let still = 0;
  let found = false;
  let done = false;
  let watch: ResizeObserver | null = null;

  const letGo = () => {
    if (done) return;
    done = true;
    if (frame) cancelAnimationFrame(frame);
    window.clearTimeout(still);
    window.clearTimeout(latest);
    watch?.disconnect();
    for (const name of TAKES_OVER) window.removeEventListener(name, letGo);
  };
  const place = () => {
    frame = 0;
    if (done) return;
    const target = document.getElementById(id);
    if (!target) {

      if (performance.now() - started < 3000) frame = requestAnimationFrame(place);
      else letGo();
      return;
    }
    if (!found) {
      found = true;

      if (focus && target.tabIndex === -1) target.focus({ preventScroll: true });
      watch = new ResizeObserver(() => {
        window.clearTimeout(still);
        still = window.setTimeout(letGo, 1500);
        if (!frame) frame = requestAnimationFrame(place);
      });
      watch.observe(document.body);
    }

    target.scrollIntoView({ block: "start", behavior: "instant" });
  };

  const latest = window.setTimeout(letGo, 6000);
  for (const name of TAKES_OVER) window.addEventListener(name, letGo, { passive: true });
  frame = requestAnimationFrame(place);
  return letGo;
}

const PLACE_KEY = "flhouse:reading-place";
const storage = () => {
  try {
    return typeof window === "undefined" ? null : window.sessionStorage;
  } catch {
    return null;
  }
};

const placeBeforeLoad = (() => {
  try {
    return storage()?.getItem(PLACE_KEY) ?? null;
  } catch {
    return null;
  }
})();

export function rememberPlace(id: string) {
  try {
    storage()?.setItem(PLACE_KEY, id);
  } catch {

  }
}

function howThePageOpened(): string {
  const entry = performance.getEntriesByType("navigation")[0] as
    | PerformanceNavigationTiming
    | undefined;
  return entry?.type ?? "navigate";
}

export function useJumps() {
  const location = useLocation();
  const letGo = useRef<() => void>(() => {});
  const opened = useRef(false);

  useEffect(() => {
    const first = !opened.current;
    opened.current = true;
    const how = howThePageOpened();
    if (first && how === "reload") {

      if (placeBeforeLoad && placeBeforeLoad !== "top" && window.scrollY < 4)
        letGo.current = holdOnTarget(placeBeforeLoad, false);
      return;
    }
    const fresh = first && how === "navigate";
    if (!location.hash || !fresh) return;
    letGo.current();

    window.dispatchEvent(new Event("hashchange"));
    letGo.current = holdOnTarget(decodeURIComponent(location.hash.slice(1)), true);

  }, [location.key]);

  useEffect(() => {
    const onClick = (event: MouseEvent) => {
      if (event.defaultPrevented || event.button !== 0) return;
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const link = (event.target as Element | null)?.closest?.('a[href^="#"]');
      const id = link?.getAttribute("href")?.slice(1);
      if (!id) return;
      letGo.current();
      letGo.current = holdOnTarget(decodeURIComponent(id), false);
    };
    document.addEventListener("click", onClick);
    return () => {
      document.removeEventListener("click", onClick);
      letGo.current();
    };
  }, []);
}
