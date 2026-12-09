"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api, getAdminKey, getToken, setAdminKey, setToken } from "./api";
import type { AppConfig, UserLite } from "./types";

type Toast = { id: number; text: string; tone: "info" | "money" | "error" };

type Session = {
  config: AppConfig | null;
  user: UserLite | null;
  personas: UserLite[];
  ready: boolean;
  /** The hidden admin toggle (five quick clicks on the footer tagline). Switching people needs it. */
  adminMode: boolean;
  enterAdminMode: () => Promise<void>;
  exitAdminMode: () => void;
  signInAs: (persona: string) => Promise<void>;
  /** Signs back in with email and password. Resolves to the person's name. */
  signIn: (email: string, password: string) => Promise<string>;
  register: (name: string, email: string, password: string) => Promise<void>;
  signOut: () => void;
  toast: (text: string, tone?: Toast["tone"]) => void;
};

const Ctx = createContext<Session | null>(null);

const USER_KEY = "sidequest.user";
// Who you were before turning admin mode on, so turning it off puts you back.
const OWN_KEY = "sidequest.ownSession";

type Saved = { token: string | null; user: UserLite | null };

function readJSON<T>(key: string): T | null {
  try {
    return JSON.parse(window.localStorage.getItem(key) || "null") as T | null;
  } catch {
    return null;
  }
}

function writeJSON(key: string, value: unknown) {
  try {
    if (value === null) window.localStorage.removeItem(key);
    else window.localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* ignore */
  }
}

export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [user, setUser] = useState<UserLite | null>(null);
  const [personas, setPersonas] = useState<UserLite[]>([]);
  const [ready, setReady] = useState(false);
  const [adminMode, setAdminMode] = useState(false);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const seq = useRef(0);

  const toast = useCallback((text: string, tone: Toast["tone"] = "info") => {
    const id = ++seq.current;
    setToasts((t) => [...t.slice(-2), { id, text, tone }]);
    window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4200);
  }, []);

  const remember = (u: UserLite | null) => {
    setUser(u);
    writeJSON(USER_KEY, u);
  };

  // Every visitor is someone: a first visit browses as "Adventurer" and makes an account only to pay or host.
  const becomeGuest = useCallback(async () => {
    setToken(null);
    try {
      const res = await api<{ token: string; user: UserLite }>("/auth/guest", { method: "POST" });
      setToken(res.token);
      remember(res.user);
    } catch {
      remember(null);
    }
  }, []);

  // Back to the account you had before admin mode, or a fresh Adventurer if there wasn't one.
  const leaveAdminMode = useCallback(() => {
    const own = readJSON<Saved>(OWN_KEY);
    setAdminKey(null);
    writeJSON(OWN_KEY, null);
    setAdminMode(false);
    setPersonas([]);
    if (own?.token && own.user) {
      setToken(own.token);
      remember(own.user);
    } else {
      void becomeGuest();
    }
  }, [becomeGuest]);

  const signInAs = useCallback(async (persona: string) => {
    const res = await api<{ token: string; user: UserLite }>("/auth/demo", { method: "POST", json: { persona } });
    setToken(res.token);
    remember(res.user);
  }, []);

  const signIn = useCallback(async (email: string, password: string) => {
    const res = await api<{ token: string; user: UserLite }>("/auth/login", { method: "POST", json: { email, password } });
    setToken(res.token);
    remember(res.user);
    return res.user.name;
  }, []);

  const register = useCallback(async (name: string, email: string, password: string) => {
    const res = await api<{ token: string; user: UserLite }>("/auth/register", { method: "POST", json: { name, email, password } });
    setToken(res.token);
    remember(res.user);
  }, []);

  const signOut = useCallback(() => {
    void becomeGuest();
  }, [becomeGuest]);

  const enterAdminMode = useCallback(async () => {
    const { admin_key } = await api<{ admin_key: string }>("/auth/admin", { method: "POST" });
    writeJSON(OWN_KEY, { token: getToken(), user: readJSON<UserLite>(USER_KEY) } satisfies Saved);
    setAdminKey(admin_key);
    setAdminMode(true);
    setPersonas(await api<UserLite[]>("/personas"));
  }, []);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const cfg = await api<AppConfig>("/config");
        if (!alive) return;
        setConfig(cfg);
        // Admin mode survives a reload until its key expires or the server turns it off.
        let admin = false;
        if (getAdminKey()) {
          try {
            const list = await api<UserLite[]>("/personas");
            if (!alive) return;
            setPersonas(list);
            setAdminMode(true);
            admin = true;
          } catch {
            leaveAdminMode();
          }
        }
        let restored = false;
        if (getToken() && readJSON<UserLite>(USER_KEY)) {
          try {
            const me = await api<{ user: UserLite }>("/me");
            // A sample person outside admin mode is a leftover from the old demo. Start fresh.
            if (!me.user.persona || admin) {
              if (alive) remember(me.user);
              restored = true;
            }
          } catch {
            /* expired or unknown: start fresh below */
          }
        }
        if (!restored && !admin) await becomeGuest();
      } catch (e) {
        toast(e instanceof Error ? e.message : "Couldn't load Sidequest.", "error");
      } finally {
        if (alive) setReady(true);
      }
    })();
    return () => {
      alive = false;
    };
  }, [becomeGuest, leaveAdminMode, toast]);

  const value = useMemo(
    () => ({ config, user, personas, ready, adminMode, enterAdminMode, exitAdminMode: leaveAdminMode, signInAs, signIn, register, signOut, toast }),
    [config, user, personas, ready, adminMode, enterAdminMode, leaveAdminMode, signInAs, signIn, register, signOut, toast],
  );

  return (
    <Ctx.Provider value={value}>
      {children}
      <div aria-live="polite" className="fixed left-4 right-4 top-20 z-50 flex flex-col items-start gap-2 sm:left-auto sm:right-6 sm:items-end">
        {toasts.map((t) => (
          <div
            key={t.id}
            className={`toast max-w-sm rounded border-2 px-4 py-3 text-[15px] font-semibold shadow-[0_4px_0_var(--ink)] ${
              t.tone === "error"
                ? "border-stamp bg-white text-stamp"
                : t.tone === "money"
                  ? "border-money bg-money text-white"
                  : "border-ink bg-stock text-ink"
            }`}
          >
            {t.text}
          </div>
        ))}
      </div>
    </Ctx.Provider>
  );
}

export function useSession() {
  const s = useContext(Ctx);
  if (!s) throw new Error("useSession outside SessionProvider");
  return s;
}
