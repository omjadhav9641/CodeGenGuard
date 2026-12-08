// Dynamic Candidate API URLs for local development
const CANDIDATE_URLS = Array.from(
  new Set(
    [
      process.env.NEXT_PUBLIC_API_URL,
      "http://localhost:8001",
      "http://localhost:8000",
      "http://127.0.0.1:8001",
      "http://127.0.0.1:8000",
    ].filter(Boolean) as string[]
  )
);

let cachedWorkingUrl: string | null = null;

export function getApiBaseUrl(): string {
  if (typeof window !== "undefined") {
    const stored = window.sessionStorage.getItem("code_gen_guard_api_url");
    if (stored) return stored;
  }
  return cachedWorkingUrl || CANDIDATE_URLS[0] || "http://localhost:8001";
}

export function setApiBaseUrl(url: string) {
  cachedWorkingUrl = url.trim().replace(/\/+$/, "");
  if (typeof window !== "undefined") {
    window.sessionStorage.setItem("code_gen_guard_api_url", cachedWorkingUrl);
  }
}

export const API_BASE_URL = getApiBaseUrl();

export interface RepoMeta {
  id: string;
  status: string;
  progress: string;
  file_count: number;
  high_risk_count: number;
  created_at: string | null;
  updated_at: string | null;
}

export interface RiskFactor {
  raw: number;
  normalized: number;
  weight: number;
  impact: number;
}

export interface FileRisk {
  file: string;
  loc: number;
  num_functions: number;
  num_classes: number;
  num_imports: number;
  cc_avg: number;
  cc_max: number;
  parse_failed: boolean;
  error: string | null;
  commit_count: number;
  lines_added: number;
  lines_deleted: number;
  churn: number;
  contributor_count: number;
  first_commit_date: string | null;
  last_commit_date: string | null;
  commits_last_90_days: number;
  bug_fix_commits: number;
  in_degree: number;
  out_degree: number;
  pagerank: number;
  risk_score: number;
  risk_category: "High" | "Medium" | "Low";
  risk_factors: {
    complexity: RiskFactor;
    churn: RiskFactor;
    dependents: RiskFactor;
    bug_fix_commits: RiskFactor;
    contributors: RiskFactor;
  };
  explanation: string;
  model_score: number | null;
}

export interface GraphNode {
  id: string;
  name: string;
  in_degree?: number;
  out_degree?: number;
  pagerank?: number;
}

export interface GraphLink {
  source: string;
  target: string;
}

export interface GraphData {
  nodes: GraphNode[];
  links: GraphLink[];
  edges?: GraphLink[];
  circular_dependencies?: string[][];
}

export interface ImpactEntry {
  file: string;
  depth: number;
  path: string[];
  path_str: string;
}

export interface ImpactResult {
  target_file: string;
  max_depth: number;
  found_in_graph: boolean;
  total_impacted: number;
  direct_count: number;
  indirect_count: number;
  direct: ImpactEntry[];
  indirect: ImpactEntry[];
}

export class ApiError extends Error {
  apiUrl: string;
  constructor(message: string, apiUrl: string) {
    super(message);
    this.name = "ApiError";
    this.apiUrl = apiUrl;
  }
}

async function isCodeGenGuardBase(baseUrl: string): Promise<boolean> {
  try {
    const res = await fetch(`${baseUrl}/health`, { cache: "no-store" });
    if (!res.ok) return false;
    const data = await res.json();
    return data?.service === "CodeGenGuard";
  } catch {
    return false;
  }
}

