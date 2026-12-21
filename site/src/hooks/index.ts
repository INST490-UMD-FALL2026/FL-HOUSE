import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type RefObject,
} from "react";

const canMatch = typeof window !== "undefined" && "matchMedia" in window;

export function useMedia(query: string): boolean {
  const subscribe = useCallback(
    (notify: () => void) => {
      if (!canMatch) return () => {};
      const list = window.matchMedia(query);
      list.addEventListener("change", notify);
      return () => list.removeEventListener("change", notify);
    },
    [query],
  );
  return useSyncExternalStore(
    subscribe,
    () => (canMatch ? window.matchMedia(query).matches : false),
    () => false,
  );
}

export function useViewportHeight(): number {
  return useSyncExternalStore(
    (notify) => {
      window.addEventListener("resize", notify);
      return () => window.removeEventListener("resize", notify);
    },
    () => window.innerHeight,
    () => 900,
  );
}

export const useReducedMotion = () =>
  useMedia("(prefers-reduced-motion: reduce)");

export function useSize<T extends Element>(): [
  (node: T | null) => void,
  { width: number; height: number },
] {
  const [node, setNode] = useState<T | null>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  useLayoutEffect(() => {
    if (!node) return;
    const read = (width: number, height: number) =>
      setSize((old) =>
        Math.abs(old.width - width) < 0.5 && Math.abs(old.height - height) < 0.5
          ? old
          : { width, height },
      );
    const box = node.getBoundingClientRect();
    read(box.width, box.height);
    const observer = new ResizeObserver((entries) => {
      const rect = entries[0].contentRect;
      read(rect.width, rect.height);
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, [node]);
  return [setNode, size];
}

export function useScrollProgress<T extends HTMLElement>(
  enabled = true,
  step = 0.002,
): [RefObject<T | null>, number] {
  const ref = useRef<T | null>(null);
  const [progress, setProgress] = useState(0);
  useEffect(() => {
    if (!enabled) return;
    let frame = 0;
    const measure = () => {
      frame = 0;
      const node = ref.current;
      if (!node) return;
      const rect = node.getBoundingClientRect();
      const travel = rect.height - window.innerHeight;
      const value =
        travel <= 0 ? (rect.top <= 0 ? 1 : 0) : Math.min(1, Math.max(0, -rect.top / travel));
      setProgress((old) => (Math.abs(old - value) < step && value !== 0 && value !== 1 ? old : value));
    };
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(measure);
    };
    measure();
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    return () => {
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
      if (frame) cancelAnimationFrame(frame);
    };
  }, [enabled, step]);
  return [ref, progress];
}

export function useActiveIndex(
  count: number,
  line = 0.55,
): [(index: number) => (node: HTMLElement | null) => void, number] {
  const nodes = useRef<(HTMLElement | null)[]>([]);
  const [active, setActive] = useState(0);
  const register = useCallback(
    (index: number) => (node: HTMLElement | null) => {
      nodes.current[index] = node;
    },
    [],
  );
  useEffect(() => {
    let frame = 0;
    const measure = () => {
      frame = 0;
      const y = window.innerHeight * line;
      let current = 0;
      for (let i = 0; i < count; i++) {
        const node = nodes.current[i];
        if (node && node.getBoundingClientRect().top <= y) current = i;
      }
      setActive(current);
    };
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(measure);
    };
    measure();
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    return () => {
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
      if (frame) cancelAnimationFrame(frame);
    };
  }, [count, line]);
  return [register, active];
}

export function useNear<T extends Element>(
  margin = "600px",
): [RefObject<T | null>, boolean] {
  const ref = useRef<T | null>(null);
  const [near, setNear] = useState(false);
  useEffect(() => {
    const node = ref.current;
    if (!node || near) return;
    if (!("IntersectionObserver" in window)) {
      setNear(true);
      return;
    }
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setNear(true);
          observer.disconnect();
        }
      },
      { rootMargin: margin },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [margin, near]);
  return [ref, near];
}
