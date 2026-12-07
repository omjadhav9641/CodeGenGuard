"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import { FolderGit2, Play } from "lucide-react";
import { analyzeRepo, ApiError } from "@/lib/api";
import { Button, Input, Modal, useToast } from "@/components/ui";

const QUICK_PRESETS = [
  { label: "pallets/click", value: "https://github.com/pallets/click" },
  { label: "pallets/flask", value: "https://github.com/pallets/flask" },
  { label: "psf/requests", value: "https://github.com/psf/requests" },
];

export default function AnalyzeModal({
  open,
  onClose,
  onStarted,
}: {
  open: boolean;
  onClose: () => void;
  onStarted?: (repoId: string) => void;
}) {
  const router = useRouter();
  const { toast } = useToast();
  const [repoInput, setRepoInput] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const target = repoInput.trim();
    if (!target) {
      setError("Enter a GitHub repository URL or local Python directory path.");
      return;
    }
    setError(null);
    setSubmitting(true);
    try {
      const res = await analyzeRepo(target);
      toast({
        type: "info",
        title: "Analysis queued",
        description: `Tracking progress for ${res.repo_id}.`,
      });
      onClose();
      setRepoInput("");
      if (onStarted) {
        onStarted(res.repo_id);
      }
      router.push(`/?track=${encodeURIComponent(res.repo_id)}`);
    } catch (err: unknown) {
      const msg = err instanceof ApiError ? err.message : "Failed to queue repository analysis.";
      setError(msg);
      toast({ type: "error", title: "Analyze failed", description: msg });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Analyze New Repository"
      description="Enter a public Git URL or local Python codebase path."
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="space-y-1.5">
          <label htmlFor="quick-repo-input" className="text-xs font-medium text-[var(--text-secondary)]">
            Repository URL or Local Path
          </label>
          <Input
            id="quick-repo-input"
            value={repoInput}
            onChange={(e) => {
              setRepoInput(e.target.value);
              if (error) setError(null);
            }}
            placeholder="https://github.com/pallets/click"
            leftIcon={<FolderGit2 className="w-4 h-4" />}
            error={Boolean(error)}
          />
          {error && <p className="text-xs text-[var(--risk-high)]">{error}</p>}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-[11px] text-[var(--text-muted)] mr-1">Examples:</span>
          {QUICK_PRESETS.map((p) => (
            <button
              key={p.label}
              type="button"
              onClick={() => {
                setRepoInput(p.value);
                setError(null);
              }}
              className="px-2 py-1 rounded-md text-[11px] font-mono bg-[var(--bg-elevated)] hover:border-[var(--border-strong)] border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition-colors cursor-pointer"
            >
              {p.label}
            </button>
          ))}
        </div>

        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" loading={submitting}>
            <Play className="w-3.5 h-3.5" /> Start Analysis
          </Button>
        </div>
      </form>
    </Modal>
  );
}
