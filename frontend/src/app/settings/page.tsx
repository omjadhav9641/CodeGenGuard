"use client";

import React, { useEffect, useState } from "react";
import { Bot, CheckCircle2, Database, RefreshCw, Server, Sparkles, XCircle } from "lucide-react";
import ThemeToggle from "@/components/ThemeToggle";
import {
  checkHealth,
  CodegenStatusResponse,
  DatabaseHealthResponse,
  getApiBaseUrl,
  getCodegenStatus,
  getDatabaseHealth,
  setApiBaseUrl,
} from "@/lib/api";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  useToast,
} from "@/components/ui";

export default function SettingsPage() {
  const { toast } = useToast();
  const [apiInput, setApiInput] = useState(() => getApiBaseUrl());
  const [checking, setChecking] = useState(false);
  const [health, setHealth] = useState<{
    online: boolean;
    service?: string;
    version?: string;
    error?: string;
  } | null>(null);
  const [dbHealth, setDbHealth] = useState<DatabaseHealthResponse | null>(null);
  const [codegenStatus, setCodegenStatus] = useState<CodegenStatusResponse | null>(null);

  const fetchDbStatus = () => {
    getDatabaseHealth()
      .then((res) => setDbHealth(res))
      .catch(() => setDbHealth(null));
    getCodegenStatus()
      .then((cg) => setCodegenStatus(cg))
      .catch(() => setCodegenStatus(null));
  };

  const testConnection = async (targetUrl?: string) => {
    const url = (targetUrl || apiInput).trim().replace(/\/+$/, "");
    if (url) {
      setApiBaseUrl(url);
      setApiInput(url);
    }
    setChecking(true);
    try {
      const res = await checkHealth();
      setHealth({ online: true, service: res.service, version: res.version });
      fetchDbStatus();
      toast({ type: "success", title: "Backend reachable", description: `${res.service} v${res.version}` });
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Unable to reach backend";
      setHealth({ online: false, error: msg });
      setDbHealth(null);
      setCodegenStatus(null);
      toast({ type: "error", title: "Backend unreachable", description: url });
    } finally {
      setChecking(false);
    }
  };

  useEffect(() => {
    let cancelled = false;
    checkHealth()
      .then((res) => {
        if (!cancelled) {
          setHealth({ online: true, service: res.service, version: res.version });
          getDatabaseHealth()
            .then((db) => {
              if (!cancelled) setDbHealth(db);
            })
            .catch(() => {});
          getCodegenStatus()
            .then((cg) => {
              if (!cancelled) setCodegenStatus(cg);
            })
            .catch(() => {});
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setHealth({
            online: false,
            error: err instanceof Error ? err.message : "Offline",
          });
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <div className="space-y-6 max-w-3xl">
      <div>
        <h1 className="text-2xl font-bold text-foreground tracking-tight">Settings</h1>
        <p className="text-xs text-muted-foreground mt-0.5">
          Configure appearance, backend API endpoint, and inspect LLM provider status.
        </p>
      </div>

      {/* Theme Card */}
      <Card>
        <CardHeader>
          <div>
            <CardTitle>Appearance & Theme</CardTitle>
            <CardDescription>
              Switch between Light, Dark, and System preference. Choice persists across reloads.
            </CardDescription>
          </div>
          <ThemeToggle />
        </CardHeader>
      </Card>

      {/* API Connection Card */}
      <Card>
        <CardHeader>
          <div>
            <CardTitle className="flex items-center gap-2">
              <Server className="w-4 h-4 text-[var(--accent)]" /> Backend API Endpoint
            </CardTitle>
            <CardDescription>
              FastAPI server URL used by all repository analysis, ML, and RAG endpoints.
            </CardDescription>
          </div>
          {health && (
            <Badge variant={health.online ? "low" : "high"}>
              {health.online ? (
                <>
                  <CheckCircle2 className="w-3 h-3" /> Online
                </>
              ) : (
                <>
                  <XCircle className="w-3 h-3" /> Offline
                </>
              )}
            </Badge>
          )}
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex flex-col sm:flex-row gap-2.5">
            <Input
              aria-label="Backend API URL"
              value={apiInput}
              onChange={(e) => setApiInput(e.target.value)}
              placeholder="http://localhost:8001"
              className="font-mono"
            />
            <Button
              variant="primary"
              loading={checking}
              onClick={() => testConnection()}
              className="shrink-0"
            >
              <RefreshCw className="w-3.5 h-3.5" /> Save & Test
            </Button>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[11px] text-muted-foreground">Presets:</span>
            {["http://localhost:8001", "http://localhost:8000"].map((preset) => (
              <button
                key={preset}
                type="button"
                onClick={() => testConnection(preset)}
                className="px-2.5 py-1 rounded-lg bg-muted border border-border text-[11px] font-mono text-foreground hover:border-[var(--accent)] transition-colors cursor-pointer"
              >
                {preset}
              </button>
            ))}
          </div>

          {health?.online && (
            <div className="text-xs font-mono text-[var(--risk-low)] bg-[var(--risk-low-bg)] border border-[var(--risk-low-border)] px-3 py-2 rounded-lg">
              Connected to {health.service} (v{health.version})
            </div>
          )}
          {health && !health.online && (
            <div className="text-xs font-mono text-[var(--risk-high)] bg-[var(--risk-high-bg)] border border-[var(--risk-high-border)] px-3 py-2 rounded-lg">
              {health.error}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Architecture & Storage Backends Card */}
      <Card>
        <CardHeader>
          <div>
            <CardTitle className="flex items-center gap-2">
              <Database className="w-4 h-4 text-[var(--accent)]" /> Architecture &amp; Storage Backends
            </CardTitle>
            <CardDescription>
              Active storage, graph, vector, and parser engines configured on the backend via <code className="font-mono">.env</code>.
            </CardDescription>
          </div>
          {dbHealth && (
            <Badge variant={dbHealth.postgres.ok && dbHealth.neo4j.ok ? "low" : "medium"}>
              {dbHealth.postgres.ok && dbHealth.neo4j.ok ? "Databases Healthy" : "Fallback / Partial"}
            </Badge>
          )}
        </CardHeader>
        <CardContent className="space-y-3 text-xs">
          {dbHealth ? (
            <>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
                {[
                  { label: "ResultStore", value: dbHealth.active_backends.result_store },
                  { label: "GraphStore", value: dbHealth.active_backends.graph_store },
                  { label: "VectorStore", value: dbHealth.active_backends.vector_store },
                  { label: "Parser", value: dbHealth.active_backends.parser },
                ].map((item) => (
                  <div
                    key={item.label}
                    className="rounded-lg border border-border bg-muted/40 px-3 py-2"
                  >
                    <div className="text-[11px] text-muted-foreground">{item.label}</div>
                    <div className="font-mono font-semibold text-foreground mt-0.5">
                      {item.value}
                    </div>
                  </div>
                ))}
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                <div className="rounded-lg border border-border bg-card px-3 py-2">
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-foreground">PostgreSQL + pgvector</span>
                    <Badge variant={dbHealth.postgres.ok ? "low" : "high"}>
                      {dbHealth.postgres.ok ? `v${dbHealth.postgres.pgvector_version || "ok"}` : "Offline"}
                    </Badge>
                  </div>
                  <p className="text-[11px] font-mono text-muted-foreground mt-1 truncate">
                    {dbHealth.postgres.ok
                      ? dbHealth.postgres.postgres_version
                      : dbHealth.postgres.error || "Not reachable"}
                  </p>
                </div>
                <div className="rounded-lg border border-border bg-card px-3 py-2">
                  <div className="flex items-center justify-between">
                    <span className="font-medium text-foreground">Neo4j Graph DB</span>
                    <Badge variant={dbHealth.neo4j.ok ? "low" : "high"}>
                      {dbHealth.neo4j.ok ? "Connected" : "Offline"}
                    </Badge>
                  </div>
                  <p className="text-[11px] font-mono text-muted-foreground mt-1 truncate">
                    {dbHealth.neo4j.ok
                      ? dbHealth.neo4j.uri
                      : dbHealth.neo4j.error || "Not reachable"}
                  </p>
                </div>
              </div>
            </>
          ) : (
            <p className="text-muted-foreground">
              Connect to the backend server above to inspect active database and parser backends.
            </p>
          )}
        </CardContent>
      </Card>

      {/* Code Generation & Validation Module Card */}
      <Card>
        <CardHeader>
          <div>
            <CardTitle className="flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-[var(--accent)]" /> Code Generation &amp; Validation
            </CardTitle>
            <CardDescription>
              Optional module controlled by <code className="font-mono">CODEGEN_ENABLED</code> in <code className="font-mono">.env</code>.
            </CardDescription>
          </div>
          {codegenStatus && (
            <Badge variant={codegenStatus.enabled ? "low" : "default"}>
              {codegenStatus.enabled ? "Enabled" : "Disabled"}
            </Badge>
          )}
        </CardHeader>
        <CardContent className="space-y-3 text-xs">
          {!codegenStatus ? (
            <p className="text-muted-foreground">
              Connect to the backend server above to inspect Codegen &amp; Validation status.
            </p>
          ) : !codegenStatus.enabled ? (
            <p className="text-muted-foreground leading-relaxed">
              The Codegen &amp; Validation module is currently disabled (<code className="font-mono text-foreground">CODEGEN_ENABLED=false</code>). Set <code className="font-mono text-foreground">CODEGEN_ENABLED=true</code> in <code className="font-mono text-foreground">.env</code> and restart the backend to enable it.
            </p>
          ) : (
            <>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
                {[
                  { label: "Max Files", value: String(codegenStatus.config.max_files ?? 5) },
                  { label: "Max Diff Lines", value: String(codegenStatus.config.max_diff_lines ?? 500) },
                  { label: "Sandbox Mode", value: String(codegenStatus.config.sandbox ?? "docker") },
                  { label: "Check Timeout", value: `${codegenStatus.config.check_timeout_sec ?? 60}s` },
                ].map((item) => (
                  <div key={item.label} className="rounded-lg border border-border bg-muted/40 px-3 py-2">
                    <div className="text-[11px] text-muted-foreground">{item.label}</div>
                    <div className="font-mono font-semibold text-foreground mt-0.5">{item.value}</div>
                  </div>
                ))}
              </div>
              <div className="rounded-lg border border-border bg-card px-3 py-2">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-foreground">Docker Sandbox</span>
                  <Badge variant={codegenStatus.sandbox.available ? "low" : "medium"}>
                    {codegenStatus.sandbox.available ? "Ready" : "Unavailable"}
                  </Badge>
                </div>
                <p className="text-[11px] font-mono text-muted-foreground mt-1">
                  {codegenStatus.sandbox.available
                    ? `Docker daemon v${codegenStatus.sandbox.server_version || "ok"} (${codegenStatus.sandbox.mode})`
                    : codegenStatus.sandbox.reason || "Sandbox unavailable"}
                </p>
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                {Object.entries(codegenStatus.validators).map(([name, info]) => (
                  <div key={name} className="rounded-lg border border-border bg-card px-2.5 py-2">
                    <div className="flex items-center justify-between gap-1">
                      <span className="font-mono font-semibold text-foreground">{name}</span>
                      <Badge variant={info.available ? "low" : "default"}>
                        {info.available ? "Ready" : "Missing"}
                      </Badge>
                    </div>
                    <p className="text-[10px] font-mono text-muted-foreground mt-1 truncate" title={info.version || info.reason || ""}>
                      {info.available ? (info.version || "Available") : (info.reason || "Not found")}
                    </p>
                  </div>
                ))}
              </div>
            </>
          )}
        </CardContent>
      </Card>

      {/* LLM Provider Status Card (no key ever shown) */}
      <Card>
        <CardHeader>
          <div>
            <CardTitle className="flex items-center gap-2">
              <Bot className="w-4 h-4 text-[var(--accent)]" /> LLM Provider Configuration
            </CardTitle>
            <CardDescription>
              Secrets stay strictly on the server in <code className="font-mono">.env</code> and are never exposed to the browser.
            </CardDescription>
          </div>
          <Badge variant="default">Server-Side Only</Badge>
        </CardHeader>
        <CardContent className="space-y-3 text-xs text-muted-foreground leading-relaxed">
          <p>
            Configure <code className="font-mono text-foreground">LLM_PROVIDER</code> (<code className="font-mono">gemini</code>, <code className="font-mono">groq</code>, or <code className="font-mono">openai</code>),{" "}
            <code className="font-mono text-foreground">LLM_API_KEY</code>, and{" "}
            <code className="font-mono text-foreground">LLM_MODEL</code> in the root <code className="font-mono">.env</code> file (see <code className="font-mono">.env.example</code>).
          </p>
          <p>
            When <code className="font-mono text-foreground">LLM_API_KEY</code> is omitted, the AI Assistant safely falls back to deterministic evidence-grounded summaries from JSON/graph data and local <code className="font-mono">all-MiniLM-L6-v2</code> FAISS search. API keys are never transmitted to or displayed in the frontend.
          </p>
        </CardContent>
      </Card>
    </div>
  );
}
