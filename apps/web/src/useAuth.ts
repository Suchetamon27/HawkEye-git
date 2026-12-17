import { useCallback, useEffect, useState } from "react";
import { getAuthMe, postDevLogin, postLogout, setSessionToken } from "./api";
import type { AuthMe } from "./types";

export interface AuthState {
  me: AuthMe | null;
  loading: boolean;
  error: string | null;
}

/**
 * Maintainer session state. The server is the only authority: this hook never
 * assumes a login, and every privileged call is still checked server-side.
 */
export function useAuth() {
  const [state, setState] = useState<AuthState>({ me: null, loading: true, error: null });

  const refresh = useCallback(async () => {
    setState((s) => ({ ...s, loading: true, error: null }));
    try {
      const me = await getAuthMe();
      setSessionToken(me.authenticated ? (me.session_token ?? null) : null);
      setState({ me, loading: false, error: null });
      return me;
    } catch (e) {
      setState({ me: null, loading: false, error: e instanceof Error ? e.message : String(e) });
      return null;
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const devLogin = useCallback(async (login: string) => {
    const me = await postDevLogin(login);
    setSessionToken(me.session_token ?? null);
    setState({ me, loading: false, error: null });
    return me;
  }, []);

  const logout = useCallback(async () => {
    const csrf = state.me?.csrf_token;
    if (csrf) await postLogout(csrf).catch(() => undefined);
    setSessionToken(null);
    setState({ me: null, loading: false, error: null });
  }, [state.me?.csrf_token]);

  return { ...state, refresh, devLogin, logout };
}