async function apiFetch<T>(endpoint: string, options?: RequestInit): Promise<T> {
  const primaryBase = getApiBaseUrl();
  const url = `${primaryBase}${endpoint}`;
  const reqInit: RequestInit = {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(options?.headers || {}),
    },
    cache: "no-store",
  };

  try {
    const res = await fetch(url, reqInit);

    if (!res.ok) {
      let detail = `Server responded with status ${res.status}`;
      try {
        const errorJson = await res.json();
        detail = errorJson.detail || detail;
      } catch {
        // ignore parse error
      }
      throw new ApiError(detail, url);
    }

    return (await res.json()) as T;
  } catch (err: unknown) {
    // Only skip fallback if primary is confirmed to be the CodeGenGuard API
    if (err instanceof ApiError && (await isCodeGenGuardBase(primaryBase))) {
      throw err;
    }

    // Auto-fallback: probe alternate candidate ports for the live CodeGenGuard API
    for (const altBase of CANDIDATE_URLS) {
      if (altBase === primaryBase) continue;
      if (!(await isCodeGenGuardBase(altBase))) continue;

      setApiBaseUrl(altBase);
      const altUrl = `${altBase}${endpoint}`;
      const altRes = await fetch(altUrl, reqInit);
      if (!altRes.ok) {
        let detail = `Server responded with status ${altRes.status}`;
        try {
          const errorJson = await altRes.json();
          detail = errorJson.detail || detail;
        } catch {
          // ignore parse error
        }
        throw new ApiError(detail, altUrl);
      }
      return (await altRes.json()) as T;
    }

    const message = `Could not reach CodeGenGuard API at ${url}. Please ensure the FastAPI server is running (e.g. uvicorn app.main:app --host 0.0.0.0 --port 8001).`;
    throw new ApiError(message, url);
  }
}

export async function checkHealth() {
  // First check primary
  return apiFetch<{ status: string; service: string; version: string }>("/health");
}

export async function analyzeRepo(repo: string) {
  return apiFetch<{ repo_id: string; status: string; message: string }>("/analyze", {
    method: "POST",
    body: JSON.stringify({ repo }),
  });
}

export async function getRepos(): Promise<RepoMeta[]> {
  return apiFetch<RepoMeta[]>("/repos");
}

export async function getRepoStatus(id: string) {
  return apiFetch<{
    repo_id: string;
    repo_input: string;
    status: "pending" | "running" | "done" | "failed";
    progress: string;
    error: string | null;
    created_at: string;
    updated_at: string;
  }>(`/repos/${encodeURIComponent(id)}/status`);
}

export async function getRepoFiles(id: string): Promise<FileRisk[]> {
  return apiFetch<FileRisk[]>(`/repos/${encodeURIComponent(id)}/files`);
}

export async function getRepoGraph(id: string): Promise<GraphData> {
  return apiFetch<GraphData>(`/repos/${encodeURIComponent(id)}/graph`);
}

export async function getRepoImpact(id: string, file: string, depth = 3): Promise<ImpactResult> {
  return apiFetch<ImpactResult>(
    `/repos/${encodeURIComponent(id)}/impact?file=${encodeURIComponent(file)}&depth=${depth}`
  );
}

export interface RepoOverview {
  repo_id: string;
  language: string;
  file_count: number;
  total_loc: number;
  total_functions: number;
  total_classes: number;
  avg_cc: number;
  max_cc: number;
  risk_counts: {
    High: number;
    Medium: number;
    Low: number;
  };
  top_risky_files: FileRisk[];
  complexity_distribution: { bucket: string; count: number }[];
  commits_over_time: { month: string; commits: number }[];
}

export interface QualitySmell {
  type: string;
  severity: "High" | "Medium" | "Low";
  file: string;
  line: number;
  end_line: number;
  symbol: string | null;
  value?: unknown;
  threshold?: unknown;
  reason: string;
}

export interface QualityFileEntry {
  file: string;
  loc: number;
  cc_max: number;
  documentable_items: number;
  missing_docstrings: number;
  missing_docstring_ratio: number;
  smell_count: number;
  severity_counts: { High: number; Medium: number; Low: number };
  tech_debt_score: number;
  tech_debt_level: "High" | "Medium" | "Low";
  smells: QualitySmell[];
}

