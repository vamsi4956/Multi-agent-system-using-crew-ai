import React from "react";
import { AlertTriangle, CheckCircle2, ShieldCheck, XCircle } from "lucide-react";
import type { RunDetail, TraceabilityRow } from "../types";

interface TestReportViewProps {
  run: RunDetail | null;
  traceability: TraceabilityRow[];
  coveragePct: number;
}

export const TestReportView: React.FC<TestReportViewProps> = ({
  run,
  traceability,
  coveragePct,
}) => {
  const report = run?.qa?.report;

  return (
    <div className="space-y-5">
      {/* QA Sandbox Report */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
        <div className="mb-4 flex items-center justify-between">
          <div className="flex items-center gap-2">
            {report?.passed ? (
              <CheckCircle2 className="h-5 w-5 text-emerald-400" />
            ) : report ? (
              <XCircle className="h-5 w-5 text-rose-400" />
            ) : (
              <ShieldCheck className="h-5 w-5 text-slate-500" />
            )}
            <h3 className="text-base font-semibold text-white">Docker Sandbox Test Report</h3>
          </div>
          {report && (
            <span
              className={`rounded-full px-3 py-1 text-xs font-semibold ${
                report.passed
                  ? "bg-emerald-500/15 text-emerald-300"
                  : "bg-rose-500/15 text-rose-300"
              }`}
            >
              {report.passed ? "ALL TESTS PASSED" : "TESTS FAILED"}
            </span>
          )}
        </div>

        {!report ? (
          <p className="text-sm text-slate-400">No pytest execution report recorded for this run yet.</p>
        ) : (
          <>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div className="rounded-lg border border-slate-800 bg-slate-950 p-3">
                <div className="text-xs text-slate-400">Total Tests</div>
                <div className="mt-1 text-xl font-semibold text-white">{report.total_tests}</div>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950 p-3">
                <div className="text-xs text-slate-400">Passed</div>
                <div className="mt-1 text-xl font-semibold text-emerald-400">{report.passed_count}</div>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950 p-3">
                <div className="text-xs text-slate-400">Failed</div>
                <div className="mt-1 text-xl font-semibold text-rose-400">{report.failed_count}</div>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950 p-3">
                <div className="text-xs text-slate-400">Code Coverage</div>
                <div className="mt-1 text-xl font-semibold text-indigo-300">
                  {report.coverage_pct.toFixed(1)}%
                </div>
                <div className="mt-2 h-1.5 w-full rounded bg-slate-800">
                  <div
                    className="h-1.5 rounded bg-indigo-500"
                    style={{ width: `${Math.min(100, report.coverage_pct)}%` }}
                  />
                </div>
              </div>
            </div>

            {report.failures.length > 0 && (
              <div className="mt-4 space-y-2">
                <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-rose-300">
                  <AlertTriangle className="h-3.5 w-3.5" />
                  Failure Breakdown Sent to Developer Agent
                </div>
                {report.failures.map((f, i) => (
                  <div
                    key={`${f.test_name}-${i}`}
                    className="rounded-lg border border-rose-500/30 bg-rose-500/5 p-3 text-xs"
                  >
                    <div className="font-mono font-semibold text-rose-200">
                      {f.file_path ? `${f.file_path}::` : ""}
                      {f.test_name}
                    </div>
                    <div className="mt-1 text-slate-300">{f.message}</div>
                    {f.suggested_fix && (
                      <div className="mt-1 text-amber-300">Fix hint: {f.suggested_fix}</div>
                    )}
                  </div>
                ))}
              </div>
            )}

            {report.logs && (
              <pre className="mt-4 max-h-56 overflow-auto rounded-lg border border-slate-800 bg-slate-950 p-3 font-mono text-[11px] text-slate-300">
                {report.logs}
              </pre>
            )}
          </>
        )}
      </div>

      {/* Requirement-to-Test Traceability Matrix */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
        <div className="mb-3 flex items-center justify-between">
          <h3 className="text-base font-semibold text-white">Traceability Matrix</h3>
          <span className="rounded-full bg-indigo-500/15 px-3 py-1 text-xs font-medium text-indigo-300">
            Verified Coverage: {coveragePct.toFixed(1)}%
          </span>
        </div>

        {traceability.length === 0 ? (
          <p className="text-sm text-slate-400">
            No Requirement nodes found in Neo4j yet. Run a feature request or seed Phase 1 demo data.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-800 text-slate-400">
                  <th className="py-2 pr-4">Requirement</th>
                  <th className="py-2 pr-4">Services</th>
                  <th className="py-2 pr-4">Endpoints</th>
                  <th className="py-2 pr-4">Functions</th>
                  <th className="py-2 pr-4">Passing Tests</th>
                  <th className="py-2">Status</th>
                </tr>
              </thead>
              <tbody>
                {traceability.map((row) => (
                  <tr key={row.requirement_id} className="border-b border-slate-800/50 last:border-0">
                    <td className="py-2.5 pr-4">
                      <div className="font-mono font-semibold text-indigo-300">
                        {row.requirement_id}
                      </div>
                      <div className="text-slate-400">{row.requirement_title}</div>
                    </td>
                    <td className="py-2.5 pr-4 font-mono text-slate-300">
                      {row.services.join(", ") || "—"}
                    </td>
                    <td className="py-2.5 pr-4 font-mono text-slate-300">
                      {row.endpoints.join(", ") || "—"}
                    </td>
                    <td className="py-2.5 pr-4 font-mono text-slate-300">
                      {row.functions.join(", ") || "—"}
                    </td>
                    <td className="py-2.5 pr-4 font-mono text-emerald-300">
                      {row.passing_tests.join(", ") || "—"}
                    </td>
                    <td className="py-2.5">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                          row.is_verified
                            ? "bg-emerald-500/15 text-emerald-300"
                            : "bg-amber-500/15 text-amber-300"
                        }`}
                      >
                        {row.is_verified ? "VERIFIED" : "UNVERIFIED"}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};
