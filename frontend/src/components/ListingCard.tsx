import Link from "next/link";
import { clock, dayShort, money } from "@/lib/format";
import type { QuestCard } from "@/lib/types";
import { Avatar } from "./Avatar";
import { QuestCover } from "./QuestCover";

function statusText(q: QuestCard) {
  const need = Math.max(0, q.min_people - q.headcount);
  switch (q.status) {
    case "open":
      return need === 1 ? "1 more to go" : `${need} more to go`;
    case "on":
      return q.headcount >= q.max_people ? "Full, join standby" : "It's on";
    case "locked":
      return "Boarding closed";
    case "completed":
      return "Arrived";
    default:
      return "Cancelled";
  }
}

/** One quest in the grid: the ticket cover, then what, where, when and what it costs. */
export function ListingCard({ q }: { q: QuestCard }) {
  const done = q.status === "completed";
  const cancelled = q.status === "cancelled";
  const href = done || cancelled || q.status === "locked" ? `/q/${q.id}` : `/join/${q.id}`;
  const price = q.status === "locked" || done ? q.share_cents : q.hold_cents;
  return (
    <Link href={href} className="group flex flex-col gap-3 no-underline">
      <div className="flex aspect-[4/3] rounded-md border-2 border-ink shadow-[0_6px_0_var(--ink)] transition-transform duration-150 group-hover:-translate-y-[2px] group-active:translate-y-0">
        <QuestCover
          q={q}
          status={<span className="rounded-full border-2 border-current bg-stock/90 px-2.5 py-0.5 text-[12px] font-bold text-ink">{statusText(q)}</span>}
        />
      </div>
      <div className="flex flex-col gap-0.5 px-0.5">
        <div className="flex items-start justify-between gap-3">
          <h3 className="text-[17px] font-bold leading-snug group-hover:underline" style={{ fontStretch: "84%" }}>{q.title}</h3>
          <span className="flex shrink-0 pt-0.5">
            {q.faces.slice(0, 3).map((u, i) => (
              <span key={u.id} style={{ marginLeft: i === 0 ? 0 : -8 }}><Avatar user={u} size={28} /></span>
            ))}
          </span>
        </div>
        <p className="text-[14px] text-muted">{q.area}, hosted by {q.host.name}</p>
        <p className="tab text-[14px] text-muted">{dayShort(q.starts_at, q.tz)}, {clock(q.starts_at, q.tz)}</p>
        <p className="tab mt-1 text-[15px]">
          {cancelled ? (
            <><strong>{q.joined_count ?? 0} of {q.min_people}</strong> joined, each {money(q.hold_cents)} hold released</>
          ) : done ? (
            <><strong>{money(price)}</strong> each, {q.headcount} went</>
          ) : q.status === "locked" ? (
            <><strong>{money(price)}</strong> each, final split</>
          ) : (
            <><strong>Up to {money(price)}</strong>, {money(q.lowest_cents)} if it fills</>
          )}
        </p>
      </div>
    </Link>
  );
}
