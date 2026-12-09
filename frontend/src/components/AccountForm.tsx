"use client";

import { useState } from "react";
import { useSession } from "@/lib/session";

/**
 * Create an account (name, email, password) or sign back in (email, password).
 * A guest who creates an account keeps their chats: the server upgrades the same person in place.
 */
export function AccountForm({ title, blurb, submitLabel = "Create account", onDone, bare = false, startWith = "create" }: {
  title: string;
  blurb?: string;
  submitLabel?: string;
  onDone?: () => void;
  /** No panel around it, for the account menu. */
  bare?: boolean;
  startWith?: "create" | "signin";
}) {
  const { register, signIn, toast } = useSession();
  const [mode, setMode] = useState<"create" | "signin">(startWith);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const creating = mode === "create";
  const id = bare ? "menu" : "acct";

  return (
    <form
      className={bare ? "flex flex-col gap-2" : "flex flex-col gap-2 rounded-md border-2 border-ink bg-stock p-4"}
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        try {
          if (creating) {
            await register(name, email, password);
            toast(`Welcome, ${name.trim()}! Your account is ready.`);
          } else {
            const who = await signIn(email, password);
            toast(`Welcome back, ${who}.`);
          }
          setPassword("");
          onDone?.();
        } catch (err) {
          toast(err instanceof Error ? err.message : creating ? "Couldn't create your account." : "Couldn't sign in.", "error");
        } finally {
          setBusy(false);
        }
      }}
    >
      <p className={bare ? "px-1 text-[14px] font-semibold" : "text-[16px] font-semibold"}>{creating ? title : "Sign in"}</p>
      {blurb && creating && <p className={bare ? "px-1 pb-1 text-[13px] text-muted" : "text-[14px] text-muted"}>{blurb}</p>}
      {creating && (
        <>
          <label className="sr-only" htmlFor={`${id}-name`}>Name</label>
          <input id={`${id}-name`} className="field" placeholder="Your name" value={name} onChange={(e) => setName(e.target.value)} required autoComplete="name" />
        </>
      )}
      <label className="sr-only" htmlFor={`${id}-email`}>Email</label>
      <input id={`${id}-email`} className="field" type="email" placeholder="Email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="email" />
      <label className="sr-only" htmlFor={`${id}-password`}>Password</label>
      <input
        id={`${id}-password`}
        className="field"
        type="password"
        placeholder={creating ? "Password, at least 8 characters" : "Password"}
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        required
        minLength={creating ? 8 : undefined}
        autoComplete={creating ? "new-password" : "current-password"}
      />
      <button className={`btn btn-ink ${bare ? "btn-sm" : ""}`} type="submit" disabled={busy}>
        {busy ? "One moment..." : creating ? submitLabel : "Sign in"}
      </button>
      <p className={`text-[13px] text-muted ${bare ? "px-1" : ""}`}>
        {creating ? "Already have an account? " : "New here? "}
        <button type="button" className="font-semibold text-ink underline underline-offset-2" onClick={() => setMode(creating ? "signin" : "create")}>
          {creating ? "Sign in" : "Create an account"}
        </button>
      </p>
    </form>
  );
}
