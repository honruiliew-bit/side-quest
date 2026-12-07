"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { clock, dayShort, deadline, money, statusBoard } from "@/lib/format";
import { useSession } from "@/lib/session";
import type { QuestDetail } from "@/lib/types";
import { LineBullet } from "./Avatar";
import { Board } from "./Board";
import { ConfirmDialog, type ConfirmRequest } from "./ConfirmDialog";
import { CaseThread } from "./CaseThread";
import { HoldButton } from "./HoldButton";

const STAMP: Record<string, string | null> = { open: null, on: "It's on", locked: "Charged", completed: "Arrived", cancelled: "Cancelled" };

export function QuestHero({ q, onChange }: { q: QuestDetail; onChange: (q: QuestDetail) => void }) {
  const stamp = STAMP[q.status];
  return (
    <section className="platform" aria-labelledby="quest-title">
      <div className="tactile" aria-hidden="true" />
      <div className="mx-auto flex max-w-page flex-col gap-6 px-4 pb-12 pt-8 sm:px-10">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <LineBullet code={q.line_code} size={44} />
            <span className="text-[17px] font-semibold">
              {q.area} line, {dayShort(q.starts_at, q.tz)} departure
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <ShareInvite id={q.id} />
            <Board text={statusBoard(q.status, q.headcount, q.min_people, q.max_people)} length={12} label={`Status: ${q.status}, ${q.headcount} going`} />
          </div>
        </div>

        <div className="ticket relative flex flex-wrap">
          <div className="perf-r flex flex-[1_1_200px] flex-col justify-between gap-5 p-6 sm:p-7">
            <div className="label">Quest no.</div>
            <div className="tab text-[44px] font-extrabold leading-none condensed">{q.code}</div>
            <div className="flex flex-col gap-1 text-[15px]">
              <span><strong>From</strong> {q.from_label || "Meet point"}</span>
              <span><strong>To</strong> {q.to_label || q.area}</span>
            </div>
          </div>

          <div className="flex min-w-0 flex-[999_1_420px] flex-col gap-5 p-6 sm:px-8 sm:py-7">
            <h1 id="quest-title" className="display max-w-[16ch] text-[44px] sm:text-[60px]">{q.title}</h1>
            <dl className="flex flex-wrap gap-x-8 gap-y-3 text-[16px]">
              <Fact k="Date" v={dayShort(q.starts_at, q.tz)} />
              <Fact k="Leaves" v={clock(q.starts_at, q.tz)} />
              {q.ends_at && <Fact k="Back by" v={clock(q.ends_at, q.tz)} />}
              <Fact k="Hosted by" v={q.host.name} />
              <Fact k="Join by" v={deadline(q.join_by, q.tz)} />
            </dl>
          </div>

          <div className="perf-l flex flex-[1_1_290px] flex-col gap-3 p-6 sm:p-7">
            <Fare q={q} onChange={onChange} />
          </div>

          {stamp && (
            <div className="absolute right-4 top-4 sm:right-[310px] sm:top-5" aria-hidden="true">
              <div key={q.status} className="stamp" style={q.status === "cancelled" ? { borderColor: "var(--muted)", color: "var(--muted)" } : undefined}>
                {stamp}
              </div>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}

function Fact({ k, v }: { k: string; v: string }) {
  return (
    <div>
      <dt className="label">{k}</dt>
      <dd className="tab font-semibold">{v}</dd>
    </div>
  );
}

function Fare({ q, onChange }: { q: QuestDetail; onChange: (q: QuestDetail) => void }) {
  const { toast } = useSession();
  const [busy, setBusy] = useState<string | null>(null);
  const [ask, setAsk] = useState<(ConfirmRequest & { run: () => void }) | null>(null);
  const mine = q.viewer.membership;
  const isHost = q.viewer.role === "host";
  const lowest = q.price_table[q.price_table.length - 1]?.cents ?? q.lowest_cents;

  const act = (key: string, path: string, done: string, confirm?: ConfirmRequest) => {
    if (confirm) {
      setAsk({ ...confirm, run: () => run(key, path, done) });
      return;
    }
    run(key, path, done);
  };

  const run = async (key: string, path: string, done: string) => {
    setAsk(null);
    setBusy(key);
    try {
      const res = await api<QuestDetail | { quest: QuestDetail; result: { done: boolean } }>(path, { method: "POST" });
      const detail = "quest" in res ? res.quest : res;
      onChange(detail);
      if ("result" in res && !res.result.done) toast("The quest is locked, so your host has to approve a refund.");
      else if (done) toast(done);
    } catch (e) {
      toast(e instanceof Error ? e.message : "That didn't work.", "error");
    } finally {
      setBusy(null);
    }
  };

  let label = "Most you'll pay";
  let amount = q.hold_cents;
  let note = `Drops to ${money(lowest)} if ${q.max_people} people join.${q.hold_fee_cents ? ` Includes a ${money(q.hold_fee_cents)} booking fee.` : ""}`;
  if (q.status === "on") {
    label = "Your share now";
    amount = q.share_cents;
    note = q.headcount >= q.max_people ? "Every seat is taken. This is the lowest it gets." : `Drops to ${money(lowest)} if the quest fills.`;
  }
  if (q.status === "locked" || q.status === "completed") {
    label = mine?.status === "charged" ? "You paid" : "Everyone paid";
    amount = mine?.charged_cents || q.share_cents;
    note = amount < q.hold_cents
      ? `Final split for ${q.headcount} people. Held ${money(q.hold_cents)}, saved ${money(q.hold_cents - amount)}.`
      : `Final split for ${q.headcount} people.`;
  }
  if (q.status === "cancelled") {
    label = "Charged";
    amount = 0;
    note = "This quest didn't run. Every hold was released, so nobody paid anything.";
  }

  // One line on what happens next, for whoever is looking.
  let nextStep = "PayPal holds your fare. Nothing is charged unless the quest runs.";
  if (q.status === "on") {
    nextStep = isHost
      ? "Lock when you're ready, or by the join deadline. Each hold is charged at the split for everyone who's in."
      : `It's running. When ${q.host.name} locks it, PayPal charges the final split, never more than ${money(q.hold_cents)}.`;
  }
  if (q.status === "locked") nextStep = isHost
    ? "Everyone has paid in. Book what you need, add the receipt, and claim it back straight away."
    : `Everyone was charged once, at the final split. Sidequest holds it and pays ${q.host.name} back for what they book.`;
  if (q.status === "completed" || q.status === "cancelled") nextStep = "";

  const joinable = (q.status === "open" || q.status === "on") && new Date(q.join_by).getTime() > Date.now();
  const activeMine = mine && ["held", "standby", "charged"].includes(mine.status) ? mine : null;

  return (
    <>
      <div id="hold-spot" className="scroll-mt-24">
        <div className="label">{label}</div>
        <div className="tab text-[60px] font-extrabold leading-none text-money condensed sm:text-[64px]">{money(amount)}</div>
        <p className="mt-2 text-[14px] text-muted">{note}</p>
      </div>

      {activeMine?.status === "held" && (
        <MineLine chip="chip-held" text={`Seat ${activeMine.seat}. ${money(activeMine.hold_cents)} held by PayPal.`} />
      )}
      {activeMine?.status === "standby" && (() => {
        const offer = q.proposals.find((p) => p.status === "offered" && p.result?.awaiting === activeMine.id);
        return offer ? (
          <SeatOffer offerId={offer.id} cents={offer.result?.cents ?? q.share_cents} hold={activeMine.hold_cents} onChange={onChange} />
        ) : (
          <MineLine chip="chip-held" text={`On standby. ${money(activeMine.hold_cents)} held. You move up if a seat opens.`} />
        );
      })()}
      {activeMine?.status === "charged" && (
        <MineLine chip="chip-paid" text={`Seat ${activeMine.seat ?? ""}. Charged ${money(activeMine.charged_cents)}.`} />
      )}

      {joinable && !activeMine && <HoldButton q={q} onDone={onChange} />}

      {isHost && q.status === "on" && (
        <button className="btn btn-ink-signal w-full" disabled={!!busy} onClick={() => act("lock", `/quests/${q.id}/lock`, "", {
          title: "Lock the quest and charge everyone?",
          body: `PayPal charges each of the ${q.headcount} people ${money(q.share_cents)}. Everyone approved up to ${money(q.hold_cents)}, so nobody pays more than they agreed to. Standby holds stay in place until the trip.`,
          action: `Charge ${q.headcount} × ${money(q.share_cents)}`,
        })}>
          {busy === "lock" ? "Charging" : "Lock and charge everyone"}
        </button>
      )}
      {isHost && q.status === "open" && (
        <p className="rounded border-2 border-dashed border-ink/40 p-3 text-[14px]">
          You can lock and charge once {q.min_people} people hold a spot. If it doesn&apos;t fill by the deadline, every hold is
          released and nobody pays.
        </p>
      )}
      {isHost && (q.status === "open" || q.status === "on") && (
        <button className="self-start text-[13px] font-semibold text-muted underline hover:text-stamp" disabled={!!busy}
          onClick={() => act("cancel", `/quests/${q.id}/cancel`, "Quest cancelled. Every hold was released.", {
            title: "Cancel this quest?",
            body: `PayPal releases all ${q.headcount + q.standby_count} holds right away. Nobody is charged, and the quest can't be reopened.`,
            action: "Cancel and release every hold",
            tone: "danger",
          })}>
          {busy === "cancel" ? "Cancelling" : "Cancel this quest"}
        </button>
      )}
      {q.status === "locked" && <PayoutStatus q={q} onChange={onChange} />}
      {q.status !== "locked" && q.cases.filter((c) => c.status === "open" && (c.my_role === "host" || c.my_role === "reporter")).map((c) => (
        <div key={c.id} className="flex flex-col gap-2 rounded border-2 border-ink bg-white p-3 text-[14px]">
          <div className="font-bold text-stamp">Sidequest is reviewing {c.source === "paypal" ? "a PayPal dispute" : "a report"}</div>
          <p><strong>{c.reporter?.name}:</strong> {c.reason}</p>
          <CaseThread c={c} q={q} onChange={onChange} />
        </div>
      ))}

      {activeMine && (activeMine.status === "held" || activeMine.status === "standby") && (
        <button className="btn btn-ghost btn-sm w-full" disabled={!!busy} onClick={() => act("leave", `/quests/${q.id}/leave`, "You left. Your hold was released.", {
          title: "Leave this quest?",
          body: `PayPal releases your ${money(activeMine.hold_cents)} hold right away. You won't be charged anything.`,
          action: "Leave and release",
          tone: "danger",
        })}>
          {busy === "leave" ? "Releasing" : "Leave and release my hold"}
        </button>
      )}

      <p className="mt-auto text-[13px] text-muted">{nextStep}</p>
      {ask && <ConfirmDialog req={ask} onConfirm={ask.run} onCancel={() => setAsk(null)} />}
    </>
  );
}

/** A seat opened after the quest was charged. Nothing is captured until the person on standby agrees. */
function SeatOffer({ offerId, cents, hold, onChange }: {
  offerId: string; cents: number; hold: number; onChange: (q: QuestDetail) => void;
}) {
  const { toast } = useSession();
  const [busy, setBusy] = useState<"yes" | "no" | null>(null);
  const answer = async (accept: boolean) => {
    setBusy(accept ? "yes" : "no");
    try {
      onChange(await api<QuestDetail>(`/proposals/${offerId}/seat`, { method: "POST", json: { accept } }));
      toast(accept ? `You're in. PayPal charged ${money(cents)} from your hold.` : "No problem. Your hold was released.", accept ? "money" : "info");
    } catch (e) {
      toast(e instanceof Error ? e.message : "That didn't work.", "error");
    } finally {
      setBusy(null);
    }
  };
  return (
    <div className="flex flex-col gap-3 rounded border-2 border-money bg-white p-4" role="region" aria-label="Seat offer">
      <div className="text-[16px] font-bold">A seat opened for you</div>
      <p className="text-[14px] leading-snug">
        Someone dropped out. Take the seat for <strong>{money(cents)}</strong>, charged from your {money(hold)} hold.
        Nothing is charged unless you confirm.
      </p>
      <div className="flex flex-wrap gap-2">
        <button className="btn btn-money btn-sm" disabled={!!busy} onClick={() => answer(true)}>
          {busy === "yes" ? "Charging on PayPal..." : `Confirm and pay ${money(cents)}`}
        </button>
        <button className="btn btn-ghost btn-sm" disabled={!!busy} onClick={() => answer(false)}>No thanks</button>
      </div>
      <p className="text-[12px] text-muted">If you don&apos;t answer within 12 hours, your hold is released.</p>
    </div>
  );
}

function MineLine({ chip, text }: { chip: string; text: string }) {
  return (
    <div className="flex items-start gap-2 rounded border-2 border-money bg-white p-3 text-[14px]">
      <span className={`chip ${chip}`}>You</span>
      <span>{text}</span>
    </div>
  );
}

function ShareInvite({ id }: { id: string }) {
  const { toast } = useSession();
  return (
    <button
      type="button"
      className="btn btn-ghost btn-sm"
      onClick={async () => {
        const url = `${window.location.origin}/join/${id}`;
        try {
          await navigator.clipboard.writeText(url);
          toast("Invite link copied.");
        } catch {
          window.open(url, "_blank");
        }
      }}
    >
      Copy invite link
    </button>
  );
}

function PayoutStatus({ q, onChange }: { q: QuestDetail; onChange: (q: QuestDetail) => void }) {
  const { toast } = useSession();
  const [reporting, setReporting] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const isHost = q.viewer.role === "host";
  const paid = q.viewer.membership?.status === "charged";
  const due = new Date(q.payout.due_at);
  const isDue = due.getTime() <= Date.now();
  const when = `${due.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: q.tz })}, ${clock(q.payout.due_at, q.tz)}`;
  const open = (q.cases ?? []).filter((c) => c.status === "open");
  const mineOpen = open.find((c) => c.mine);
  const claim = q.payout.claim;
  const paidBack = q.money.paid_out_cents;

  const post = async (path: string, json: unknown, done: string) => {
    setBusy(true);
    try {
      onChange(await api<QuestDetail>(path, { method: "POST", json }));
      toast(done);
      setReporting(false);
      setReason("");
    } catch (e) {
      toast(e instanceof Error ? e.message : "That didn't work.", "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-2 rounded border-2 border-ink bg-white p-3 text-[14px]">
      {open.length > 0 ? (
        <>
          <div className="font-bold text-stamp">Payout paused for review</div>
          {open.map((c) => (
            <div key={c.id} className="flex flex-col gap-2">
              <p><strong>{c.source === "paypal" ? `PayPal dispute from ${c.reporter?.name ?? "a member"}` : c.reporter?.name}:</strong> {c.reason}</p>
              {c.host_response && c.messages.length === 0 && <p className="border-l-4 border-rule pl-2"><strong>{q.host.name}:</strong> {c.host_response}</p>}
              <CaseThread c={c} q={q} onChange={onChange} />
              {c.mine && (
                <button className="self-start text-[13px] font-semibold underline" disabled={busy}
                  onClick={() => post(`/cases/${c.id}/withdraw`, {}, "Report withdrawn. The payout is back on schedule.")}>
                  Withdraw my report
                </button>
              )}
            </div>
          ))}
          <p className="text-[13px] text-muted">
            A Sidequest admin reads both sides, the chat and the receipts, then releases the payout or refunds people through PayPal.
            {isHost ? " Hosts can reply but can't close a report." : ""}
          </p>
          {q.viewer.is_admin && <a href="/admin#cases" className="btn btn-ink btn-sm self-start">Decide in Admin</a>}
        </>
      ) : (
        <>
          <div className="font-bold">{isHost ? "Your payout" : `${q.host.name}'s payout`}</div>
          {paidBack > 0 && (
            <p>{isHost ? "You were" : `${q.host.name} was`} paid back {money(paidBack)} for what {isHost ? "you" : "they"} booked, against a receipt.</p>
          )}
          {isHost && claim && claim.cents > 0 && (
            <div className="flex flex-col gap-2 rounded border-2 border-money p-3">
              <p><strong>{money(claim.cents)} ready to claim.</strong> Your receipts prove you paid it. It goes to your PayPal now.</p>
              <button className="btn btn-money btn-sm self-start" disabled={busy}
                onClick={() => post(`/quests/${q.id}/claim`, {}, `Paid back ${money(claim.cents)} through PayPal Payouts.`)}>
                Claim {money(claim.cents)} back
              </button>
            </div>
          )}
          {isHost && claim && claim.cents === 0 && paidBack === 0 && (
            <p>
              Paid for the van or the cabin? Add the receipt under Receipts and claim it back straight away.
              {claim.waiting > 0 ? ` ${claim.waiting} receipt${claim.waiting === 1 ? "" : "s"} couldn't be checked, so ${claim.waiting === 1 ? "it waits" : "they wait"} for the payout after the trip.` : ""}
            </p>
          )}
          <p>
            {isDue
              ? q.payout.blocker ?? "Ready to release."
              : `${paidBack > 0 ? "The rest releases" : "Releases"} on its own ${when}, ${q.payout.hold_hours} hours after the trip, unless someone reports a problem.`}
          </p>
          {isHost && isDue && !q.payout.blocker && (
            <button className="btn btn-money btn-sm" disabled={busy}
              onClick={() => post(`/quests/${q.id}/complete`, {}, "Payout sent through PayPal Payouts.")}>
              Release my payout
            </button>
          )}
        </>
      )}
      {paid && !isHost && !mineOpen && !reporting && (
        <button className="self-start text-[13px] font-semibold underline" onClick={() => setReporting(true)}>
          Something went wrong? Report a problem
        </button>
      )}
      {reporting && (
        <form className="flex flex-col gap-2" onSubmit={(e) => { e.preventDefault(); post(`/quests/${q.id}/problem`, { reason }, "Reported. A Sidequest admin will review it."); }}>
          <label htmlFor="problem" className="text-[13px] font-semibold">What happened?</label>
          <textarea id="problem" className="field" rows={2} value={reason} onChange={(e) => setReason(e.target.value)}
            placeholder="The van never showed up" minLength={3} required />
          <p className="text-[12px] text-muted">This pauses the host&apos;s payout. A Sidequest admin decides, not the host.</p>
          <div className="flex gap-2">
            <button className="btn btn-ink btn-sm" disabled={busy} type="submit">Send to Sidequest</button>
            <button className="btn btn-ghost btn-sm" type="button" onClick={() => setReporting(false)}>Cancel</button>
          </div>
        </form>
      )}
    </div>
  );
}
