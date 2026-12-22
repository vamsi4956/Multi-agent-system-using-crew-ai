import React, { useEffect, useMemo, useRef, useState } from "react";
import { GitBranch, RefreshCw, RotateCcw, ZoomIn, ZoomOut } from "lucide-react";
import { analyzeImpact } from "../api";
import type { GraphNode, ImpactAnalysisResult, Subgraph } from "../types";

const LABEL_COLORS: Record<string, string> = {
  Requirement: "#6366f1",
  UserStory: "#8b5cf6",
  Service: "#0ea5e9",
  APIEndpoint: "#06b6d4",
  DatabaseModel: "#f59e0b",
  Function: "#10b981",
  File: "#64748b",
  Library: "#475569",
  TestCase: "#22c55e",
  Document: "#ec4899",
};

const LAYER_ORDER: Record<string, number> = {
  Requirement: 0,
  UserStory: 0,
  Service: 1,
  DatabaseModel: 1,
  APIEndpoint: 2,
  Function: 3,
  File: 4,
  Library: 4,
  TestCase: 5,
  Document: 5,
};

interface KnowledgeGraphViewProps {
  subgraph: Subgraph;
  onRefresh: () => void;
  scopeRunId: string;
  onScopeChange: (scope: string) => void;
  activeRunId: string | null;
}

interface Point {
  x: number;
  y: number;
}

