import type {
  AgentMeta,
  HealthResponse,
  ImpactAnalysisResult,
  RAGHit,
  RunDetail,
  RunEvent,
  RunSummary,
  Subgraph,
  TraceabilityRow,
  WorkspaceFile,
} from "./types";

const API_ORIGIN = (import.meta.env.VITE_API_URL || "").replace(/\/+$/, "");
const API_BASE = `${API_ORIGIN}/api/v1`;

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = {
    ...(init?.body !== undefined ? { "Content-Type": "application/json" } : {}),
    ...(init?.headers as Record<string, string> | undefined),
  };
  const res = await fetch(url, {
    ...init,
    headers,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = body.detail || detail;
    } catch {
      // ignore non-json error body
    }
    throw new Error(`${res.status}: ${detail}`);
  }
  return res.json() as Promise<T>;
}

export const fetchHealth = () => requestJson<HealthResponse>(`${API_ORIGIN}/health`);
export const fetchAgents = () => requestJson<AgentMeta[]>(`${API_BASE}/agents`);
export const listRuns = () => requestJson<RunSummary[]>(`${API_BASE}/runs`);
export const getRun = (runId: string) => requestJson<RunDetail>(`${API_BASE}/runs/${encodeURIComponent(runId)}`);
export const getRunEvents = (runId: string) =>
  requestJson<RunEvent[]>(`${API_BASE}/runs/${encodeURIComponent(runId)}/events`);
export const getRunArtifacts = (runId: string) =>
  requestJson<{ run_id: string; count: number; files: WorkspaceFile[] }>(
    `${API_BASE}/runs/${encodeURIComponent(runId)}/artifacts`
  );
export const getDownloadUrl = (runId: string) =>
  `${API_BASE}/runs/${encodeURIComponent(runId)}/download`;

export const pauseRun = (runId: string) =>
  requestJson<{ run_id: string; status: string }>(
    `${API_BASE}/runs/${encodeURIComponent(runId)}/pause`,
    { method: "POST" }
  );

export const stopRun = (runId: string) =>
  requestJson<{ run_id: string; status: string }>(
    `${API_BASE}/runs/${encodeURIComponent(runId)}/stop`,
    { method: "POST" }
  );

export const resumeRun = (runId: string) =>
  requestJson<{ run_id: string; status: string; message: string }>(
    `${API_BASE}/runs/${encodeURIComponent(runId)}/resume`,
    { method: "POST" }
  );

export const rebuildRun = (runId: string) =>
  requestJson<{ run_id: string; status: string; message: string }>(
    `${API_BASE}/runs/${encodeURIComponent(runId)}/rebuild`,
    { method: "POST" }
  );

export const deleteRun = (runId: string) =>
  requestJson<{ deleted: boolean; run_id: string }>(
    `${API_BASE}/runs/${encodeURIComponent(runId)}`,
    { method: "DELETE" }
  );

export const clearRuns = () =>
  requestJson<{ deleted: number; skipped_active: number }>(`${API_BASE}/runs`, {
    method: "DELETE",
  });

export const createRun = (payload: {
  prompt: string;
  project_name: string;
  target_language: string;
  target_framework: string;
  max_retries: number;
}) =>
  requestJson<{ run_id: string; status: string; message: string }>(`${API_BASE}/runs`, {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const subscribeRunEvents = (
  runId: string,
  onEvent: (event: RunEvent) => void,
  onDone?: () => void
): (() => void) => {
  const source = new EventSource(`${API_BASE}/runs/${encodeURIComponent(runId)}/stream`);
  source.onmessage = (msg) => {
    try {
      const parsed = JSON.parse(msg.data) as RunEvent;
      onEvent(parsed);
      if (parsed.event === "run_finished") {
        source.close();
        onDone?.();
      }
    } catch {
      // ignore malformed SSE chunk
    }
  };
  source.onerror = () => {
    source.close();
    onDone?.();
  };
  return () => source.close();
};

export const getSubgraph = (runId?: string) => {
  const qs = runId ? `?run_id=${encodeURIComponent(runId)}&limit=250` : "?limit=250";
  return requestJson<Subgraph>(`${API_BASE}/graph/subgraph${qs}`);
};

export const getGraphStats = () =>
  requestJson<{
    node_counts: Record<string, number>;
    relationship_counts: Record<string, number>;
    total_nodes: number;
    total_relationships: number;
  }>(`${API_BASE}/graph/stats`);

export const getTraceability = (runId?: string) => {
  const qs = runId ? `?run_id=${encodeURIComponent(runId)}` : "";
  return requestJson<TraceabilityRow[]>(`${API_BASE}/graph/traceability${qs}`);
};

export const getCoverage = (runId?: string) => {
  const qs = runId ? `?run_id=${encodeURIComponent(runId)}` : "";
  return requestJson<{
    total_requirements: number;
    verified_requirements: number;
    coverage_pct: number;
    unverified_ids: string[];
  }>(`${API_BASE}/graph/coverage${qs}`);
};

export const analyzeImpact = (nodeId: string, maxDepth = 6) =>
  requestJson<ImpactAnalysisResult>(
    `${API_BASE}/graph/impact/${encodeURIComponent(nodeId)}?max_depth=${maxDepth}`
  );

export const searchRag = (query: string, collection = "all", topK = 5) =>
  requestJson<{ query: string; count: number; results: RAGHit[] }>(`${API_BASE}/rag/search`, {
    method: "POST",
    body: JSON.stringify({ query, collection, top_k: topK }),
  });
