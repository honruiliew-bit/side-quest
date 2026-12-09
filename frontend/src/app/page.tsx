"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ListingCard } from "@/components/ListingCard";
import { api } from "@/lib/api";
import { CATEGORIES, CategoryIcon, categoriesOf, type CategoryId } from "@/lib/categories";
import { useSession } from "@/lib/session";
import type { QuestCard } from "@/lib/types";

const WHEN = [
  { id: "any", label: "Any time" },
  { id: "weekend", label: "This weekend" },
  { id: "week", label: "Next 7 days" },
  { id: "month", label: "Next 30 days" },
] as const;
const BUDGET = [
  { id: 0, label: "Any budget" },
  { id: 5000, label: "Up to $50" },
  { id: 10000, label: "Up to $100" },
  { id: 20000, label: "Up to $200" },
] as const;

function inWindow(iso: string, when: string) {
  const t = new Date(iso).getTime();
  const now = Date.now();
  const day = 86400000;
  if (when === "week") return t - now <= 7 * day;
  if (when === "month") return t - now <= 30 * day;
  if (when === "weekend") {
    const d = new Date();
    const toSat = (6 - d.getDay() + 7) % 7;
    const sat = new Date(d.getFullYear(), d.getMonth(), d.getDate() + toSat).getTime();
    return t >= Math.min(sat, now) && t < sat + 2 * day;
  }
  return true;
}

