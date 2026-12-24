import { createContext, useContext, useMemo, useState } from "react";
import { signInWithPassword } from "./auth-api.js";
import { clearAccessToken } from "./session.js";

const AuthContext = createContext(null);

export function AuthProvider({ children, initialUser = null }) {
  const [user, setUser] = useState(initialUser);

  async function signIn(credentials) {
    const nextUser = await signInWithPassword(credentials);
    setUser(nextUser);
    return nextUser;
  }

  function signOut() {
    clearAccessToken();
    setUser(null);
  }

  const value = useMemo(() => ({ user, signIn, signOut }), [user]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside AuthProvider.");
  return context;
}
