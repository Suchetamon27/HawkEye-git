import { useEffect, useRef, useState } from "react";

const HOT = "a, button, input, textarea, select, summary, [role='button'], [role='tab']";

function canUseCursor() {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return false;
  return window.matchMedia("(pointer: fine)").matches && !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

export function SignalCursor() {
  const ref = useRef<HTMLDivElement>(null);
  const [enabled] = useState(canUseCursor);

  useEffect(() => {
    if (!enabled) return;
    const node = ref.current;
    if (!node) return;

    const move = (event: PointerEvent) => {
      node.style.transform = `translate3d(${event.clientX}px, ${event.clientY}px, 0)`;
      const target = event.target as Element | null;
      node.classList.toggle("is-hot", Boolean(target?.closest(HOT)));
    };
    const hide = () => {
      node.style.opacity = "0";
    };
    const show = () => {
      node.style.opacity = "1";
    };

    window.addEventListener("pointermove", move, { passive: true });
    window.addEventListener("pointerleave", hide);
    window.addEventListener("pointerenter", show);
    return () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerleave", hide);
      window.removeEventListener("pointerenter", show);
    };
  }, [enabled]);

  if (!enabled) return null;
  return <div ref={ref} className="signal-cursor" aria-hidden data-testid="signal-cursor" />;
}
