import { useCallback, useRef, useState } from "react";
import { ApiError, toApiError } from "./api";

export const SLOW_AFTER_MS = 4000;

interface State<T> {
  loading: boolean;
  slow: boolean;
  error: ApiError | null;
  data: T | null;
}

/** One request at a time; extra calls while one is in flight are ignored. */
export function useSingleFlight<T>() {
  const [state, setState] = useState<State<T>>({ loading: false, slow: false, error: null, data: null });
  const inFlight = useRef(false);

  const run = useCallback(async (fn: () => Promise<T>): Promise<T | undefined> => {
    if (inFlight.current) return undefined;
    inFlight.current = true;
    setState({ loading: true, slow: false, error: null, data: null });
    const timer = setTimeout(() => setState((s) => ({ ...s, slow: true })), SLOW_AFTER_MS);
    try {
      const data = await fn();
      setState({ loading: false, slow: false, error: null, data });
      return data;
    } catch (e) {
      setState({ loading: false, slow: false, error: toApiError(e), data: null });
      return undefined;
    } finally {
      clearTimeout(timer);
      inFlight.current = false;
    }
  }, []);

  return { ...state, run };
}
