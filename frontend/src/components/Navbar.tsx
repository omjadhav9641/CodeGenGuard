"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { AlertCircle, CheckCircle, RefreshCw, ShieldAlert } from "lucide-react";
import { checkHealth, getApiBaseUrl, setApiBaseUrl } from "@/lib/api";

export default function Navbar() {
  const [backendOnline, setBackendOnline] = useState<boolean | null>(null);
  const [currentUrl, setCurrentUrl] = useState<string>("http://localhost:8001");

  const runHealthCheck = () => {
    setBackendOnline(null);
    checkHealth()
      .then(() => {
        setBackendOnline(true);
        setCurrentUrl(getApiBaseUrl());
      })
      .catch(() => {
        setBackendOnline(false);
        setCurrentUrl(getApiBaseUrl());
      });
  };

  useEffect(() => {
    let cancelled = false;
    checkHealth()
      .then(() => {
        if (!cancelled) {
          setBackendOnline(true);
          setCurrentUrl(getApiBaseUrl());
        }
      })
      .catch(() => {
        if (!cancelled) {
          setBackendOnline(false);
          setCurrentUrl(getApiBaseUrl());
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const togglePort = () => {
    const nextUrl = currentUrl.includes("8000") ? "http://localhost:8001" : "http://localhost:8000";
    setApiBaseUrl(nextUrl);
    setCurrentUrl(nextUrl);
    setTimeout(runHealthCheck, 100);
  };

  return (
    <header className="border-b border-border bg-card/80 backdrop-blur sticky top-0 z-50">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between">
        <Link href="/" className="flex items-center gap-2.5 group">
          <div className="w-9 h-9 rounded-lg bg-[var(--accent-soft)] border border-[var(--accent)]/30 flex items-center justify-center text-[var(--accent-text)]">
            <ShieldAlert className="w-5 h-5" />
          </div>
          <div>
            <span className="font-bold text-foreground text-lg tracking-tight">
              CodeGen<span className="text-[var(--accent)]">Guard</span>
            </span>
            <span className="text-[10px] text-muted-foreground uppercase tracking-wider block font-mono -mt-1">
              Codebase Risk & Impact Engine
            </span>
          </div>
        </Link>

        <div className="flex items-center gap-3 text-sm">
          <div className="flex items-center gap-2 px-3 py-1.5 rounded-full bg-muted border border-border text-xs">
            <span className="text-muted-foreground font-mono">API:</span>
            <button
              onClick={togglePort}
              title="Click to toggle port between 8001 and 8000"
              className="text-foreground font-mono underline decoration-dotted hover:text-[var(--accent-text)] transition-colors"
            >
              {currentUrl}
            </button>
            {backendOnline === true && (
              <span className="flex items-center gap-1 text-risk-low font-medium">
                <CheckCircle className="w-3.5 h-3.5" /> Online
              </span>
            )}
            {backendOnline === false && (
              <button
                onClick={runHealthCheck}
                className="flex items-center gap-1 text-risk-high font-medium"
                title="Click to retry connection"
              >
                <AlertCircle className="w-3.5 h-3.5" /> Offline (Retry)
              </button>
            )}
            {backendOnline === null && (
              <span className="text-muted-foreground font-medium flex items-center gap-1">
                <RefreshCw className="w-3 h-3 animate-spin" /> Checking...
              </span>
            )}
          </div>
        </div>
      </div>
    </header>
  );
}
