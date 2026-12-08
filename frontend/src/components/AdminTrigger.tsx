"use client";

import { useRef } from "react";
import { useSession } from "@/lib/session";

/**
 * The hidden admin toggle: five quick clicks (or taps) on the footer tagline.
 * Only does anything while the server has ADMIN_MODE on.
 */
export function AdminTrigger({ children }: { children: React.ReactNode }) {
  const { config, adminMode, enterAdminMode, exitAdminMode, toast } = useSession();
  const clicks = useRef<number[]>([]);

  const onClick = async () => {
    if (!config?.admin_mode_available) return;
    const now = Date.now();
    clicks.current = [...clicks.current.filter((t) => now - t < 1500), now];
    if (clicks.current.length < 5) return;
    clicks.current = [];
    if (adminMode) {
      exitAdminMode();
      toast("Admin mode is off.");
      return;
    }
    try {
      await enterAdminMode();
      toast("Admin mode is on. Switch people from the menu at the top right.");
    } catch (e) {
      toast(e instanceof Error ? e.message : "Couldn't turn on admin mode.", "error");
    }
  };

  return (
    <p className="select-none text-[16px] font-semibold text-ink" onClick={onClick}>
      {children}
    </p>
  );
}
