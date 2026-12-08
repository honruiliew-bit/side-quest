import { LineBullet } from "./Avatar";
import { Board } from "./Board";

type CoverQuest = {
  line_code: string;
  status: string;
  starts_at: string;
  tz: string;
  from_label: string;
  to_label: string;
  area: string;
};

function boardDate(iso: string, tz: string) {
  const f = (o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat("en-US", { timeZone: tz, ...o }).format(new Date(iso));
  return `${f({ weekday: "short" })} ${f({ month: "short" })} ${f({ day: "numeric" })}`.toUpperCase();
}

/**
 * Quests have no photos, so every cover is a departure ticket: the line, the date on a split-flap
 * board and the route. Yellow while people can still board, ink once boarding has closed.
 */
export function QuestCover({ q, size = "card", status }: { q: CoverQuest; size?: "card" | "wide"; status?: React.ReactNode }) {
  const boarding = q.status === "open" || q.status === "on";
  const from = q.from_label;
  const dest = q.to_label || q.area;
  const wide = size === "wide";
  return (
    <div
      className={`relative flex h-full w-full flex-col justify-between overflow-hidden ${wide ? "p-6 sm:p-8" : "p-4"} ${
        boarding ? "bg-signal text-ink" : "bg-board text-stock"
      }`}
    >
      <div aria-hidden="true" className="tactile absolute inset-x-0 top-0" style={boarding ? undefined : { opacity: 0.25, filter: "invert(1)" }} />
      <div className="relative flex items-start justify-between gap-3 pt-2">
        <LineBullet code={q.line_code} size={wide ? 56 : 40} />
        {status}
      </div>
      <div className="relative flex min-w-0 flex-col gap-3">
        <div
          className={`display line-clamp-2 ${wide ? "text-[44px] sm:text-[72px]" : "text-[42px]"}`}
          title={dest}
        >
          {dest}
        </div>
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          <Board text={boardDate(q.starts_at, q.tz)} size="sm" label={boardDate(q.starts_at, q.tz)} />
          {from && from !== dest && (
            <span className={`flex min-w-0 items-center gap-2 font-semibold ${wide ? "text-[16px]" : "text-[13px]"}`}>
              <span aria-hidden="true" className="inline-block h-[9px] w-[9px] shrink-0 rounded-full border-2 border-current" />
              <span className="truncate">from {from}</span>
            </span>
          )}
        </div>
      </div>
    </div>
  );
}