export const KnowledgeGraphView: React.FC<KnowledgeGraphViewProps> = ({
  subgraph,
  onRefresh,
  scopeRunId,
  onScopeChange,
  activeRunId,
}) => {
  const [positions, setPositions] = useState<Record<string, Point>>({});
  const [selectedNode, setSelectedNode] = useState<GraphNode | null>(null);
  const [impact, setImpact] = useState<ImpactAnalysisResult | null>(null);
  const [impactError, setImpactError] = useState<string | null>(null);
  const [impactLoading, setImpactLoading] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [draggingId, setDraggingId] = useState<string | null>(null);
  const svgRef = useRef<SVGSVGElement | null>(null);

  // Layered initial layout matching Requirement -> Service -> Endpoint -> Function -> TestCase.
  useEffect(() => {
    const layers = new Map<number, GraphNode[]>();
    subgraph.nodes.forEach((node) => {
      const layer = LAYER_ORDER[node.label] ?? 3;
      const list = layers.get(layer) ?? [];
      list.push(node);
      layers.set(layer, list);
    });

    const next: Record<string, Point> = {};
    Array.from(layers.entries())
      .sort(([a], [b]) => a - b)
      .forEach(([layer, list]) => {
        const x = 110 + layer * 175;
        const startY = 85;
        const gap = list.length > 1 ? Math.min(110, 420 / (list.length - 1)) : 0;
        list.forEach((node, idx) => {
          next[node.id] = { x, y: list.length === 1 ? 250 : startY + idx * gap };
        });
      });
    setPositions(next);
  }, [subgraph]);

  const impactedIds = useMemo(() => {
    if (!impact) return new Set<string>();
    const ids = new Set<string>([impact.root_id]);
    [
      impact.user_stories,
      impact.services,
      impact.endpoints,
      impact.database_models,
      impact.functions,
      impact.files,
      impact.test_cases,
      impact.documents,
    ].forEach((bucket) => bucket.forEach((n) => ids.add(n.id)));
    return ids;
  }, [impact]);

  const handleRunImpact = async (nodeId: string) => {
    setImpactLoading(true);
    setImpactError(null);
    try {
      const res = await analyzeImpact(nodeId, 6);
      setImpact(res);
    } catch (err) {
      setImpactError(err instanceof Error ? err.message : "Impact analysis failed.");
    } finally {
      setImpactLoading(false);
    }
  };

  const handlePointerMove = (e: React.PointerEvent<SVGSVGElement>) => {
    if (!draggingId || !svgRef.current) return;
    const rect = svgRef.current.getBoundingClientRect();
    const x = (e.clientX - rect.left) / zoom;
    const y = (e.clientY - rect.top) / zoom;
    setPositions((prev) => ({ ...prev, [draggingId]: { x, y } }));
  };

  return (
    <div className="space-y-4">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/70 px-4 py-3">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="font-semibold text-white">Scope:</span>
          <button
            onClick={() => onScopeChange("")}
            className={`rounded-lg px-2.5 py-1 ${
              scopeRunId === ""
                ? "bg-indigo-600 text-white"
                : "border border-slate-700 text-slate-300 hover:bg-slate-800"
            }`}
          >
            All Nodes
          </button>
          {activeRunId && (
            <button
              onClick={() => onScopeChange(activeRunId)}
              className={`rounded-lg px-2.5 py-1 ${
                scopeRunId === activeRunId
                  ? "bg-indigo-600 text-white"
                  : "border border-slate-700 text-slate-300 hover:bg-slate-800"
              }`}
            >
              Active Run ({activeRunId})
            </button>
          )}
          <span className="ml-2 text-slate-400">
            {subgraph.nodes.length} nodes · {subgraph.edges.length} edges
          </span>
        </div>

        <div className="flex items-center gap-1.5">
          <button
            onClick={() => setZoom((z) => Math.max(0.5, Number((z - 0.1).toFixed(1))))}
            className="rounded-lg border border-slate-700 p-1.5 text-slate-300 hover:bg-slate-800"
            title="Zoom out"
          >
            <ZoomOut className="h-4 w-4" />
          </button>
          <span className="w-10 text-center text-xs text-slate-400">{Math.round(zoom * 100)}%</span>
          <button
            onClick={() => setZoom((z) => Math.min(2, Number((z + 0.1).toFixed(1))))}
            className="rounded-lg border border-slate-700 p-1.5 text-slate-300 hover:bg-slate-800"
            title="Zoom in"
          >
            <ZoomIn className="h-4 w-4" />
          </button>
          <button
            onClick={() => {
              setZoom(1);
              setImpact(null);
            }}
            className="rounded-lg border border-slate-700 p-1.5 text-slate-300 hover:bg-slate-800"
            title="Reset view & impact highlight"
          >
            <RotateCcw className="h-4 w-4" />
          </button>
          <button
            onClick={onRefresh}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1.5 text-xs text-slate-200 hover:bg-slate-800"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        {/* Interactive Graph Canvas */}
        <div className="relative overflow-auto rounded-xl border border-slate-800 bg-slate-950 lg:col-span-2">
          {subgraph.nodes.length === 0 ? (
            <div className="flex h-[480px] items-center justify-center px-6 text-center text-sm text-slate-400">
              Knowledge Graph is empty. Seed Phase 1 demo data or run a feature request to populate nodes.
            </div>
          ) : (
            <svg
              ref={svgRef}
              width={Math.max(960, 1100 * zoom)}
              height={Math.max(500, 520 * zoom)}
              onPointerMove={handlePointerMove}
              onPointerUp={() => setDraggingId(null)}
              onPointerLeave={() => setDraggingId(null)}
              className="select-none"
            >
              <defs>
                <marker
                  id="arrow"
                  viewBox="0 0 10 10"
                  refX="26"
                  refY="5"
                  markerWidth="6"
                  markerHeight="6"
                  orient="auto-start-reverse"
                >
                  <path d="M 0 0 L 10 5 L 0 10 z" fill="#64748b" />
                </marker>
                <marker
                  id="arrow-impact"
                  viewBox="0 0 10 10"
                  refX="26"
                  refY="5"
                  markerWidth="6"
                  markerHeight="6"
                  orient="auto-start-reverse"
                >
                  <path d="M 0 0 L 10 5 L 0 10 z" fill="#f59e0b" />
                </marker>
              </defs>

              <g transform={`scale(${zoom})`}>
                {/* Edges */}
                {subgraph.edges.map((edge, idx) => {
                  const src = positions[edge.source_id];
                  const dst = positions[edge.target_id];
                  if (!src || !dst) return null;
                  const highlighted =
                    impact !== null &&
                    impactedIds.has(edge.source_id) &&
                    impactedIds.has(edge.target_id);
                  const midX = (src.x + dst.x) / 2;
                  const midY = (src.y + dst.y) / 2;
                  return (
                    <g key={edge.id || idx}>
                      <line
                        x1={src.x}
                        y1={src.y}
                        x2={dst.x}
                        y2={dst.y}
                        stroke={highlighted ? "#f59e0b" : "#334155"}
                        strokeWidth={highlighted ? 2.5 : 1.5}
                        markerEnd={highlighted ? "url(#arrow-impact)" : "url(#arrow)"}
                      />
                      <text
                        x={midX}
                        y={midY - 5}
                        textAnchor="middle"
                        className="fill-slate-400 text-[9px] font-medium"
                      >
                        {edge.type}
                      </text>
                    </g>
                  );
                })}

                {/* Nodes */}
                {subgraph.nodes.map((node) => {
                  const pos = positions[node.id];
                  if (!pos) return null;
                  const color = LABEL_COLORS[node.label] || "#64748b";
                  const isSelected = selectedNode?.id === node.id;
                  const isImpacted = impact !== null && impactedIds.has(node.id);
                  const dimmed = impact !== null && !isImpacted;
                  const displayName = String(
                    node.properties.name || node.properties.title || node.properties.path || node.id
                  );

                  return (
                    <g
                      key={node.id}
                      transform={`translate(${pos.x}, ${pos.y})`}
                      style={{ cursor: "grab", opacity: dimmed ? 0.25 : 1 }}
                      onPointerDown={() => setDraggingId(node.id)}
                      onClick={() => {
                        setSelectedNode(node);
                        setImpactError(null);
                      }}
                    >
                      <circle
                        r={isSelected || isImpacted ? 22 : 18}
                        fill={color}
                        fillOpacity={0.22}
                        stroke={isImpacted ? "#f59e0b" : isSelected ? "#fff" : color}
                        strokeWidth={isSelected || isImpacted ? 3 : 2}
                      />
                      <text
                        y={3}
                        textAnchor="middle"
                        className="fill-white text-[9px] font-bold"
                      >
                        {node.label.slice(0, 3).toUpperCase()}
                      </text>
                      <text
                        y={33}
                        textAnchor="middle"
                        className="fill-slate-200 text-[10px] font-medium"
                      >
                        {displayName.length > 20 ? `${displayName.slice(0, 18)}…` : displayName}
                      </text>
                      <text
                        y={44}
                        textAnchor="middle"
                        className="fill-slate-500 text-[8px] font-mono"
                      >
                        {node.id}
                      </text>
                    </g>
                  );
                })}
              </g>
            </svg>
          )}
        </div>

        {/* Node Inspector & Impact Analysis */}
        <div className="space-y-4">
          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
            <h3 className="text-sm font-semibold text-white">Node Inspector</h3>
            {!selectedNode ? (
              <p className="mt-2 text-xs text-slate-400">
                Click any node in the graph to inspect properties and run downstream impact analysis.
              </p>
            ) : (
              <div className="mt-3 space-y-3 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-mono font-semibold text-indigo-300">{selectedNode.id}</span>
                  <span
                    className="rounded-full px-2 py-0.5 text-[10px] font-semibold text-white"
                    style={{ backgroundColor: LABEL_COLORS[selectedNode.label] || "#475569" }}
                  >
                    {selectedNode.label}
                  </span>
                </div>
                <pre className="max-h-40 overflow-auto rounded-lg border border-slate-800 bg-slate-950 p-2.5 font-mono text-[11px] text-slate-300">
                  {JSON.stringify(selectedNode.properties, null, 2)}
                </pre>
                <button
                  onClick={() => handleRunImpact(selectedNode.id)}
                  disabled={impactLoading}
                  className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-amber-600 px-3 py-2 text-xs font-semibold text-white transition hover:bg-amber-500 disabled:opacity-50"
                >
                  <GitBranch className="h-3.5 w-3.5" />
                  {impactLoading ? "Analyzing..." : "Run Impact Analysis"}
                </button>
              </div>
            )}
            {impactError && (
              <p className="mt-2 rounded bg-rose-500/10 p-2 text-xs text-rose-300">{impactError}</p>
            )}
          </div>

          {impact && (
            <div className="rounded-xl border border-amber-500/40 bg-amber-500/5 p-4 text-xs">
              <div className="font-semibold text-amber-300">
                Impact of {impact.root_id} ({impact.total_impacted} artifacts)
              </div>
              <ul className="mt-2 space-y-1.5 text-slate-200">
                {impact.regeneration_plan.length === 0 ? (
                  <li className="text-slate-400">No downstream artifacts impacted.</li>
                ) : (
                  impact.regeneration_plan.map((step, idx) => (
                    <li key={idx} className="rounded bg-slate-950/70 px-2.5 py-1.5">
                      {idx + 1}. {step}
                    </li>
                  ))
                )}
              </ul>
            </div>
          )}

          {/* Legend */}
          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
            <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">
              Node Types
            </h4>
            <div className="flex flex-wrap gap-1.5">
              {Object.entries(LABEL_COLORS).map(([label, color]) => (
                <span
                  key={label}
                  className="inline-flex items-center gap-1 rounded-full border border-slate-800 bg-slate-950 px-2 py-0.5 text-[10px] text-slate-300"
                >
                  <span className="h-2 w-2 rounded-full" style={{ backgroundColor: color }} />
                  {label}
                </span>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
