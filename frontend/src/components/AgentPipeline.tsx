import React, { useEffect, useState } from "react";
import {
  CheckCircle2,
  Circle,
  Loader2,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  Square,
  Trash2,
  XCircle,
} from "lucide-react";
import type { AgentStepStatus, RunDetail, RunEvent } from "../types";

const PIPELINE_ORDER = [
  { key: "requirements", label: "Requirements", role: "Product Owner" },
  { key: "architect", label: "Architect", role: "System Architect" },
  { key: "developer", label: "Developer", role: "Senior Engineer" },
  { key: "qa", label: "QA Agent", role: "Test Engineer" },
  { key: "devops_docs", label: "DevOps & Docs", role: "Release Engineer" },
];

interface AgentPipelineProps {
  run: RunDetail | null;
  events: RunEvent[];
  busyAction?: "pause" | "stop" | "resume" | "rebuild" | "delete" | null;
  onPause?: (runId: string) => void;
  onStop?: (runId: string) => void;
  onResume?: (runId: string) => void;
  onRebuild?: (runId: string) => void;
  onDelete?: (runId: string) => void;
}

function getLatestStep(steps: AgentStepStatus[], key: string): AgentStepStatus | undefined {
  for (let i = steps.length - 1; i >= 0; i -= 1) {
    if (steps[i].agent === key) return steps[i];
  }
  return undefined;
}

function secondsSince(iso?: string, nowMs?: number): number {
  if (!iso) return 0;
  const parsed = Date.parse(iso);
  if (Number.isNaN(parsed)) return 0;
  return Math.max(0, ((nowMs ?? Date.now()) - parsed) / 1000);
}

