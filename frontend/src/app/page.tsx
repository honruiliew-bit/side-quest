"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { LineBullet } from "@/components/Avatar";
import { Board } from "@/components/Board";
import { api } from "@/lib/api";
import { clock, dayShort, money, statusBoard } from "@/lib/format";
import { useSession } from "@/lib/session";
import type { QuestCard } from "@/lib/types";

export default function Home() {
  const { ready, toast, config, signInAs } = useSession();
  const router = useRouter();
  const [quests, setQuests] = useState<QuestCard[] | null>(null);
  const [starting, setStarting] = useState(false);

  const startTour = async () => {
    setStarting(true);
    try {
      const { id } = await api<{ id: string }>("/demo/tour", { method: "POST" });
      await signInAs("leo");
      router.push(`/q/${id}`);
    } catch (e) {
      toast(e instanceof Error ? e.message : "Couldn't start the demo.", "error");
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

  return (
    <>
      <section className="platform" aria-labelledby="hero-h">
        <div className="tactile" aria-hidden="true" />
        <div className="mx-auto flex max-w-page flex-col gap-10 px-4 pb-14 pt-10 sm:px-10">
          <div className="flex flex-wrap items-end justify-between gap-8">
            <div className="flex max-w-[640px] flex-col gap-5">
              <h1 id="hero-h" className="display text-[52px] sm:text-[76px]">Everyone pays in before you book.</h1>
              <p className="max-w-[52ch] text-[18px] leading-relaxed">
                Someone always rents the car or books the cabin, then spends a week asking everyone to pay them back. On
                Sidequest the group pays in first. Friends hold their spot with PayPal, everyone is charged when the quest locks,
                and once you&apos;ve booked you show the receipt and get paid back on the spot. Every extra person lowers
                everyone&apos;s share.
              </p>
              <div className="flex flex-wrap gap-3">
                <Link href="/new" className="btn btn-ink">Start a quest</Link>
                {config?.demo_mode && (
                  <button className="btn btn-ghost" onClick={startTour} disabled={starting}>
                    {starting ? "Setting up your quest" : "Take the 2-minute tour"}
                  </button>
                )}
              </div>
              {config?.demo_mode && (
                <p className="text-[14px]">Six steps on your own private quest. You play every person, so you don't need friends to try it.</p>
              )}
            </div>
            <Board text="NOW BOARDING" size="lg" label="Now boarding" />
          </div>

          <div id="departures" className="scroll-mt-6 overflow-hidden rounded-md border-2 border-ink bg-ink text-stock shadow-[0_10px_0_var(--ink)]">
            <div className="flex items-center justify-between px-5 py-3 text-[14px] font-semibold text-signal">
              <span>Departures</span>
              <span className="text-stock/70">Live</span>
            </div>
            <ul className="divide-y divide-white/10 border-t border-white/15 sm:hidden">
              {quests === null && <li className="px-5 py-5"><div className="h-6 w-2/3 rounded bg-white/10" /></li>}
              {upcoming.map((q) => (
                <li key={q.id}>
                  <Link href={`/join/${q.id}`} className="flex flex-col gap-2 px-4 py-4 text-stock no-underline">
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="text-[13px] text-stock/70">{dayShort(q.starts_at, q.tz)}, {clock(q.starts_at, q.tz)}</div>
                        <div className="text-[19px] font-bold leading-tight" style={{ fontStretch: "80%" }}>{q.title}</div>
                        <div className="text-[13px] text-stock/70">Hosted by {q.host.name}</div>
                      </div>
                      <div className="shrink-0 text-right">
                        <div className="tab text-[20px] font-extrabold" style={{ fontStretch: "72%" }}>
                          {q.status === "locked" ? money(q.share_cents) : money(q.hold_cents)}
                        </div>
                        <div className="text-[12px] text-stock/70">{q.status === "locked" ? "final split" : `down to ${money(q.lowest_cents)}`}</div>
                      </div>
                    </div>
                    <Board text={statusBoard(q.status, q.headcount, q.min_people, q.max_people)} length={12} size="sm" />
                  </Link>
                </li>
              ))}
            </ul>
            <div className="hidden overflow-x-auto sm:block">
              <table className="tab w-full min-w-[760px] border-collapse">
                <thead>
                  <tr className="border-y border-white/15 text-left text-[13px] text-stock/70">
                    <th className="px-5 py-2 font-medium">Leaves</th>
                    <th className="px-2 py-2 font-medium">Line</th>
                    <th className="px-3 py-2 font-medium">Quest</th>
                    <th className="px-3 py-2 font-medium">Status</th>
                    <th className="px-5 py-2 text-right font-medium">Fare</th>
                  </tr>
                </thead>
                <tbody>
                  {quests === null &&
                    [0, 1, 2].map((i) => (
                      <tr key={i} className="border-b border-white/10">
                        <td colSpan={5} className="px-5 py-5"><div className="h-6 w-2/3 rounded bg-white/10" /></td>
                      </tr>
                    ))}
                  {upcoming.map((q) => (
                    <tr key={q.id} className="group border-b border-white/10 last:border-0">
                      <td className="whitespace-nowrap px-5 py-4 align-middle">
                        <div className="text-[13px] text-stock/70">{dayShort(q.starts_at, q.tz)}</div>
                        <div className="text-[22px] font-extrabold text-signal" style={{ fontStretch: "72%" }}>{clock(q.starts_at, q.tz)}</div>
                      </td>
                      <td className="px-2 py-4 align-middle">
                        <span className="inline-grid h-10 w-10 place-items-center rounded-full bg-signal text-[17px] font-black text-ink" style={{ fontStretch: "62%" }}>
                          {q.line_code}
                        </span>
                      </td>
                      <td className="px-3 py-4 align-middle">
                        <Link href={`/join/${q.id}`} className="text-[19px] font-bold leading-tight text-stock no-underline group-hover:text-signal" style={{ fontStretch: "80%" }}>
                          {q.title}
                        </Link>
                        <div className="text-[13px] text-stock/70">{q.area}, hosted by {q.host.name}</div>
                      </td>
                      <td className="px-3 py-4 align-middle">
                        <Board text={statusBoard(q.status, q.headcount, q.min_people, q.max_people)} length={12} size="sm" />
                      </td>
                      <td className="whitespace-nowrap px-5 py-4 text-right align-middle">
                        <div className="text-[20px] font-extrabold" style={{ fontStretch: "72%" }}>
                          {q.status === "locked" ? money(q.share_cents) : money(q.hold_cents)}
                        </div>
                        <div className="text-[12px] text-stock/70">
                          {q.status === "locked" ? "final split" : `down to ${money(q.lowest_cents)}`}
                        </div>
                      </td>
                    </tr>
                  ))}
                  {quests !== null && upcoming.length === 0 && (
                    <tr>
                      <td colSpan={5} className="px-5 py-8 text-[16px]">
                        No departures yet. <Link href="/new" className="text-signal underline">Start the first quest</Link>.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </section>

      <main className="mx-auto flex max-w-page flex-col gap-16 px-4 pt-14 sm:px-10">
        <section aria-labelledby="how-h" className="flex flex-col gap-6">
          <h2 id="how-h" className="h2">How a quest works</h2>
          <ol className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {[
              { t: "Post what needs booking", d: "Describe the plan. The agent lists what has to be paid up front, like the car, the cabin or the groceries, and splits it honestly.", a: "Claude quest builder" },
              { t: "Friends hold their spot", d: "PayPal holds the most each person could pay. Nothing leaves their account, and more people means a smaller share.", a: "Orders v2, intent AUTHORIZE" },
              { t: "Lock and book", d: "The host locks and everyone pays the final split. Sidequest holds it, so the host books knowing every share is covered.", a: "Capture authorization" },
              { t: "Claim it back instantly", d: "Show the receipt and the host is paid back on the spot. Dropouts get refunds, extra costs become invoices, and Claude handles the admin.", a: "Payouts, Refunds, Invoicing" },
            ].map((s, i) => (
              <li key={s.t} className="panel flex flex-col gap-3 p-5">
                <span className="grid h-9 w-9 place-items-center rounded-full bg-ink font-black text-signal" style={{ fontStretch: "62%" }}>{i + 1}</span>
                <h3 className="h3">{s.t}</h3>
                <p className="text-[15px] leading-relaxed">{s.d}</p>
                <span className="mt-auto text-[12px] font-semibold text-money">{s.a}</span>
              </li>
            ))}
          </ol>
        </section>

        {arrived.length > 0 && (
          <section aria-labelledby="arrived-h" className="flex flex-col gap-4">
            <h2 id="arrived-h" className="h2">Recently arrived</h2>
            <div className="grid gap-4 md:grid-cols-2">
              {arrived.map((q) => (
                <Link key={q.id} href={`/q/${q.id}`} className="panel flex items-center gap-4 p-5 no-underline hover:bg-white">
                  <LineBullet code={q.line_code} size={44} />
                  <div className="min-w-0 flex-1">
                    <div className="font-bold">{q.title}</div>
                    <div className="tab text-[14px] text-muted">
                      {q.headcount} went, {money(q.share_cents)} each instead of {money(q.hold_cents)}
                    </div>
                  </div>
                  <span className="chip chip-paid tab">Host paid</span>
                </Link>
              ))}
            </div>
          </section>
        )}
      </main>
    </>
  );
}
