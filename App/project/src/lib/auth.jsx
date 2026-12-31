import { createContext, useContext, useEffect, useState } from "react";
import { supabase } from "./supabase";

const AuthContext = createContext({ user: null, ready: true });
export const useAuth = () => useContext(AuthContext);

export const AuthProvider = ({ children }) => {
  const [state, setState] = useState({ user: null, ready: !supabase });

  useEffect(() => {
    if (!supabase) return undefined;
    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((event, session) => {
      // Token refreshes fire this too; keep the same object so pages do not reload.
      setState((old) => (old.ready && old.user?.id === session?.user?.id ? old : { user: session?.user ?? null, ready: true }));
      // Recovery emails can land on any page: the Site URL is used when this
      // deployment is not on the Supabase redirect allow list.
      if (event === "PASSWORD_RECOVERY" && window.location.pathname !== "/reset-password") {
        window.location.assign("/reset-password");
      }
    });
    return () => subscription.unsubscribe();
  }, []);

  return <AuthContext.Provider value={state}>{children}</AuthContext.Provider>;
};
