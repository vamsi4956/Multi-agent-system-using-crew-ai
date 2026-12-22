import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  Bot,
  Database,
  FileCode2,
  GitGraph,
  History,
  Search,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import {
  clearRuns,
  createRun,
  deleteRun,
  fetchHealth,
  getCoverage,
  getRun,
  getRunArtifacts,
  getRunEvents,
  getSubgraph,
  getTraceability,
  listRuns,
  pauseRun,
  rebuildRun,
  resumeRun,
  searchRag,
  stopRun,
  subscribeRunEvents,
} from "./api";
import { AgentPipeline } from "./components/AgentPipeline";
import { FilesViewer } from "./components/FilesViewer";
import { KnowledgeGraphView } from "./components/KnowledgeGraphView";
import { RequestForm } from "./components/RequestForm";
import { TestReportView } from "./components/TestReportView";
import type {
  HealthResponse,
  RAGHit,
  RunDetail,
  RunEvent,
  RunSummary,
  Subgraph,
  TraceabilityRow,
  WorkspaceFile,
} from "./types";

type TabKey = "pipeline" | "files" | "tests" | "graph" | "rag";

export default function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [activeRun, setActiveRun] = useState<RunDetail | null>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [files, setFiles] = useState<WorkspaceFile[]>([]);
  const [subgraph, setSubgraph] = useState<Subgraph>({ nodes: [], edges: [] });
  const [graphScope, setGraphScope] = useState<string>("");
  const [traceability, setTraceability] = useState<TraceabilityRow[]>([]);
  const [coveragePct, setCoveragePct] = useState<number>(0);
  const [tab, setTab] = useState<TabKey>("pipeline");
  const [submitting, setSubmitting] = useState(false);
  const [busyAction, setBusyAction] = useState<"pause" | "stop" | "resume" | "rebuild" | "delete" | null>(null);
  const [watchEpoch, setWatchEpoch] = useState(0);

  // RAG search tab state
  const [ragQuery, setRagQuery] = useState("");
  const [ragHits, setRagHits] = useState<RAGHit[]>([]);
  const [ragLoading, setRagLoading] = useState(false);

  const refreshGraphAndTraceability = useCallback(async (scope?: string) => {
    const resolved = scope !== undefined ? scope : graphScope;
    const runFilter = resolved || undefined;
    try {
      const [sg, trace, cov] = await Promise.all([
        getSubgraph(runFilter),
        getTraceability(runFilter),
        getCoverage(runFilter),
      ]);
      setSubgraph(sg);
      setTraceability(trace);
      setCoveragePct(cov.coverage_pct);
    } catch {
      // Neo4j may still be booting
    }
  }, [graphScope]);

  const refreshRunDetail = useCallback(async (runId: string) => {
    try {
      const [detail, evs, art] = await Promise.all([
        getRun(runId),
        getRunEvents(runId),
        getRunArtifacts(runId),
      ]);
      setActiveRun(detail);
      setEvents(evs);
      setFiles(art.files);
    } catch {
      // ignore transient error
    }
  }, []);

  const refreshRuns = useCallback(async () => {
    try {
      const data = await listRuns();
      setRuns(data);
      return data;
    } catch {
      return [];
    }
  }, []);

  useEffect(() => {
    fetchHealth().then(setHealth).catch(() => setHealth(null));
    refreshRuns().then((data) => {
      if (data.length > 0 && !selectedRunId) {
        setSelectedRunId(data[0].run_id);
      }
    });
    refreshGraphAndTraceability("");
    const timer = setInterval(() => {
      fetchHealth().then(setHealth).catch(() => setHealth(null));
    }, 15000);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!selectedRunId) {
      setActiveRun(null);
      setEvents([]);
      setFiles([]);
      return;
    }
    refreshRunDetail(selectedRunId);

    let unsubscribe = () => {};
    let pollTimer: ReturnType<typeof setInterval> | undefined;

    unsubscribe = subscribeRunEvents(
      selectedRunId,
      (ev) => {
        setEvents((prev) => {
          const key = `${ev.timestamp}|${ev.event}|${ev.agent ?? ""}|${ev.iteration ?? ""}`;
          if (prev.some((p) => `${p.timestamp}|${p.event}|${p.agent ?? ""}|${p.iteration ?? ""}` === key)) {
            return prev;
          }
          return [...prev, ev];
        });
        refreshRunDetail(selectedRunId);
        refreshRuns();
      },
      () => {
        refreshRuns();
        refreshRunDetail(selectedRunId);
        refreshGraphAndTraceability();
      }
    );

    pollTimer = setInterval(async () => {
      const detail = await getRun(selectedRunId).catch(() => null);
      if (detail) {
        await Promise.all([refreshRunDetail(selectedRunId), refreshRuns()]);
        if (["completed", "failed_qa", "error", "stopped"].includes(detail.status)) {
          if (pollTimer) clearInterval(pollTimer);
          refreshGraphAndTraceability();
        }
      }
    }, 3000);

    return () => {
      unsubscribe();
      if (pollTimer) clearInterval(pollTimer);
    };
  }, [selectedRunId, watchEpoch, refreshRunDetail, refreshRuns, refreshGraphAndTraceability]);

  const handleCreateRun = async (payload: {
    prompt: string;
    project_name: string;
    target_language: string;
    target_framework: string;
    max_retries: number;
  }) => {
    setSubmitting(true);
    try {
      const res = await createRun(payload);
      await refreshRuns();
      setSelectedRunId(res.run_id);
      setEvents([]);
      setFiles([]);
      setTab("pipeline");
    } finally {
      setSubmitting(false);
    }
  };

  const handlePauseRun = async (runId: string) => {
    setBusyAction("pause");
    try {
      await pauseRun(runId);
      await Promise.all([refreshRunDetail(runId), refreshRuns()]);
    } catch (err) {
      window.alert(err instanceof Error ? err.message : "Failed to pause run.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleStopRun = async (runId: string) => {
    setBusyAction("stop");
    try {
      await stopRun(runId);
      await Promise.all([refreshRunDetail(runId), refreshRuns()]);
    } catch (err) {
      window.alert(err instanceof Error ? err.message : "Failed to stop run.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleResumeRun = async (runId: string) => {
    setBusyAction("resume");
    try {
      await resumeRun(runId);
      await Promise.all([refreshRunDetail(runId), refreshRuns()]);
      setWatchEpoch((n) => n + 1);
      setTab("pipeline");
    } catch (err) {
      window.alert(err instanceof Error ? err.message : "Failed to resume run.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleRebuildRun = async (runId: string) => {
    setBusyAction("rebuild");
    try {
      const res = await rebuildRun(runId);
      await refreshRuns();
      setEvents([]);
      setFiles([]);
      setSelectedRunId(res.run_id);
      setTab("pipeline");
    } catch (err) {
      window.alert(err instanceof Error ? err.message : "Failed to rebuild run.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleDeleteRunById = async (runId: string) => {
    if (!window.confirm(`Delete run ${runId} and its saved artifacts?`)) return;
    setBusyAction("delete");
    try {
      await deleteRun(runId);
      const updated = await refreshRuns();
      if (selectedRunId === runId) {
        setSelectedRunId(updated.length > 0 ? updated[0].run_id : null);
      }
    } catch (err) {
      window.alert(err instanceof Error ? err.message : "Failed to delete run.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleDeleteRun = async (runId: string, e: React.MouseEvent) => {
    e.stopPropagation();
    await handleDeleteRunById(runId);
  };

  const handleClearRuns = async () => {
    if (!window.confirm("Delete all non-active run history and saved artifacts?")) return;
    try {
      await clearRuns();
      const updated = await refreshRuns();
      setSelectedRunId(updated.length > 0 ? updated[0].run_id : null);
    } catch (err) {
      window.alert(err instanceof Error ? err.message : "Failed to clear run history.");
    }
  };

  const handleRagSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!ragQuery.trim()) return;
    setRagLoading(true);
    try {
      const res = await searchRag(ragQuery.trim(), "all", 6);
      setRagHits(res.results);
    } finally {
      setRagLoading(false);
    }
  };

  const statusPill = (label: string, status?: string) => {
    const ok = status === "ok";
    return (
      <span
        className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium ${
          ok
            ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
            : "border-rose-500/40 bg-rose-500/10 text-rose-300"
        }`}
      >
        <span className={`h-1.5 w-1.5 rounded-full ${ok ? "bg-emerald-400" : "bg-rose-400"}`} />
        {label}: {ok ? "Online" : "Offline"}
      </span>
    );
  };

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      {/* Header */}
      <header className="sticky top-0 z-20 border-b border-slate-800 bg-slate-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-3 px-5 py-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-600/20 text-indigo-400 ring-1 ring-indigo-500/40">
              <Bot className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-sm font-bold tracking-tight text-white">
                Multi-Agent AI Software Engineering Assistant
              </h1>
              <p className="text-[11px] text-slate-400">
                CrewAI · Neo4j Knowledge Graph · ChromaDB RAG · Docker Sandbox
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {statusPill("Neo4j", health?.services.neo4j.status)}
            {statusPill("ChromaDB", health?.services.chromadb.status)}
            {health?.config.llm && (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] text-slate-300">
                <Database className="h-3 w-3 text-indigo-400" />
                {health.config.llm.provider}/{health.config.llm.model}
              </span>
            )}
          </div>
        </div>
      </header>

      <main className="mx-auto grid max-w-[1440px] grid-cols-1 gap-5 px-5 py-5 lg:grid-cols-12">
        {/* Runs Sidebar */}
        <aside className="space-y-3 lg:col-span-3">
          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
            <div className="mb-3 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                <History className="h-3.5 w-3.5" />
                Run History ({runs.length})
              </div>
              {runs.length > 0 && (
                <button
                  type="button"
                  onClick={handleClearRuns}
                  title="Delete all finished run history"
                  className="inline-flex items-center gap-1 rounded-md border border-slate-700 px-2 py-0.5 text-[10px] font-medium text-slate-400 transition hover:border-rose-500/50 hover:bg-rose-500/10 hover:text-rose-300"
                >
                  <Trash2 className="h-3 w-3" />
                  Clear
                </button>
              )}
            </div>
            {runs.length === 0 ? (
              <p className="text-xs text-slate-500">No runs yet. Submit your first feature request →</p>
            ) : (
              <div className="max-h-[600px] space-y-2 overflow-y-auto pr-1">
                {runs.map((r) => {
                  const active = r.run_id === selectedRunId;
                  const isRunning = ["running", "pending", "pausing", "paused", "stopping"].includes(r.status);
                  return (
                    <div
                      key={r.run_id}
                      role="button"
                      tabIndex={0}
                      onClick={() => setSelectedRunId(r.run_id)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          setSelectedRunId(r.run_id);
                        }
                      }}
                      className={`group w-full cursor-pointer rounded-lg border p-2.5 text-left transition ${
                        active
                          ? "border-indigo-500/60 bg-indigo-500/10"
                          : "border-slate-800 bg-slate-950/60 hover:border-slate-700"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate font-mono text-[11px] font-semibold text-white">
                          {r.project_name}
                        </span>
                        <div className="flex items-center gap-1.5">
                          <span
                            className={`rounded-full px-1.5 py-0.5 text-[9px] font-semibold uppercase ${
                              r.status === "completed"
                                ? "bg-emerald-500/15 text-emerald-300"
                                : r.status === "pausing" || r.status === "paused"
                                  ? "bg-sky-500/15 text-sky-300"
                                  : r.status === "stopping" || r.status === "stopped"
                                    ? "bg-amber-500/15 text-amber-300"
                                    : isRunning
                                      ? "bg-indigo-500/15 text-indigo-300"
                                      : "bg-rose-500/15 text-rose-300"
                            }`}
                          >
                            {r.status}
                          </span>
                          <button
                            type="button"
                            disabled={isRunning}
                            onClick={(e) => handleDeleteRun(r.run_id, e)}
                            title={isRunning ? "Cannot delete an active run" : `Delete ${r.run_id}`}
                            className="rounded p-0.5 text-slate-500 transition hover:bg-rose-500/15 hover:text-rose-300 disabled:cursor-not-allowed disabled:opacity-30"
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        </div>
                      </div>
                      <p className="mt-1 line-clamp-2 text-[11px] text-slate-400">{r.prompt}</p>
                      <div className="mt-1.5 font-mono text-[10px] text-slate-500">{r.run_id}</div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </aside>

        {/* Main Workspace */}
        <section className="space-y-5 lg:col-span-9">
          <RequestForm submitting={submitting} onSubmit={handleCreateRun} />

          {/* Navigation Tabs */}
          <div className="flex flex-wrap gap-1.5 border-b border-slate-800 pb-2">
            {(
              [
                { key: "pipeline", label: "Agent Pipeline", icon: Activity },
                { key: "files", label: `Generated Files (${files.length})`, icon: FileCode2 },
                { key: "tests", label: "Tests & Traceability", icon: ShieldCheck },
                { key: "graph", label: "Knowledge Graph", icon: GitGraph },
                { key: "rag", label: "RAG Search", icon: Search },
              ] as const
            ).map(({ key, label, icon: Icon }) => (
              <button
                key={key}
                onClick={() => {
                  setTab(key);
                  if (key === "graph" || key === "tests") {
                    refreshGraphAndTraceability();
                  }
                }}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  tab === key
                    ? "bg-indigo-600 text-white"
                    : "text-slate-400 hover:bg-slate-800 hover:text-slate-200"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {label}
              </button>
            ))}
          </div>

          {tab === "pipeline" && (
            <AgentPipeline
              run={activeRun}
              events={events}
              busyAction={busyAction}
              onPause={handlePauseRun}
              onStop={handleStopRun}
              onResume={handleResumeRun}
              onRebuild={handleRebuildRun}
              onDelete={handleDeleteRunById}
            />
          )}
          {tab === "files" && <FilesViewer runId={selectedRunId} files={files} />}
          {tab === "tests" && (
            <TestReportView
              run={activeRun}
              traceability={traceability}
              coveragePct={coveragePct}
            />
          )}
          {tab === "graph" && (
            <KnowledgeGraphView
              subgraph={subgraph}
              onRefresh={() => refreshGraphAndTraceability()}
              scopeRunId={graphScope}
              onScopeChange={(scope) => {
                setGraphScope(scope);
                refreshGraphAndTraceability(scope);
              }}
              activeRunId={selectedRunId}
            />
          )}
          {tab === "rag" && (
            <div className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/70 p-5">
              <form onSubmit={handleRagSearch} className="flex gap-2">
                <input
                  value={ragQuery}
                  onChange={(e) => setRagQuery(e.target.value)}
                  placeholder="Semantic search across requirements, code, and docs..."
                  className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3.5 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
                />
                <button
                  type="submit"
                  disabled={ragLoading}
                  className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
                >
                  {ragLoading ? "Searching..." : "Search"}
                </button>
              </form>
              <div className="space-y-2.5">
                {ragHits.length === 0 ? (
                  <p className="text-xs text-slate-500">Run a query to inspect ChromaDB semantic matches.</p>
                ) : (
                  ragHits.map((hit) => (
                    <div
                      key={hit.chunk_id}
                      className="rounded-lg border border-slate-800 bg-slate-950 p-3 text-xs"
                    >
                      <div className="flex items-center justify-between text-[11px]">
                        <span className="font-mono text-indigo-300">
                          {String(hit.metadata.source || hit.collection)}
                        </span>
                        <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-emerald-300">
                          score {hit.score.toFixed(2)}
                        </span>
                      </div>
                      <pre className="mt-2 whitespace-pre-wrap font-mono text-[11px] text-slate-300">
                        {hit.text}
                      </pre>
                    </div>
                  ))
                )}
              </div>
            </div>
          )}
        </section>
      </main>
    </div>
  );
}
