"use client";

import React, { useSyncExternalStore } from "react";
import { useTheme } from "next-themes";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { Monitor, Moon, Sun } from "lucide-react";
import { cn } from "@/lib/cn";

const OPTIONS = [
  { key: "light", label: "Light", icon: Sun },
  { key: "dark", label: "Dark", icon: Moon },
  { key: "system", label: "System", icon: Monitor },
] as const;

const emptySubscribe = () => () => undefined;

export default function ThemeToggle() {
  const { theme, setTheme } = useTheme();
  const reduced = useReducedMotion();
  const mounted = useSyncExternalStore(
    emptySubscribe,
    () => true,
    () => false
  );

  const activeTheme = mounted ? theme || "system" : "system";

  return (
    <div
      role="group"
      aria-label="Theme preference"
      className="inline-flex items-center p-0.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)] theme-transition"
    >
      {OPTIONS.map(({ key, label, icon: Icon }) => {
        const active = activeTheme === key;
        return (
          <button
            key={key}
            type="button"
            onClick={() => setTheme(key)}
            aria-label={`Switch theme to ${label}`}
            aria-pressed={active}
            title={`${label} theme`}
            className={cn(
              "relative h-7 px-2 rounded-md text-[11px] font-medium inline-flex items-center gap-1 theme-transition cursor-pointer",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]",
              active
                ? "bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-sm"
                : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
            )}
          >
            <AnimatePresence mode="wait" initial={false}>
              <motion.span
                key={`${key}-${active ? "on" : "off"}`}
                initial={reduced ? { opacity: 1 } : { scale: 0.85, opacity: 0.6 }}
                animate={{ scale: 1, opacity: 1 }}
                transition={{ duration: reduced ? 0 : 0.15 }}
                className="inline-flex items-center"
              >
                <Icon className="w-3.5 h-3.5" />
              </motion.span>
            </AnimatePresence>
            <span className="hidden xl:inline">{label}</span>
          </button>
        );
      })}
    </div>
  );
}