export interface RepoQualityReport {
  repo_id: string;
  scoring_formula: string;
  summary: {
    total_files: number;
    files_with_smells: number;
    total_smells: number;
    severity_counts: { High: number; Medium: number; Low: number };
    smell_type_counts: Record<string, number>;
    avg_tech_debt_score: number;
    avg_missing_docstring_ratio: number;
    duplicate_clusters: number;
  };
  files: QualityFileEntry[];
}

export interface MlEvalMetrics {
  num_samples: number;
  num_positives: number;
  positive_rate: number;
  threshold: number;
  precision: number;
  recall: number;
  f1: number;
  roc_auc: number;
  pr_auc: number;
}

export interface MlModelComparison {
  variant: string;
  variant_label: string;
  model_name: string;
  features: string[];
  temporal_test: MlEvalMetrics;
  unseen_repo_test: MlEvalMetrics | null;
  feature_importances: Record<string, number>;
}

export interface MlExperimentsResponse {
  available: boolean;
  message?: string;
  trained_at?: string;
  selection_criterion?: string;
  label_definition?: string;
  temporal_split?: {
    method: string;
    training_repos: string[];
    unseen_test_repo: string | null;
    train_samples: number;
    train_positives: number;
    train_positive_rate: number;
    scale_pos_weight: number;
    temporal_test_samples: number;
    temporal_test_positives: number;
    unseen_test_samples: number;
    unseen_test_positives: number;
  };
  best_model?: MlModelComparison;
  comparisons?: MlModelComparison[];
}

export interface MlFilePrediction {
  file: string;
  ml_probability: number;
  ml_category: "High" | "Medium" | "Low";
  is_model_estimate: boolean;
  estimate_label: string;
  heuristic_score: number | null;
  heuristic_category: string | null;
  features: Record<string, number>;
}

export interface RepoMlRiskResponse {
  repo_id: string;
  model_available: boolean;
  is_model_estimate: boolean;
  message?: string;
  estimate_disclaimer?: string;
  model_info?: {
    model_name: string;
    variant: string;
    variant_label: string;
    features: string[];
    feature_importances?: Record<string, number>;
    trained_at: string;
    training_repos: string[];
  };
  files: MlFilePrediction[];
}

export interface RagSource {
  file: string;
  lines: string;
  type: string;
}

export interface RagEvidenceItem extends RagSource {
  text: string;
  symbol?: string | null;
  score?: number;
}

export interface AskRepoResponse {
  answer: string;
  sources: RagSource[];
  evidence_used: RagEvidenceItem[];
  question_type: string;
  retrieval_mode: string;
  llm_used: boolean;
  llm_provider: string | null;
  llm_error: string | null;
}

export async function getRepoOverview(id: string): Promise<RepoOverview> {
  return apiFetch<RepoOverview>(`/repos/${encodeURIComponent(id)}/overview`);
}

export async function getRepoQuality(id: string): Promise<RepoQualityReport> {
  return apiFetch<RepoQualityReport>(`/repos/${encodeURIComponent(id)}/quality`);
}

export async function getRepoMlRisk(id: string): Promise<RepoMlRiskResponse> {
  return apiFetch<RepoMlRiskResponse>(`/repos/${encodeURIComponent(id)}/risk-ml`);
}

export async function getMlExperiments(): Promise<MlExperimentsResponse> {
  return apiFetch<MlExperimentsResponse>("/ml/experiments");
}

export interface DatabaseHealthResponse {
  active_backends: {
    result_store: string;
    graph_store: string;
    vector_store: string;
    parser: string;
  };
  postgres: {
    ok: boolean;
    postgres_version?: string;
    pgvector_version?: string;
    error?: string;
  };
  neo4j: {
    ok: boolean;
    uri?: string;
    error?: string;
  };
}

