export interface HealthResponse {
  status: string;
  services: {
    neo4j: { status: string; uri?: string; error?: string };
    chromadb: { status: string; mode?: string; error?: string };
  };
  config: {
    app_name: string;
    version: string;
    llm: {
      provider: string;
      model: string;
      credentials_configured: boolean;
    };
  };
}

export interface AgentMeta {
  key: string;
  display_name: string;
  role: string;
  goal: string;
  input_schema: string;
  output_schema: string;
}

export interface AgentStepStatus {
  agent: string;
  status: "running" | "completed" | "failed" | "skipped";
  iteration: number;
  started_at: string;
  finished_at?: string;
  duration_seconds: number;
  summary?: string;
  error?: string;
}

export interface QAFailureItem {
  test_name: string;
  file_path: string;
  error_type: string;
  message: string;
  suggested_fix: string;
}

export interface QAReport {
  passed: boolean;
  total_tests: number;
  passed_count: number;
  failed_count: number;
  coverage_pct: number;
  logs: string;
  failures: QAFailureItem[];
}

export interface RunMetrics {
  test_pass_rate?: number;
  iterations_to_pass?: number | null;
  total_iterations?: number;
  coverage_pct?: number;
  traceability_coverage_pct?: number;
  duration_seconds?: number;
  generated_file_count?: number;
}

export interface RunSummary {
  run_id: string;
  status: string;
  prompt: string;
  project_name: string;
  started_at: string;
  finished_at: string;
  duration_seconds: number;
  iterations: number;
  passed: boolean;
  metrics: RunMetrics;
}

export interface RunDetail extends RunSummary {
  max_retries: number;
  error?: string;
  steps: AgentStepStatus[];
  graph_commits: { nodes: number; edges: number };
  qa?: {
    summary: string;
    report: QAReport;
    test_cases?: Array<{
      id: string;
      name: string;
      status: string;
      requirement_ids: string[];
    }>;
  };
}

export interface RunEvent {
  timestamp: string;
  event: string;
  agent?: string;
  iteration?: number;
  summary?: string;
  message?: string;
  error?: string;
  status?: string;
}

export interface WorkspaceFile {
  path: string;
  size: number;
  content: string;
}

export interface GraphNode {
  id: string;
  label: string;
  properties: Record<string, unknown>;
}

export interface GraphEdge {
  id?: string;
  source_id: string;
  source_label: string;
  target_id: string;
  target_label: string;
  type: string;
  properties: Record<string, unknown>;
}

export interface Subgraph {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

export interface TraceabilityRow {
  requirement_id: string;
  requirement_title: string;
  requirement_status: string;
  user_stories: string[];
  services: string[];
  endpoints: string[];
  database_models: string[];
  functions: string[];
  test_cases: string[];
  passing_tests: string[];
  documents: string[];
  is_verified: boolean;
}

export interface ImpactAnalysisResult {
  root_id: string;
  root_label: string;
  max_depth: number;
  user_stories: GraphNode[];
  services: GraphNode[];
  endpoints: GraphNode[];
  database_models: GraphNode[];
  functions: GraphNode[];
  files: GraphNode[];
  test_cases: GraphNode[];
  documents: GraphNode[];
  total_impacted: number;
  regeneration_plan: string[];
}

export interface RAGHit {
  chunk_id: string;
  collection: string;
  text: string;
  metadata: Record<string, unknown>;
  score: number;
}
