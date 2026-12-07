"use client";

import React, { Suspense, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useReducedMotion } from "framer-motion";
import {
  AlertTriangle,
  Bot,
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  FileCode,
  Loader2,
  Send,
  Sparkles,
} from "lucide-react";
import RepoNav from "@/components/RepoNav";
import { ApiError, askRepoAssistant, AskRepoResponse, getApiBaseUrl } from "@/lib/api";
import {
  Badge,
  Button,
  Card,
  CardContent,
  Input,
  useToast,
} from "@/components/ui";

interface ChatMessage {
  id: number;
  role: "user" | "assistant";
  text: string;
  response?: AskRepoResponse;
}

const SUGGESTED_QUESTIONS = [
  "Which files have the highest complexity?",
  "Which files have the highest risk and why?",
  "Are there any circular dependencies?",
  "Which files had the most bug fix commits?",
  "Where are core routing, request handling, or configuration implemented?",
];

const PYTHON_KEYWORDS = new Set([
  "def",
  "class",
  "return",
  "import",
  "from",
  "if",
  "elif",
  "else",
  "for",
  "while",
  "try",
  "except",
  "with",
  "as",
  "async",
  "await",
  "None",
  "True",
  "False",
  "self",
]);

function renderHighlightedCode(code: string) {
  return code.split("\n").map((line, lIdx) => {
    const trimmed = line.trimStart();
    if (trimmed.startsWith("#")) {
      return (
        <div key={lIdx} className="text-[var(--muted-foreground)] italic">
          {line}
        </div>
      );
    }
    const tokens = line.split(/(\s+|[():.,=[\]])/);
    return (
      <div key={lIdx}>
        {tokens.map((tok, tIdx) => {
          if (PYTHON_KEYWORDS.has(tok)) {
            return (
              <span key={tIdx} className="text-[var(--accent-text)] font-semibold">
                {tok}
              </span>
            );
          }
          if (/^['"].*['"]$/.test(tok)) {
            return (
              <span key={tIdx} className="text-[var(--risk-low)]">
                {tok}
              </span>
            );
          }
          return <span key={tIdx}>{tok}</span>;
        })}
      </div>
    );
  });
}

function renderInlineMarkdown(line: string) {
  const parts = line.split(/(`[^`]+`|\*\*[^*]+\*\*)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("`") && part.endsWith("`")) {
      return (
        <code
          key={idx}
          className="px-1.5 py-0.5 rounded bg-muted border border-border font-mono text-[11px] text-[var(--accent-text)]"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    if (part.startsWith("**") && part.endsWith("**")) {
      return (
        <strong key={idx} className="font-semibold text-foreground">
          {part.slice(2, -2)}
        </strong>
      );
    }
    return <span key={idx}>{part}</span>;
  });
}

function MarkdownMessage({ text }: { text: string }) {
  const blocks = text.split(/```(\w*)\n([\s\S]*?)```/g);
  const elements: React.ReactNode[] = [];

  for (let i = 0; i < blocks.length; i++) {
    if (i % 3 === 0) {
      const prose = blocks[i];
      if (!prose.trim()) continue;
      elements.push(
        <div key={`p-${i}`} className="space-y-1.5 text-sm text-foreground leading-relaxed">
          {prose.split("\n").map((ln, idx) => {
            if (!ln.trim()) return <div key={idx} className="h-1" />;
            if (ln.trimStart().startsWith("- ") || ln.trimStart().startsWith("* ")) {
              return (
                <div key={idx} className="flex items-start gap-2 pl-2">
                  <span className="text-[var(--accent)] mt-1">•</span>
                  <span>{renderInlineMarkdown(ln.trimStart().slice(2))}</span>
                </div>
              );
            }
            if (ln.startsWith("### ")) {
              return (
                <h4 key={idx} className="font-bold text-foreground text-sm pt-1">
                  {renderInlineMarkdown(ln.slice(4))}
                </h4>
              );
            }
            return <p key={idx}>{renderInlineMarkdown(ln)}</p>;
          })}
        </div>
      );
    } else if (i % 3 === 1) {
      const lang = blocks[i] || "code";
      const code = blocks[i + 1] || "";
      elements.push(
        <div
          key={`c-${i}`}
          className="rounded-xl border border-border bg-[var(--bg-code)] overflow-hidden my-2"
        >
          <div className="px-3 py-1 border-b border-border bg-muted/60 text-[10px] font-mono uppercase text-muted-foreground">
            {lang}
          </div>
          <pre className="p-3 text-xs font-mono text-foreground overflow-x-auto leading-relaxed">
            {renderHighlightedCode(code)}
          </pre>
        </div>
      );
      i += 1;
    }
  }

  return <div className="space-y-2">{elements}</div>;
}

function TypingAnswer({
  fullText,
  animate,
}: {
  fullText: string;
  animate: boolean;
}) {
  const [visibleLen, setVisibleLen] = useState(animate ? 0 : fullText.length);

  useEffect(() => {
    if (!animate) return;
    const step = Math.max(4, Math.ceil(fullText.length / 45));
    const timer = setInterval(() => {
      setVisibleLen((prev) => {
        if (prev + step >= fullText.length) {
          clearInterval(timer);
          return fullText.length;
        }
        return prev + step;
      });
    }, 18);
    return () => clearInterval(timer);
  }, [fullText, animate]);

  return <MarkdownMessage text={animate ? fullText.slice(0, visibleLen) : fullText} />;
}

function RepoAssistantContent() {
  const params = useParams();
  const repoId = Array.isArray(params?.id) ? params.id[0] : (params?.id as string);
  const reduced = useReducedMotion();
  const { toast } = useToast();

  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [latestTypedId, setLatestTypedId] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [errorUrl, setErrorUrl] = useState<string | null>(null);
  const [expandedEvidence, setExpandedEvidence] = useState<Record<number, boolean>>({});
  const [copiedId, setCopiedId] = useState<number | null>(null);

  const msgCounterRef = useRef(0);

  const submitQuestion = async (qText: string) => {
    const trimmed = qText.trim();
    if (!trimmed || loading) return;

    msgCounterRef.current += 1;
    const userMsgId = msgCounterRef.current;
    setError(null);
    setErrorUrl(null);
    setQuestion("");
    setMessages((prev) => [...prev, { id: userMsgId, role: "user", text: trimmed }]);
    setLoading(true);

    try {
      const res = await askRepoAssistant(repoId, trimmed);
      msgCounterRef.current += 1;
      const botId = msgCounterRef.current;
      setLatestTypedId(botId);
      setMessages((prev) => [
        ...prev,
        { id: botId, role: "assistant", text: res.answer, response: res },
      ]);
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        setError(err.message);
        setErrorUrl(err.apiUrl);
        toast({ type: "error", title: "Assistant error", description: err.message });
      } else {
        setError("Failed to query the repository AI assistant.");
        setErrorUrl(`${getApiBaseUrl()}/repos/${repoId}/ask`);
      }
    } finally {
      setLoading(false);
    }
  };

  const handleCopy = async (id: number, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(id);
      toast({ type: "success", title: "Copied answer to clipboard" });
      setTimeout(() => setCopiedId(null), 1800);
    } catch {
      toast({ type: "error", title: "Copy failed" });
    }
  };

  return (
    <div className="space-y-6">
      <RepoNav repoId={repoId} active="assistant" />

      <div>
        <h1 className="text-2xl font-bold text-foreground tracking-tight">
          AI Repository Assistant
        </h1>
        <p className="text-xs text-muted-foreground mt-0.5">
          Answers are strictly grounded in repository JSON/graph facts and local FAISS (`all-MiniLM-L6-v2`) code search.
        </p>
      </div>

      {error && (
        <Card className="border-[var(--risk-high-border)] bg-[var(--risk-high-bg)]">
          <CardContent className="p-4 flex items-start gap-3 text-xs text-[var(--risk-high)]">
            <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5" />
            <div className="space-y-1">
              <div className="font-semibold">Assistant Request Failed</div>
              <p>{error}</p>
              {errorUrl && (
                <p className="font-mono bg-card/70 px-2 py-1 rounded border border-[var(--risk-high-border)] inline-block">
                  Target URL: {errorUrl}
                </p>
              )}
            </div>
          </CardContent>
        </Card>
      )}

      {/* Suggested Question Chips */}
      <Card>
        <CardContent className="p-4 space-y-2.5">
          <div className="text-xs font-semibold text-foreground flex items-center gap-1.5">
            <Sparkles className="w-3.5 h-3.5 text-[var(--accent)]" /> Suggested Questions
          </div>
          <div className="flex flex-wrap gap-2">
            {SUGGESTED_QUESTIONS.map((sq) => (
              <button
                key={sq}
                type="button"
                disabled={loading}
                onClick={() => submitQuestion(sq)}
                className="px-3 py-1.5 rounded-lg bg-muted hover:bg-card border border-border hover:border-[var(--accent)]/50 text-xs text-foreground transition-colors cursor-pointer disabled:opacity-50 text-left"
              >
                {sq}
              </button>
            ))}
          </div>
        </CardContent>
      </Card>

      {/* Chat Surface */}
      <Card className="min-h-[420px] flex flex-col justify-between overflow-hidden">
        <div className="p-5 space-y-4 overflow-y-auto max-h-[620px]">
          {messages.length === 0 ? (
            <div className="py-16 text-center space-y-2.5 text-muted-foreground">
              <Bot className="w-10 h-10 text-[var(--accent)] mx-auto" />
              <div className="text-sm font-semibold text-foreground">
                Ask about <span className="font-mono">{repoId}</span>
              </div>
              <p className="text-xs max-w-md mx-auto">
                Click any suggested question above or type your own question below. Every answer cites source files and exposes retrieved evidence.
              </p>
            </div>
          ) : (
            messages.map((msg) => (
              <div
                key={msg.id}
                className={`flex ${msg.role === "user" ? "justify-end" : "justify-start"}`}
              >
                {msg.role === "user" ? (
                  <div className="max-w-2xl px-4 py-2.5 rounded-2xl bg-[var(--accent-soft)] border border-[var(--accent)]/30 text-sm text-foreground">
                    {msg.text}
                  </div>
                ) : (
                  <div className="w-full max-w-4xl p-4 rounded-2xl bg-muted/60 border border-border space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      {msg.response && (
                        <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-mono">
                          <Badge variant="accent">type: {msg.response.question_type}</Badge>
                          <Badge variant="default">mode: {msg.response.retrieval_mode}</Badge>
                          <Badge variant={msg.response.llm_used ? "low" : "default"}>
                            {msg.response.llm_used
                              ? `LLM: ${msg.response.llm_provider}`
                              : "Evidence Summary"}
                          </Badge>
                        </div>
                      )}
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label="Copy answer"
                        onClick={() => handleCopy(msg.id, msg.text)}
                      >
                        {copiedId === msg.id ? (
                          <Check className="w-3.5 h-3.5 text-[var(--risk-low)]" />
                        ) : (
                          <Copy className="w-3.5 h-3.5" />
                        )}
                        Copy
                      </Button>
                    </div>

                    <TypingAnswer
                      fullText={msg.text}
                      animate={!reduced && msg.id === latestTypedId}
                    />

                    {/* Clickable Source Cards */}
                    {msg.response && msg.response.sources.length > 0 && (
                      <div className="pt-2.5 border-t border-border space-y-1.5">
                        <div className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                          Cited Sources
                        </div>
                        <div className="flex flex-wrap gap-2">
                          {msg.response.sources.map((src, sIdx) => (
                            <Link
                              key={`${src.file}-${src.lines}-${sIdx}`}
                              href={`/repos/${encodeURIComponent(repoId)}/impact?file=${encodeURIComponent(src.file)}`}
                              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-card hover:border-[var(--accent)] border border-border text-xs font-mono text-[var(--accent-text)] transition-colors"
                            >
                              <FileCode className="w-3.5 h-3.5" />
                              {src.file}:{src.lines}
                              <span className="text-[10px] text-muted-foreground">
                                ({src.type})
                              </span>
                            </Link>
                          ))}
                        </div>
                      </div>
                    )}

                    {/* Expandable Evidence Used */}
                    {msg.response && msg.response.evidence_used.length > 0 && (
                      <div className="pt-1">
                        <button
                          type="button"
                          onClick={() =>
                            setExpandedEvidence((prev) => ({
                              ...prev,
                              [msg.id]: !prev[msg.id],
                            }))
                          }
                          className="inline-flex items-center gap-1.5 text-xs font-semibold text-muted-foreground hover:text-foreground transition-colors cursor-pointer"
                        >
                          {expandedEvidence[msg.id] ? (
                            <ChevronUp className="w-3.5 h-3.5" />
                          ) : (
                            <ChevronDown className="w-3.5 h-3.5" />
                          )}
                          Evidence used ({msg.response.evidence_used.length})
                        </button>

                        {expandedEvidence[msg.id] && (
                          <div className="mt-2 space-y-2">
                            {msg.response.evidence_used.map((ev, eIdx) => (
                              <div
                                key={eIdx}
                                className="p-3 rounded-xl bg-card border border-border text-xs space-y-1.5"
                              >
                                <div className="font-mono text-[11px] text-[var(--accent-text)] flex items-center justify-between">
                                  <span>
                                    {ev.file}:{ev.lines} ({ev.type})
                                  </span>
                                  {ev.score !== undefined && (
                                    <span className="text-muted-foreground">sim={ev.score}</span>
                                  )}
                                </div>
                                <pre className="p-2.5 rounded-lg bg-[var(--bg-code)] text-[11px] text-foreground whitespace-pre-wrap font-mono overflow-x-auto">
                                  {renderHighlightedCode(ev.text)}
                                </pre>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            ))
          )}

          {loading && (
            <div className="flex items-center gap-2 text-xs text-muted-foreground px-2">
              <Loader2 className="w-4 h-4 animate-spin text-[var(--accent)]" />
              Retrieving repository evidence and synthesizing grounded response...
            </div>
          )}
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            submitQuestion(question);
          }}
          className="p-4 border-t border-border bg-muted/40 flex items-center gap-2.5"
        >
          <Input
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask a question about risk, complexity, dependencies, or code behavior..."
            className="h-10 text-sm"
          />
          <Button
            type="submit"
            variant="primary"
            size="lg"
            loading={loading}
            disabled={!question.trim()}
          >
            <Send className="w-4 h-4" /> Ask
          </Button>
        </form>
      </Card>
    </div>
  );
}

export default function RepoAssistantPage() {
  return (
    <Suspense
      fallback={
        <div className="p-12 text-center text-xs text-muted-foreground">
          Loading AI Assistant...
        </div>
      }
    >
      <RepoAssistantContent />
    </Suspense>
  );
}