export async function getDatabaseHealth(): Promise<DatabaseHealthResponse> {
  return apiFetch<DatabaseHealthResponse>("/health/databases");
}

export async function askRepoAssistant(id: string, question: string): Promise<AskRepoResponse> {
  return apiFetch<AskRepoResponse>(`/repos/${encodeURIComponent(id)}/ask`, {
    method: "POST",
    body: JSON.stringify({ question }),
  });
}

// ============================================================================
// Optional Code Generation & Validation Module API
// ============================================================================

export interface ValidatorToolStatus {
  available: boolean;
  path?: string | null;
  version?: string | null;
  reason?: string | null;
}

export interface CodegenStatusResponse {
  enabled: boolean;
  config: {
    enabled?: boolean;
    max_files?: number;
    max_diff_lines?: number;
    sandbox?: string;
    check_timeout_sec?: number;
  };
  validators: Record<string, ValidatorToolStatus>;
  sandbox: {
    available: boolean;
    mode?: string;
    docker_cli?: boolean;
    daemon_running?: boolean;
    server_version?: string;
    reason?: string | null;
  };
}

export interface CodegenChangeRequest {
  request: string;
  target_files?: string[];
  max_files?: number;
  max_diff_lines?: number;
}

export interface CodegenContextSnippet {
  file: string;
  lines: string;
  type: string;
  symbol?: string | null;
  score?: number | null;
  text: string;
}

export interface CodegenRetrievedContext {
  repo_id: string;
  request: string;
  relevant_files: Array<{
    file: string;
    reason: string;
    relevance_score: number;
    risk_score?: number | null;
    risk_category?: string | null;
  }>;
  snippets: CodegenContextSnippet[];
  dependents: Record<
    string,
    {
      found_in_graph: boolean;
      total_impacted: number;
      direct_count: number;
      indirect_count: number;
      direct: ImpactEntry[];
      indirect: ImpactEntry[];
      imports: string[];
    }
  >;
  related_tests: string[];
  style_hints: Array<Record<string, unknown>>;
  risk_summary: Record<string, Record<string, unknown>>;
  quality_summary: Record<string, Record<string, unknown>>;
  git_summary: Record<string, Record<string, unknown>>;
  sources: RagSource[];
  total_chars: number;
  budget_chars: number;
  redacted: boolean;
}

export interface CodegenCheckResult {
  name: string;
  status: "passed" | "failed" | "skipped" | "error";
  duration_sec: number;
  summary: string;
  reason?: string | null;
  raw_output_truncated: string;
  files: string[];
  details: Record<string, unknown>;
}

export interface CodegenValidationReport {
  proposal_id: string;
  revision: number;
  overall_status: "all executed checks passed" | "some checks failed" | "some checks skipped";
  checks: CodegenCheckResult[];
  changed_files: string[];
  impact_delta: {
    added_edges?: Array<{ source: string; target: string }>;
    removed_edges?: Array<{ source: string; target: string }>;
    new_cycles?: string[][];
    file_deltas?: Record<
      string,
      {
        risk_before?: number | null;
        risk_after?: number | null;
        risk_category_before?: string | null;
        risk_category_after?: string | null;
        cc_max_before?: number | null;
        cc_max_after?: number | null;
        loc_before?: number | null;
        loc_after?: number | null;
        in_degree_before?: number;
        in_degree_after?: number;
      }
    >;
    blast_radius?: Record<
      string,
      {
        found_in_graph: boolean;
        total_impacted: number;
        direct_count: number;
        indirect_count: number;
        sample_paths: string[];
      }
    >;
  };
  quality_delta: {
    skipped?: boolean;
    new_smells?: Array<{
      type?: string;
      severity?: string;
      file?: string;
      line?: number;
      reason?: string;
    }>;
    resolved_smells?: Array<{
      type?: string;
      severity?: string;
      file?: string;
      line?: number;
      reason?: string;
    }>;
  };
  sandbox_used: boolean;
  disclaimer: string;
  validated_at: string;
}

