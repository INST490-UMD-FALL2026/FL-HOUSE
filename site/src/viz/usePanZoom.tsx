import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type MouseEvent as ReactMouseEvent,
  type PointerEvent,
} from "react";

export type View = { k: number; x: number; y: number };
const HOME: View = { k: 1, x: 0, y: 0 };

const SETTLED_MS = 350;

let pageWheelAt = 0;
let maps = 0;
const notePageWheel = (event: WheelEvent) => {
  if (!event.defaultPrevented) pageWheelAt = performance.now();
};

function watchPageWheel() {
  if (maps++ === 0) window.addEventListener("wheel", notePageWheel, { passive: true });
  return () => {
    if (--maps === 0) window.removeEventListener("wheel", notePageWheel);
  };
}

export function usePanZoom(width: number, height: number, maxZoom = 12, drawing: unknown = null) {
  const [view, setView] = useState<View>(HOME);

  const [drawn, setDrawn] = useState(drawing);
  if (!Object.is(drawn, drawing)) {
    setDrawn(drawing);
    setView(HOME);
  }
  const live = useRef({ view, width, height, maxZoom });
  live.current = { view, width, height, maxZoom };
  const drag = useRef<{ x: number; y: number; view: View; moved: boolean } | null>(null);
  const touches = useRef(new Map<number, { x: number; y: number }>());
  const pinch = useRef<{ distance: number } | null>(null);
  const [node, setNode] = useState<SVGSVGElement | null>(null);

  const clamp = useCallback((next: View): View => {
    const { width: w, height: h, maxZoom: max } = live.current;
    const k = Math.min(max, Math.max(1, next.k));
    return {
      k,
      x: Math.min(0, Math.max(-w * (k - 1), next.x)),
      y: Math.min(0, Math.max(-h * (k - 1), next.y)),
    };
  }, []);

  const zoomAt = useCallback(
    (factor: number, px?: number, py?: number) =>
      setView((old) => {
        const { width: w, height: h, maxZoom: max } = live.current;
        const k = Math.min(max, Math.max(1, old.k * factor));
        const ax = px ?? w / 2;
        const ay = py ?? h / 2;
        const cx = (ax - old.x) / old.k;
        const cy = (ay - old.y) / old.k;
        return clamp({ k, x: ax - cx * k, y: ay - cy * k });
      }),
    [clamp],
  );

  useEffect(watchPageWheel, []);

  useEffect(() => {
    if (!node) return;
    const onWheel = (event: WheelEvent) => {
      const { view: now, maxZoom: max } = live.current;
      const pinching = event.ctrlKey || event.metaKey;
      const settled = performance.now() - pageWheelAt > SETTLED_MS;
      if (!pinching && !settled) return;
      const out = event.deltaY > 0;
      if (!pinching && ((out && now.k <= 1) || (!out && now.k >= max))) return;
      event.preventDefault();
      const lines = event.deltaMode === 1 ? 16 : 1;
      const rect = node.getBoundingClientRect();
      zoomAt(
        Math.exp(-event.deltaY * lines * (pinching ? 0.012 : 0.0022)),
        event.clientX - rect.left,
        event.clientY - rect.top,
      );
    };
    node.addEventListener("wheel", onWheel, { passive: false });
    return () => node.removeEventListener("wheel", onWheel);
  }, [node, zoomAt]);

  const reset = useCallback(() => setView(HOME), []);
  const point = (event: PointerEvent<SVGSVGElement>) => {
    const rect = event.currentTarget.getBoundingClientRect();
    return { x: event.clientX - rect.left, y: event.clientY - rect.top };
  };

  return {
    view,
    zoom: zoomAt,
    reset,
    zoomed: view.k > 1,

    dragging: () => !!drag.current?.moved,
    transform: `translate(${view.x} ${view.y}) scale(${view.k})`,

    bind: setNode,
    handlers: {
      onPointerDown: (event: PointerEvent<SVGSVGElement>) => {
        if (event.pointerType === "touch") {
          touches.current.set(event.pointerId, point(event));
          if (touches.current.size === 2) {
            const [a, b] = [...touches.current.values()];
            pinch.current = { distance: Math.hypot(a.x - b.x, a.y - b.y) };
            drag.current = null;
            return;
          }

          if (touches.current.size > 2) {
            pinch.current = null;
            drag.current = null;
            return;
          }
        }
        drag.current = { x: event.clientX, y: event.clientY, view, moved: false };
      },
      onPointerMove: (event: PointerEvent<SVGSVGElement>) => {
        if (event.pointerType === "touch" && touches.current.has(event.pointerId)) {
          touches.current.set(event.pointerId, point(event));
          if (pinch.current && touches.current.size === 2) {
            const [a, b] = [...touches.current.values()];
            const distance = Math.hypot(a.x - b.x, a.y - b.y);
            if (pinch.current.distance > 0)
              zoomAt(distance / pinch.current.distance, (a.x + b.x) / 2, (a.y + b.y) / 2);
            pinch.current = { distance };
            return;
          }
        }
        const d = drag.current;
        if (!d) return;
        const dx = event.clientX - d.x;
        const dy = event.clientY - d.y;
        if (!d.moved && Math.hypot(dx, dy) < 4) return;
        if (!d.moved) {
          d.moved = true;

          try {
            event.currentTarget.setPointerCapture(event.pointerId);
          } catch {

          }
        }
        setView(clamp({ k: d.view.k, x: d.view.x + dx, y: d.view.y + dy }));
      },
      onPointerUp: (event: PointerEvent<SVGSVGElement>) => {
        touches.current.delete(event.pointerId);
        if (touches.current.size === 2) {

          const [a, b] = [...touches.current.values()];
          pinch.current = { distance: Math.hypot(a.x - b.x, a.y - b.y) };
        } else pinch.current = null;

        window.setTimeout(() => (drag.current = null), 0);
      },
      onPointerCancel: (event: PointerEvent<SVGSVGElement>) => {
        touches.current.delete(event.pointerId);
        pinch.current = null;
        drag.current = null;
      },
      onPointerLeave: () => {

        if (!drag.current?.moved) drag.current = null;
      },
      onDoubleClick: (event: ReactMouseEvent<SVGSVGElement>) => {
        const rect = event.currentTarget.getBoundingClientRect();
        zoomAt(2, event.clientX - rect.left, event.clientY - rect.top);
      },
    },

    keys: {
      tabIndex: 0,
      onKeyDown: (event: KeyboardEvent<HTMLElement>) => {
        if (event.target !== event.currentTarget) return;
        const step = 60;
        const move = (dx: number, dy: number) =>
          setView((old) => clamp({ k: old.k, x: old.x + dx, y: old.y + dy }));
        if (event.key === "+" || event.key === "=") zoomAt(1.6);
        else if (event.key === "-" || event.key === "_") zoomAt(1 / 1.6);
        else if (event.key === "0") reset();
        else if (view.k > 1 && event.key === "ArrowLeft") move(step, 0);
        else if (view.k > 1 && event.key === "ArrowRight") move(-step, 0);
        else if (view.k > 1 && event.key === "ArrowUp") move(0, step);
        else if (view.k > 1 && event.key === "ArrowDown") move(0, -step);
        else return;
        event.preventDefault();
      },
    },
  };
}

export type PanZoom = ReturnType<typeof usePanZoom>;

export function MapControls({ pan, what = "map" }: { pan: PanZoom; what?: string }) {
  return (
    <div className="map-ctl">
      {pan.zoomed && (
        <button type="button" className="map-reset" onClick={pan.reset}>
          ↺ Whole {what}
        </button>
      )}
      <p className="map-hint">
        {pan.zoomed ? "Drag to move" : "Scroll or pinch to zoom"}
        <span className="sr-only">
          . With the keyboard: plus and minus zoom, the arrow keys move, zero shows the whole {what}.
        </span>
      </p>
    </div>
  );
}
