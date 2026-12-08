"use client";

import { useState } from "react";
import { useSession } from "@/lib/session";

/** Turns an Adventurer (guest) into a real account, in place, right where it's needed. */
export function AccountForm({ title, blurb, submitLabel = "Create account", onDone }: {
  title: string;
  blurb?: string;
  submitLabel?: string;
  onDone?: () => void;
}) {
  const { signIn, toast } = useSession();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);

  return (
    <form
      className="flex flex-col gap-2 rounded-md border-2 border-ink bg-stock p-4"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        try {
          await signIn(name, email);
          toast(`Welcome, ${name.trim() || "adventurer"}! Your account is ready.`);
          onDone?.();
        } catch (err) {
          toast(err instanceof Error ? err.message : "Couldn't create your account.", "error");
        } finally {
          setBusy(false);
        }
      }}
    >
      <p className="text-[16px] font-semibold">{title}</p>
      {blurb && <p className="text-[14px] text-muted">{blurb}</p>}
      <label className="sr-only" htmlFor="acct-name">Name</label>
      <input id="acct-name" className="field" placeholder="Your name" value={name} onChange={(e) => setName(e.target.value)} required autoComplete="name" />
      <label className="sr-only" htmlFor="acct-email">Email</label>
      <input id="acct-email" className="field" type="email" placeholder="Email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="email" />
      <button className="btn btn-ink" type="submit" disabled={busy}>{busy ? "One moment..." : submitLabel}</button>
      <p className="text-[12px] text-muted">Already have an account? Enter the same name and email to sign back in.</p>
    </form>
  );
}
