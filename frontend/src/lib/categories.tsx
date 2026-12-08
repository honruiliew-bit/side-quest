import type { QuestCard } from "./types";

export type CategoryId = "all" | "day" | "weekend" | "outdoors" | "snow" | "food" | "events";

export const CATEGORIES: { id: CategoryId; label: string }[] = [
  { id: "all", label: "All quests" },
  { id: "day", label: "Day trips" },
  { id: "weekend", label: "Weekends away" },
  { id: "outdoors", label: "Outdoors" },
  { id: "snow", label: "Snow" },
  { id: "food", label: "Food and drink" },
  { id: "events", label: "Events" },
];

const WORDS: Partial<Record<CategoryId, RegExp>> = {
  outdoors: /\b(hike|hiking|kayak|surf|beach|trail|walk|orchard|apple|camp|climb|paddle|bike|lake|park)\b/i,
  snow: /\b(ski|skiing|snow|snowboard|sled)\b/i,
  food: /\b(dinner|lunch|brunch|hotpot|food|cider|wine|tasting|thanksgiving|bbq|picnic|cook|feast)\b/i,
  events: /\b(hack|hackathon|concert|festival|game|games|show|conference|match|gig|party)\b/i,
};

function hours(q: QuestCard) {
  return q.ends_at ? (new Date(q.ends_at).getTime() - new Date(q.starts_at).getTime()) / 3600000 : 0;
}

/** Categories come from what the quest says it is, so hosts never have to pick one. */
export function categoriesOf(q: QuestCard): CategoryId[] {
  const text = `${q.title} ${q.area} ${q.to_label}`;
  const out: CategoryId[] = ["all"];
  if (hours(q) > 20) out.push("weekend");
  else if (q.from_label && q.to_label && q.from_label !== q.to_label) out.push("day");
  for (const [id, re] of Object.entries(WORDS) as [CategoryId, RegExp][]) if (re.test(text)) out.push(id);
  return out;
}

export function CategoryIcon({ id }: { id: CategoryId }) {
  const common = { width: 26, height: 26, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 1.8,
    strokeLinecap: "round" as const, strokeLinejoin: "round" as const, "aria-hidden": true };
  switch (id) {
    case "all":
      return <svg {...common}><circle cx="6" cy="6" r="2.5" /><circle cx="18" cy="6" r="2.5" /><circle cx="6" cy="18" r="2.5" /><circle cx="18" cy="18" r="2.5" /></svg>;
    case "day":
      return <svg {...common}><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" /></svg>;
    case "weekend":
      return <svg {...common}><path d="M3 20 12 4l9 16Z" /><path d="M12 20v-6" /></svg>;
    case "outdoors":
      return <svg {...common}><path d="m2 20 7-11 4 6 3-4 6 9Z" /><circle cx="17" cy="5" r="2" /></svg>;
    case "snow":
      return <svg {...common}><path d="M12 2v20M4 7l16 10M20 7 4 17M9 3.5 12 6l3-2.5M9 20.5 12 18l3 2.5" /></svg>;
    case "food":
      return <svg {...common}><path d="M3 11h18a9 9 0 0 1-18 0Z" /><path d="M8 7c0-1.5 1-1.5 1-3M12 7c0-1.5 1-1.5 1-3M16 7c0-1.5 1-1.5 1-3" /></svg>;
    case "events":
      return <svg {...common}><path d="M3 8a2 2 0 0 0 0 4v6h18v-6a2 2 0 0 0 0-4V6H3Z" /><path d="M14 6v12" strokeDasharray="2 2" /></svg>;
  }
}