export default function Home() {
  const { ready, toast, adminMode, signInAs } = useSession();
  const router = useRouter();
  const [quests, setQuests] = useState<QuestCard[] | null>(null);
  const [starting, setStarting] = useState(false);
  const [where, setWhere] = useState("");
  const [when, setWhen] = useState<string>("any");
  const [budget, setBudget] = useState<number>(0);
  const [cat, setCat] = useState<CategoryId>("all");

  const startTour = async () => {
    setStarting(true);
    try {
      const { id } = await api<{ id: string }>("/demo/tour", { method: "POST" });
      await signInAs("leo");
      router.push(`/q/${id}`);
    } catch (e) {
      toast(e instanceof Error ? e.message : "Couldn't start the tour.", "error");
      setStarting(false);
    }
  };

  useEffect(() => {
    if (!ready) return;
    const load = () =>
      api<QuestCard[]>("/quests?status=all")
        .then(setQuests)
        .catch((e) => toast(e.message, "error"));
    load();
    const t = window.setInterval(() => document.visibilityState === "visible" && load(), 5000);
    return () => window.clearInterval(t);
  }, [ready, toast]);

  const listed = (quests ?? []).filter((q) => !q.tour);
  const upcoming = listed.filter((q) => ["open", "on", "locked"].includes(q.status) && !q.trip_over);
  const arrived = listed.filter((q) => q.status === "completed");
  const missed = listed.filter((q) => q.status === "cancelled" && (q.joined_count ?? 0) > 0);
  const needle = where.trim().toLowerCase();
  const shown = upcoming.filter((q) => {
    const price = q.status === "locked" ? q.share_cents : q.hold_cents;
    return (
      categoriesOf(q).includes(cat) &&
      inWindow(q.starts_at, when) &&
      (!budget || price <= budget) &&
      (!needle || `${q.title} ${q.area} ${q.from_label} ${q.to_label}`.toLowerCase().includes(needle))
    );
  });
  const filtering = !!needle || when !== "any" || budget > 0 || cat !== "all";
  const counts = Object.fromEntries(CATEGORIES.map((c) => [c.id, upcoming.filter((q) => categoriesOf(q).includes(c.id)).length]));

  return (
    <>
      <section className="platform border-b-2 border-ink" aria-labelledby="hero-h">
        <div className="tactile" aria-hidden="true" />
        <div className="mx-auto flex max-w-page flex-col items-center gap-6 px-4 pb-8 pt-8 sm:px-10">
          <h1 id="hero-h" className="display text-center text-[40px] sm:text-[56px]">Everyone pays in before you book.</h1>
          <form
            role="search"
            onSubmit={(e) => {
              e.preventDefault();
              document.getElementById("listings")?.scrollIntoView({ behavior: "smooth" });
            }}
            className="flex w-full max-w-[860px] flex-col overflow-hidden rounded-[28px] border-2 border-ink bg-stock shadow-[0_6px_0_var(--ink)] sm:flex-row sm:items-stretch sm:rounded-full"
          >
            <label className="flex min-w-0 flex-[1.4] flex-col px-6 py-3 hover:bg-white sm:rounded-l-full">
              <span className="text-[12px] font-bold">Where</span>
              <input
                className="min-w-0 bg-transparent text-[15px] outline-none placeholder:text-muted"
                placeholder="Search places or plans"
                value={where}
                onChange={(e) => setWhere(e.target.value)}
              />
            </label>
            <span aria-hidden="true" className="mx-0 h-px bg-rule sm:my-3 sm:h-auto sm:w-px" />
            <label className="flex flex-1 flex-col px-6 py-3 hover:bg-white">
              <span className="text-[12px] font-bold">When</span>
              <select className="cursor-pointer bg-transparent text-[15px] outline-none" value={when} onChange={(e) => setWhen(e.target.value)}>
                {WHEN.map((w) => <option key={w.id} value={w.id}>{w.label}</option>)}
              </select>
            </label>
            <span aria-hidden="true" className="mx-0 h-px bg-rule sm:my-3 sm:h-auto sm:w-px" />
            <label className="flex flex-1 flex-col px-6 py-3 hover:bg-white">
              <span className="text-[12px] font-bold">Budget per person</span>
              <select className="cursor-pointer bg-transparent text-[15px] outline-none" value={budget} onChange={(e) => setBudget(Number(e.target.value))}>
                {BUDGET.map((b) => <option key={b.id} value={b.id}>{b.label}</option>)}
              </select>
            </label>
            <div className="flex items-center p-2 sm:pr-3">
              {/* .btn sets its own corner radius, so the circle needs ! to win. */}
              <button type="submit" className="btn btn-ink w-full !rounded-full sm:!h-12 sm:!min-h-0 sm:!w-12 sm:!p-0" aria-label="Search quests">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" aria-hidden="true">
                  <circle cx="10.5" cy="10.5" r="6.5" /><path d="m20 20-4.8-4.8" />
                </svg>
                <span className="sm:hidden">Search</span>
              </button>
            </div>
          </form>
          {adminMode && (
            <p className="flex flex-wrap items-center justify-center gap-3 text-[14px]">
              <button className="btn btn-ghost btn-sm" onClick={startTour} disabled={starting}>
                {starting ? "Setting up your quest" : "Take the 2-minute tour"}
              </button>
              Six steps on your own private quest. You play every person.
            </p>
          )}
        </div>
      </section>

      <nav aria-label="Categories" className="sticky top-0 z-20 border-b border-rule bg-paper/95 backdrop-blur">
        <div className="mx-auto flex max-w-page gap-8 overflow-x-auto px-4 sm:px-10">
          {CATEGORIES.map((c) => (
            <button
              key={c.id}
              type="button"
              aria-pressed={cat === c.id}
              onClick={() => setCat(c.id)}
              className={`flex shrink-0 flex-col items-center gap-1.5 border-b-[3px] pb-3 pt-4 text-[13px] font-semibold transition-colors ${
                cat === c.id ? "border-ink text-ink" : "border-transparent text-muted hover:border-rule hover:text-ink"
              }`}
            >
              <CategoryIcon id={c.id} />
              <span>{c.label}</span>
              <span className="sr-only">, {counts[c.id] ?? 0} quests</span>
            </button>
          ))}
        </div>
      </nav>

      <main className="mx-auto flex max-w-page flex-col gap-16 px-4 pt-8 sm:px-10">
        <section id="listings" aria-labelledby="listings-h" className="flex scroll-mt-24 flex-col gap-6">
          <div className="flex flex-wrap items-baseline justify-between gap-3">
            <h2 id="listings-h" className="h2">{filtering ? `${shown.length} ${shown.length === 1 ? "quest" : "quests"} match` : "Upcoming quests"}</h2>
            {filtering && (
              <button
                type="button"
                className="text-[14px] font-semibold underline"
                onClick={() => { setWhere(""); setWhen("any"); setBudget(0); setCat("all"); }}
              >
                Clear filters
              </button>
            )}
          </div>
          <div className="grid gap-x-6 gap-y-10 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
            {quests === null &&
              [0, 1, 2, 3].map((i) => (
                <div key={i} className="flex flex-col gap-3" aria-hidden="true">
                  <div className="skeleton aspect-[4/3] rounded-md border-2 border-rule" />
                  <div className="skeleton h-4 w-3/4 rounded" />
                  <div className="skeleton h-4 w-1/2 rounded" />
                </div>
              ))}
            {shown.map((q) => <ListingCard key={q.id} q={q} />)}
          </div>
          {quests !== null && shown.length === 0 && (
            <div className="panel flex flex-col items-start gap-3 p-6">
              <p className="text-[17px] font-semibold">
                {filtering ? "Nothing matches those filters yet." : "No quests are boarding right now."}
              </p>
              <p className="text-[15px] text-muted">Start one and invite your friends. It runs once enough people commit.</p>
              <Link href="/new" className="btn btn-ink">Start a quest</Link>
            </div>
          )}
        </section>

        {arrived.length > 0 && (
          <section aria-labelledby="arrived-h" className="flex flex-col gap-6">
            <div>
              <h2 id="arrived-h" className="h2">Recently arrived</h2>
              <p className="mt-1 text-[15px] text-muted">Trips that ran, with what each person really paid.</p>
            </div>
            <div className="grid gap-x-6 gap-y-10 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
              {arrived.map((q) => <ListingCard key={q.id} q={q} />)}
            </div>
          </section>
        )}

        {missed.length > 0 && (
          <section aria-labelledby="missed-h" className="flex flex-col gap-6">
            <div>
              <h2 id="missed-h" className="h2">Didn&apos;t take off</h2>
              <p className="mt-1 text-[15px] text-muted">
                Plans that didn&apos;t get enough people by the deadline. Every hold was released, so nobody paid.
              </p>
            </div>
            <div className="grid gap-x-6 gap-y-10 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
              {missed.map((q) => <ListingCard key={q.id} q={q} />)}
            </div>
          </section>
        )}

        <section aria-labelledby="how-h" className="flex flex-col gap-6 border-t-2 border-ink pt-10">
          <h2 id="how-h" className="h2">How a quest works</h2>
          <ol className="grid gap-x-8 gap-y-6 sm:grid-cols-2 lg:grid-cols-4">
            {[
              { t: "Post what needs booking", d: "Describe the plan. Sidequest lists what has to be paid up front, like the car, the cabin or the groceries, and splits it fairly." },
              { t: "Friends hold their spot", d: "PayPal holds the most each person could pay. Nothing leaves their account, and more people means a smaller share." },
              { t: "Lock and book", d: "The host locks and everyone pays the final split. Sidequest holds it, so the host books knowing every share is covered." },
              { t: "Get paid back on the spot", d: "Show the receipt and the host is paid back straight away. Dropouts get refunds and extra costs become invoices." },
            ].map((s, i) => (
              <li key={s.t} className="flex flex-col gap-2">
                <span className="grid h-9 w-9 place-items-center rounded-full bg-ink font-black text-signal" style={{ fontStretch: "62%" }}>{i + 1}</span>
                <h3 className="h3">{s.t}</h3>
                <p className="text-[15px] leading-relaxed text-muted">{s.d}</p>
              </li>
            ))}
          </ol>
        </section>
      </main>
    </>
  );
}
