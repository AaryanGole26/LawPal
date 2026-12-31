import { useEffect, useState } from "react";
import { apiFetch } from "./api";

/** Loads `path` and reloads when it changes. A null path loads nothing. */
export const useApi = (path) => {
  const [state, setState] = useState({ path: null, data: null, error: null });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!path) return undefined;
    const controller = new AbortController();
    apiFetch(path, { signal: controller.signal })
      .then((data) => setState({ path, data, error: null }))
      .catch((error) => {
        if (error.name !== "AbortError") setState({ path, data: null, error });
      });
    return () => controller.abort();
  }, [path, attempt]);

  const current = state.path === path;
  return { data: current ? state.data : null, error: current ? state.error : null, loading: Boolean(path) && !current, retry: () => setAttempt((n) => n + 1) };
};
