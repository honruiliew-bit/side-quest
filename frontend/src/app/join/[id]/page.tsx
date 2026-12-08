"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { Avatar } from "@/components/Avatar";
import { Board } from "@/components/Board";
import { QuestCover } from "@/components/QuestCover";
import { HoldButton } from "@/components/HoldButton";
import { api, ApiError } from "@/lib/api";
import { clock, dayLong, deadline, money, relative } from "@/lib/format";
import { useSession } from "@/lib/session";
import type { QuestDetail } from "@/lib/types";

/** The invite. What someone sees before they join: enough to decide, nothing they have to work out. */
export default function JoinPage({ params }: { params: { id: string } }) {
  const { ready, user } = useSession();
  const router = useRouter();
  const [q, setQ] = useState<QuestDetail | null>(null);
  const [missing, setMissing] = useState(false);

  const load = useCallback(async () => {
    try {
      setQ(await api<QuestDetail>(`/quests/${params.id}`));
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) setMissing(true);
    }
  }, [params.id]);

  useEffect(() => {
    if (ready) load();
  }, [ready, user?.id, load]);

  useEffect(() => {
    if (!ready) return;
    const t = window.setInterval(() => document.visibilityState === "visible" && load(), 5000);
    return () => window.clearInterval(t);
  }, [ready, load]);

  useEffect(() => {
    if (q) document.title = `Join: ${q.title} | Sidequest`;
  }, [q]);

  if (missing) {
    return (
      <main className="mx-auto max-w-page px-4 py-20 sm:px-10">
        <h1 className="display text-[48px]">This invite has expired.</h1>
        <p className="mt-4 text-[17px]">The quest may have been removed.</p>
        <Link href="/" className="btn btn-ink mt-6">See all departures</Link>
      </main>
    );
  }
  if (!q) return <div className="platform h-[520px]" aria-busy="true"><div className="tactile" /></div>;

  const mine = q.viewer.membership && ["held", "standby", "charged"].includes(q.viewer.membership.status);
  const joinable = (q.status === "open" || q.status === "on") && new Date(q.join_by).getTime() > Date.now();
  const need = Math.max(0, q.min_people - q.headcount);
  const lowest = q.price_table[q.price_table.length - 1]?.cents ?? q.lowest_cents;
  const hours = q.ends_at ? Math.round((new Date(q.ends_at).getTime() - new Date(q.starts_at).getTime()) / 3600000) : null;
  const covered = q.cost_lines;
  const sameDay = !q.ends_at || dayLong(q.ends_at, q.tz) === dayLong(q.starts_at, q.tz);
  // "Dinner in the Village, pay your own" is listed as "Dinner in the Village"; a bare "Pay your own" uses the stop's title.
  const payOwn = q.itinerary
    .filter((s) => /pay your own/i.test(s.detail))
    .map((s) => s.detail.replace(/[,.;]?\s*pay your own\.?/i, "").trim() || s.title);
  const people = q.seats.flatMap((s) => (s.member ? [s.member] : []));
  const empty = Math.max(0, q.min_people - people.length);
  const done = () => router.push(`/q/${q.id}`);

  const board =
    q.status === "open" ? (need === 1 ? "1 SEAT TO GO" : `${need} SEATS TO GO`)
      : q.status === "on" ? (q.headcount >= q.max_people ? "FULL" : "IT'S ON")
        : q.status === "locked" ? "BOARDING CLOSED" : q.status === "completed" ? "ARRIVED" : "CANCELLED";

  const price = q.status === "locked" || q.status === "completed" ? q.share_cents : q.hold_cents;

  return (
    <>
      <main className="mx-auto flex max-w-page flex-col gap-8 px-4 pb-32 pt-8 sm:px-10">
        <header className="flex flex-col gap-3">
          <h1 id="join-title" className="display max-w-[22ch] text-[40px] sm:text-[60px]">{q.title}</h1>
          <p className="tab text-[16px] font-semibold">
            {q.area}. {dayLong(q.starts_at, q.tz)}, {clock(q.starts_at, q.tz)}
            {q.ends_at
              ? sameDay
                ? ` to ${clock(q.ends_at, q.tz)}${hours ? `, about ${hours} hours` : ""}`
                : ` to ${dayLong(q.ends_at, q.tz)}, ${clock(q.ends_at, q.tz)}`
              : ""}.
          </p>
        </header>

        <div className="aspect-[4/3] overflow-hidden rounded-md border-2 border-ink shadow-[0_8px_0_var(--ink)] sm:aspect-[16/5] lg:aspect-[7/2]">
          <QuestCover q={q} size="wide" status={<Board text={board} length={15} size="sm" label={`Status: ${board.toLowerCase()}`} />} />
        </div>

        <div className="grid gap-12 lg:grid-cols-[minmax(0,1fr)_380px]">
          <div className="flex min-w-0 flex-col">
            <section className="flex items-center gap-4 border-b border-rule pb-6" aria-label="Host">
              <Avatar user={q.host} size={52} />
              <div>
                <h2 className="text-[19px] font-bold">Hosted by {q.host.name}</h2>
                <p className="text-[14px] text-muted">
                  {q.host_stats.completed > 0
                    ? `${q.host_stats.completed} completed ${q.host_stats.completed === 1 ? "quest" : "quests"}, ${q.host_stats.travelers} people taken`
                    : "First quest as a host"}
                </p>
              </div>
            </section>

            <ul className="flex flex-col gap-5 border-b border-rule py-6" aria-label="How your money is handled">
              {[
                { t: "A hold, not a charge", d: `PayPal sets aside up to ${money(q.hold_cents)} when you join. Nothing leaves your account until the quest locks.` },
                { t: "More people, smaller share", d: `You pay the final split for the real group, never more than ${money(q.hold_cents)}. Sidequest holds it and pays ${q.host.name} back once they show what they booked.` },
                { t: "No trip, no charge", d: `If ${q.min_people} people don't commit by ${deadline(q.join_by, q.tz)}, every hold is released.` },
              ].map((h) => (
                <li key={h.t} className="flex gap-4">
                  <span aria-hidden="true" className="mt-1 block h-4 w-4 shrink-0 rounded-full border-[3px] border-ink bg-signal" />
                  <div>
                    <h3 className="text-[16px] font-bold">{h.t}</h3>
                    <p className="text-[15px] text-muted">{h.d}</p>
                  </div>
                </li>
              ))}
            </ul>

            <section className="flex flex-col gap-4 border-b border-rule py-8" aria-labelledby="about-h">
              <h2 id="about-h" className="h2">About this quest</h2>
              <p className="max-w-[62ch] text-[17px] leading-relaxed">{q.summary}</p>
              <p className="text-[15px]"><span className="font-bold">Meet at</span> <span className="text-muted">{q.meet_point}</span></p>
            </section>

            <section className="flex flex-col gap-4 border-b border-rule py-8" aria-labelledby="who-h">
              <h2 id="who-h" className="h2">Who&apos;s going</h2>
              <div className="flex flex-wrap items-center">
                {people.map((m, i) => (
                  <span key={m.id} style={{ marginLeft: i === 0 ? 0 : -8 }}><Avatar user={m.user} size={44} /></span>
                ))}
                {Array.from({ length: empty }).map((_, i) => (
                  <span key={`e${i}`} aria-hidden="true" className="inline-block h-[44px] w-[44px] rounded-full border-2 border-dashed border-dash bg-stock" style={{ marginLeft: -8 }} />
                ))}
              </div>
              <p className="text-[16px]">
                {q.status === "open"
                  ? <><strong>{q.headcount} in, {need} more needed</strong> by {deadline(q.join_by, q.tz)} ({relative(q.join_by)}).</>
                  : q.status === "on"
                    ? <><strong>It&apos;s happening.</strong> {q.headcount} going, room for {q.max_people - q.headcount} more until {deadline(q.join_by, q.tz)}.</>
                    : <>{q.headcount} people went.</>}
              </p>
            </section>

            <section aria-labelledby="day-h" className="flex flex-col gap-6 border-b border-rule py-8">
              <h2 id="day-h" className="h2">The plan</h2>
              <ol className="relative flex flex-col gap-6">
                <span aria-hidden="true" className="absolute bottom-2 left-[10px] top-2 w-[3px] bg-ink" />
                {q.itinerary.map((s, i) => (
                  <li key={i} className="relative flex gap-4 pl-9">
                    <span aria-hidden="true" className="absolute left-[2px] top-[3px] h-5 w-5 rounded-full border-[3px] border-ink bg-signal" />
                    <div>
                      <div className="tab text-[14px] font-bold">{s.time}</div>
                      <div className="text-[17px] font-bold">{s.title}</div>
                      <div className="text-[14px] text-muted">{s.detail}</div>
                      {s.note && <div className="text-[13px]">{s.note}</div>}
                    </div>
                  </li>
                ))}
              </ol>
            </section>

            <section aria-labelledby="cov-h" className="flex flex-col gap-3 border-b border-rule py-8">
              <h2 id="cov-h" className="h2">Covered by your share</h2>
              <ul className="tab flex flex-col text-[16px]">
                {covered.map((c) => (
                  <li key={c.label} className="flex items-start justify-between gap-4 border-b border-rule py-3">
                    <span>{c.label}</span>
                    <span className="text-right">
                      <span className="block font-semibold">
                        {c.split === "shared" ? `${money(Math.ceil(c.cents / q.min_people))} each` : `${money(c.cents)} each`}
                      </span>
                      <span className="block text-[13px] text-muted">
                        {c.split === "shared"
                          ? `${money(c.cents)} split by the group, ${money(Math.ceil(c.cents / q.max_people))} if full`
                          : "same for everyone"}
                      </span>
                    </span>
                  </li>
                ))}
                <li className="flex items-start justify-between gap-4 pt-3">
                  <span className="font-bold">Your share</span>
                  <span className="text-right">
                    <span className="block font-bold text-money">Up to {money(q.hold_cents)}</span>
                    <span className="block text-[13px] text-muted">{money(lowest)} if all {q.max_people} seats fill</span>
                  </span>
                </li>
              </ul>
              <p className="pt-2 text-[15px]">
                <span className="font-bold">You pay for yourself: </span>
                <span className="text-muted">{payOwn.length ? payOwn.join(", ") : "nothing else. Everything on the plan is in your share."}</span>
              </p>
            </section>

            <section aria-labelledby="know-h" className="flex flex-col gap-4 py-8">
              <h2 id="know-h" className="h2">Good to know</h2>
              <dl className="grid gap-x-10 gap-y-5 text-[16px] md:grid-cols-2">
                <div><dt className="font-bold">Join by</dt><dd className="text-muted">{deadline(q.join_by, q.tz)}. The quest locks then, or earlier if the host locks it.</dd></div>
                <div><dt className="font-bold">Group size</dt><dd className="text-muted">Runs with {q.min_people}, room for {q.max_people}. Extra people join standby.</dd></div>
                <div className="md:col-span-2"><dt className="font-bold">If you can&apos;t make it</dt><dd className="text-muted">Leave any time before it locks and your hold is released. After that, someone on standby can take your spot and you&apos;re refunded.</dd></div>
              </dl>
            </section>
          </div>

          <aside id="hold" className="scroll-mt-24 lg:sticky lg:top-6 lg:self-start" aria-label="Hold your spot">
            <div className="ticket flex flex-col gap-4 p-6">
              <div>
                <div className="label">{q.status === "locked" || q.status === "completed" ? "Everyone paid" : "Up to"}</div>
                <div className="tab text-[52px] font-extrabold leading-none text-money condensed">{money(price)}</div>
                <div className="label mt-1">per person</div>
              </div>
              {joinable && (
                <p className="text-[15px] leading-relaxed">
                  {q.status === "on" && q.share_cents < q.hold_cents ? <>Right now it&apos;s <strong>{money(q.share_cents)}</strong> each. </> : null}
                  Drops to <strong>{money(lowest)}</strong> if all {q.max_people} seats fill.
                </p>
              )}
              <div className="border-t-2 border-dashed border-ink pt-4">
                {mine ? (
                  <div className="flex flex-col gap-3">
                    <h2 className="h3">You&apos;re on this quest</h2>
                    <p className="text-[15px]">Your hold is in place. See the plan, the split and the group chat.</p>
                    <Link href={`/q/${q.id}`} className="btn btn-ink">Open the quest</Link>
                  </div>
                ) : joinable ? (
                  <div className="flex flex-col gap-3">
                    <HoldButton q={q} onDone={done} />
                    <p className="text-center text-[13px] text-muted">You won&apos;t be charged unless the quest runs.</p>
                  </div>
                ) : (
                  <div className="flex flex-col gap-3">
                    <h2 className="h3">{q.status === "locked" ? "Boarding is closed" : q.status === "completed" ? "This trip already happened" : "This quest didn't run"}</h2>
                    <Link href="/" className="btn btn-ink">Find another quest</Link>
                  </div>
                )}
              </div>
              <Link href={`/q/${q.id}`} className="text-center text-[14px] font-semibold underline">See the full breakdown</Link>
            </div>
          </aside>
        </div>
      </main>

      {joinable && !mine && (
        <div className="join-cta fixed inset-x-0 bottom-0 z-30 border-t-2 border-ink bg-stock px-4 py-3 md:hidden">
          <div className="flex items-center justify-between gap-3">
            <div>
              <div className="label">Up to</div>
              <div className="tab text-[24px] font-extrabold leading-none text-money" style={{ fontStretch: "62%" }}>{money(q.hold_cents)}</div>
            </div>
            <a href="#hold" className="btn btn-money">Hold my spot</a>
          </div>
        </div>
      )}
    </>
  );
}
