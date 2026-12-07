"use client";

import React, { Suspense } from "react";
import { ThemeProvider } from "next-themes";
import { ToastProvider } from "@/components/ui";
import AppShell from "@/components/AppShell";

export default function Providers({ children }: { children: React.ReactNode }) {
  return (
    <ThemeProvider
      attribute="class"
      defaultTheme="system"
      enableSystem
      storageKey="codegenguard-theme"
    >
      <ToastProvider>
        <Suspense fallback={<div className="min-h-screen bg-[var(--bg-canvas)]" />}>
          <AppShell>{children}</AppShell>
        </Suspense>
      </ToastProvider>
    </ThemeProvider>
  );
}