export interface CodegenProposal {
  proposal_id: string;
  repo_id: string;
  request: string;
  target_files: string[];
  diff: string;
  explanation: string;
  assumptions: string[];
  changed_files: string[];
  diff_stats: {
    added_lines?: number;
    deleted_lines?: number;
    changed_lines?: number;
    hunks?: number;
  };
  context_sources: RagSource[];
  attempts: Array<{
    attempt: number;
    status: string;
    error?: string | null;
    files?: string[];
    timestamp?: string;
  }>;
  model_used?: string | null;
  provider_used?: string | null;
  status: "proposed" | "validated" | "accepted" | "rejected" | "edited" | "invalid";
  revision: number;
  revisions: Array<Record<string, unknown>>;
  validation?: CodegenValidationReport | null;
  decisions: Array<{
    action: string;
    revision: number;
    note?: string;
    validation_status?: string;
    artifacts?: Record<string, unknown>;
    timestamp?: string;
  }>;
  created_at: string;
  updated_at: string;
}

export interface CodegenReviewDecisionPayload {
  action: "accept" | "reject" | "edit";
  edited_diff?: string;
  note?: string;
  create_branch?: boolean;
  apply_to_working_copy?: boolean;
}

export async function getCodegenStatus(): Promise<CodegenStatusResponse> {
  const base = getApiBaseUrl();
  try {
    const res = await fetch(`${base}/codegen/status`, { cache: "no-store" });
    if (res.status === 404) {
      return {
        enabled: false,
        config: { enabled: false },
        validators: {},
        sandbox: { available: false, reason: "CODEGEN_ENABLED is false on backend" },
      };
    }
    if (res.ok) {
      return (await res.json()) as CodegenStatusResponse;
    }
  } catch {
    // Fall through to apiFetch if primary URL fails
  }
  try {
    return await apiFetch<CodegenStatusResponse>("/codegen/status");
  } catch (err: unknown) {
    if (err instanceof ApiError && err.message.includes("404")) {
      return {
        enabled: false,
        config: { enabled: false },
        validators: {},
        sandbox: { available: false, reason: "CODEGEN_ENABLED is false on backend" },
      };
    }
    throw err;
  }
}

export async function retrieveCodegenContext(
  id: string,
  payload: CodegenChangeRequest
): Promise<CodegenRetrievedContext> {
  return apiFetch<CodegenRetrievedContext>(`/repos/${encodeURIComponent(id)}/codegen/context`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function proposeCodegenChange(
  id: string,
  payload: CodegenChangeRequest
): Promise<CodegenProposal> {
  return apiFetch<CodegenProposal>(`/repos/${encodeURIComponent(id)}/codegen/propose`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function validateCodegenProposal(
  id: string,
  proposalId: string
): Promise<CodegenValidationReport> {
  return apiFetch<CodegenValidationReport>(
    `/repos/${encodeURIComponent(id)}/codegen/proposals/${encodeURIComponent(proposalId)}/validate`,
    { method: "POST" }
  );
}

export async function listCodegenProposals(id: string): Promise<CodegenProposal[]> {
  return apiFetch<CodegenProposal[]>(`/repos/${encodeURIComponent(id)}/codegen/proposals`);
}

export async function getCodegenProposal(
  id: string,
  proposalId: string
): Promise<CodegenProposal> {
  return apiFetch<CodegenProposal>(
    `/repos/${encodeURIComponent(id)}/codegen/proposals/${encodeURIComponent(proposalId)}`
  );
}

export async function decideCodegenProposal(
  id: string,
  proposalId: string,
  payload: CodegenReviewDecisionPayload
): Promise<CodegenProposal> {
  return apiFetch<CodegenProposal>(
    `/repos/${encodeURIComponent(id)}/codegen/proposals/${encodeURIComponent(proposalId)}/decision`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}
