import { useEffect, useState } from "react";

export function useMinWidth(px: number) {
  const query = `(min-width: ${px}px)`;
  const [matches, setMatches] = useState(() => {
    if (typeof window === "undefined") return true;
    if (typeof window.matchMedia === "function") return window.matchMedia(query).matches;
    return window.innerWidth >= px;
  });

  useEffect(() => {
    if (typeof window.matchMedia !== "function") {
      const onResize = () => setMatches(window.innerWidth >= px);
      window.addEventListener("resize", onResize);
      return () => window.removeEventListener("resize", onResize);
    }
    const media = window.matchMedia(query);
    const onChange = () => setMatches(media.matches);
    onChange();
    media.addEventListener("change", onChange);
    return () => media.removeEventListener("change", onChange);
  }, [px, query]);

  return matches;
}
