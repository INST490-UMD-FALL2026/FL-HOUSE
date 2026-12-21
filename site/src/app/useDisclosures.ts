import { useEffect } from "react";

export function useDisclosures() {
  useEffect(() => {
    const onToggle = (event: Event) => {
      const box = event.target;
      if (!(box instanceof HTMLDetailsElement) || box.open) return;
      if (!box.classList.contains("more")) return;
      const edge = parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0;
      if (box.getBoundingClientRect().top < edge)
        box.scrollIntoView({ block: "start", behavior: "instant" });
    };

    document.addEventListener("toggle", onToggle, true);
    return () => document.removeEventListener("toggle", onToggle, true);
  }, []);
}