export const AgentPipeline: React.FC<AgentPipelineProps> = ({
  run,
  events,
  busyAction = null,
  onPause,
  onStop,
  onResume,
  onRebuild,
  onDelete,
}) => {
  const [nowMs, setNowMs] = useState<number>(() => Date.now());
  const isPausing = run?.status === "pausing";
  const isPaused = run?.status === "paused";
  const isStopping = run?.status === "stopping";
  const isRunning = run?.status === "running" || run?.status === "pending";
  const isActive = isRunning || isPausing || isStopping;
  const canPause = isRunning || isPausing;
  const canStop = isRunning || isPausing || isPaused || isStopping;
  const canResume = run ? ["paused", "stopped", "error", "failed_qa"].includes(run.status) : false;
  const canRebuild = run ? ["completed", "paused", "stopped", "error", "failed_qa"].includes(run.status) : false;
  const canDelete = run ? !(isActive || isPaused) : false;

  useEffect(() => {
    if (!isActive) return;
    setNowMs(Date.now());
    const id = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(id);
  }, [isActive, run?.run_id]);

  if (!run) {
    return (
      <div className="rounded-xl border border-dashed border-slate-700 bg-slate-900/40 p-10 text-center text-sm text-slate-400">
        Submit a feature request or select a previous run to monitor live agent progress.
      </div>
    );
  }

  const liveElapsed = isActive ? secondsSince(run.started_at, nowMs) : (run.duration_seconds ?? 0);
  const activeStep = (run.steps || []).slice().reverse().find((s) => s.status === "running");
  const lastEvent = events.length > 0 ? events[events.length - 1] : undefined;

  const statusBadgeClass =
    run.status === "completed"
      ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
      : run.status === "pausing" || run.status === "paused"
        ? "border-sky-500/40 bg-sky-500/10 text-sky-300"
        : run.status === "stopping" || run.status === "stopped"
          ? "border-amber-500/40 bg-amber-500/10 text-amber-300"
          : isRunning
            ? "border-indigo-500/40 bg-indigo-500/10 text-indigo-300"
            : "border-rose-500/40 bg-rose-500/10 text-rose-300";

  return (
    <div className="space-y-5">
      {/* Contextual Job Control Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/70 px-4 py-3">
        <div className="flex min-w-0 flex-wrap items-center gap-2.5">
          <span className="truncate font-mono text-xs font-semibold text-white">
            {run.project_name}
          </span>
          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${statusBadgeClass}`}
          >
            {isActive && <Loader2 className="h-2.5 w-2.5 animate-spin" />}
            {run.status}
          </span>
          <span className="font-mono text-[11px] text-slate-500">{run.run_id}</span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {canPause && onPause && (
            <button
              type="button"
              disabled={isPausing || busyAction === "pause"}
              onClick={() => onPause(run.run_id)}
              title="Pause after the current agent step finishes"
              className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/10 px-3 py-1.5 text-xs font-medium text-sky-200 transition hover:bg-sky-500/20 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {isPausing || busyAction === "pause" ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Pause className="h-3.5 w-3.5" />
              )}
              {isPausing || busyAction === "pause" ? "Pausing..." : "Pause"}
            </button>
          )}

          {canResume && onResume && (
            <button
              type="button"
              disabled={busyAction !== null}
              onClick={() => onResume(run.run_id)}
              title={isPaused ? "Resume immediately where paused" : "Continue from the last saved checkpoint"}
              className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 text-xs font-medium text-emerald-200 transition hover:bg-emerald-500/25 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {busyAction === "resume" ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Play className="h-3.5 w-3.5" />
              )}
              Resume
            </button>
          )}

          {canStop && onStop && (
            <button
              type="button"
              disabled={isStopping || busyAction === "stop"}
              onClick={() => onStop(run.run_id)}
              title="Stop after the current agent step completes"
              className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-xs font-medium text-amber-200 transition hover:bg-amber-500/20 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {isStopping || busyAction === "stop" ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Square className="h-3 w-3 fill-current" />
              )}
              {isStopping || busyAction === "stop" ? "Stopping..." : "Stop"}
            </button>
          )}

          {canRebuild && onRebuild && (
            <button
              type="button"
              disabled={busyAction !== null}
              onClick={() => onRebuild(run.run_id)}
              title="Start a fresh run with the same prompt and settings"
              className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3 py-1.5 text-xs font-medium text-indigo-200 transition hover:bg-indigo-500/25 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {busyAction === "rebuild" ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <RotateCcw className="h-3.5 w-3.5" />
              )}
              Rebuild
            </button>
          )}

          {canDelete && onDelete && (
            <button
              type="button"
              disabled={busyAction !== null}
              onClick={() => onDelete(run.run_id)}
              title="Delete this run and its saved artifacts"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs font-medium text-slate-400 transition hover:border-rose-500/50 hover:bg-rose-500/10 hover:text-rose-300 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Trash2 className="h-3.5 w-3.5" />
              Delete
            </button>
          )}
        </div>
      </div>

      {/* Run Summary KPI Row */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Run Status</div>
          <div className="mt-1 text-lg font-semibold uppercase tracking-wide text-white">
            {run.status}
          </div>
          <div className="text-xs text-slate-500">{run.run_id}</div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Feedback Iterations</div>
          <div className="mt-1 text-lg font-semibold text-white">
            {run.iterations} <span className="text-sm font-normal text-slate-500">/ {run.max_retries}</span>
          </div>
          <div className="text-xs text-slate-500">QA → Developer loop</div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Graph Commits</div>
          <div className="mt-1 text-lg font-semibold text-emerald-400">
            {run.graph_commits?.nodes ?? 0} nodes · {run.graph_commits?.edges ?? 0} edges
          </div>
          <div className="text-xs text-slate-500">Neo4j semantic memory</div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Elapsed Time</div>
          <div className="mt-1 text-lg font-semibold text-white">
            {liveElapsed.toFixed(isActive ? 0 : 2)}s
          </div>
          <div className="text-xs text-slate-500">
            Coverage: {(run.metrics?.coverage_pct ?? 0).toFixed(1)}%
          </div>
        </div>
      </div>

      {/* 5-Agent Progress Cards */}
      <div className="grid grid-cols-1 gap-3 md:grid-cols-5">
        {PIPELINE_ORDER.map((stage) => {
          const step = getLatestStep(run.steps || [], stage.key);
          const status = step?.status ?? "pending";
          const borderClass =
            status === "completed"
              ? "border-emerald-500/40 bg-emerald-500/5"
              : status === "running"
                ? "border-indigo-500/60 bg-indigo-500/10"
                : status === "failed"
                  ? "border-rose-500/50 bg-rose-500/10"
                  : "border-slate-800 bg-slate-900/60";

          return (
            <div key={stage.key} className={`rounded-xl border p-4 transition ${borderClass}`}>
              <div className="flex items-center justify-between">
                {status === "completed" && <CheckCircle2 className="h-5 w-5 text-emerald-400" />}
                {status === "running" && <Loader2 className="h-5 w-5 animate-spin text-indigo-400" />}
                {status === "failed" && <XCircle className="h-5 w-5 text-rose-400" />}
                {status === "pending" && <Circle className="h-5 w-5 text-slate-600" />}
                {step && step.iteration > 1 && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-2 py-0.5 text-[10px] font-medium text-amber-300">
                    <RefreshCw className="h-2.5 w-2.5" /> iter {step.iteration}
                  </span>
                )}
              </div>
              <div className="mt-3 text-sm font-semibold text-white">{stage.label}</div>
              <div className="text-xs text-slate-400">{stage.role}</div>
              <div className="mt-2 line-clamp-2 text-[11px] text-slate-300">
                {step?.error || step?.summary || (status === "running" ? "Working..." : "Waiting...")}
              </div>
              {status === "running" && step?.started_at ? (
                <div className="mt-2 text-[10px] text-indigo-300">
                  Running · {secondsSince(step.started_at, nowMs).toFixed(0)}s
                </div>
              ) : step && step.duration_seconds > 0 ? (
                <div className="mt-2 text-[10px] text-slate-500">{step.duration_seconds.toFixed(2)}s</div>
              ) : null}
            </div>
          );
        })}
      </div>

      {/* Live Event Audit Log */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/70">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 px-4 py-2.5 text-xs">
          <span className="font-semibold uppercase tracking-wider text-slate-400">
            Live Event Stream ({events.length})
          </span>
          {isActive && (
            <span className="inline-flex items-center gap-1.5 text-[11px] text-indigo-300">
              <Loader2 className="h-3 w-3 animate-spin" />
              {activeStep
                ? `Waiting on ${activeStep.agent} (${secondsSince(activeStep.started_at, nowMs).toFixed(0)}s)`
                : lastEvent?.message || "Initializing pipeline..."}
            </span>
          )}
        </div>
        <div className="max-h-64 overflow-y-auto p-3 font-mono text-xs">
          {events.length === 0 ? (
            <div className="p-2 text-slate-500">No events recorded yet.</div>
          ) : (
            events.map((ev, idx) => (
              <div
                key={`${ev.timestamp}-${idx}`}
                className="flex items-start gap-3 border-b border-slate-800/50 py-1.5 last:border-0"
              >
                <span className="shrink-0 text-slate-500">
                  {new Date(ev.timestamp).toLocaleTimeString()}
                </span>
                <span
                  className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                    ev.event.includes("fail") || ev.event.includes("error")
                      ? "bg-rose-500/20 text-rose-300"
                      : ev.event.includes("pass") || ev.event.includes("completed")
                        ? "bg-emerald-500/20 text-emerald-300"
                        : "bg-indigo-500/20 text-indigo-300"
                  }`}
                >
                  {ev.event}
                </span>
                <span className="text-slate-300">
                  {ev.agent ? `[${ev.agent}${ev.iteration ? ` #${ev.iteration}` : ""}] ` : ""}
                  {ev.message || ev.summary || ev.error || ev.status || ""}
                </span>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
};
