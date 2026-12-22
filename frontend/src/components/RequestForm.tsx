import React, { useState } from "react";
import { Minus, Play, Plus } from "lucide-react";

interface RequestFormProps {
  submitting: boolean;
  onSubmit: (payload: {
    prompt: string;
    project_name: string;
    target_language: string;
    target_framework: string;
    max_retries: number;
  }) => Promise<void>;
}

export const RequestForm: React.FC<RequestFormProps> = ({ submitting, onSubmit }) => {
  const [prompt, setPrompt] = useState("");
  const [projectName, setProjectName] = useState("");
  const [language, setLanguage] = useState("python");
  const [framework, setFramework] = useState("fastapi");
  const [maxRetries, setMaxRetries] = useState(3);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (prompt.trim().length < 5) {
      setError("Please describe the feature in at least 5 characters.");
      return;
    }
    setError(null);
    try {
      await onSubmit({
        prompt: prompt.trim(),
        project_name: projectName.trim() || "generated-service",
        target_language: language,
        target_framework: framework,
        max_retries: maxRetries,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to submit run.");
    }
  };

  return (
    <form
      onSubmit={handleSubmit}
      className="rounded-xl border border-slate-800 bg-slate-900/70 p-5 shadow-sm"
    >
      <div className="mb-3 flex items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold text-white">New Feature Request</h2>
          <p className="text-xs text-slate-400">
            Triggers Requirements → Architect → Developer ↔ QA (Docker sandbox) → DevOps & Docs
          </p>
        </div>
      </div>

      <textarea
        value={prompt}
        onChange={(e) => setPrompt(e.target.value)}
        rows={3}
        placeholder="Describe the feature you want the multi-agent team to engineer..."
        className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
      />

      <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-4">
        <label className="text-xs text-slate-400">
          Project Name
          <input
            type="text"
            value={projectName}
            onChange={(e) => setProjectName(e.target.value)}
            placeholder="my-service"
            className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
          />
        </label>
        <label className="text-xs text-slate-400">
          Language
          <select
            value={language}
            onChange={(e) => setLanguage(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
          >
            <option value="python">Python 3.11</option>
            <option value="typescript">TypeScript</option>
          </select>
        </label>
        <label className="text-xs text-slate-400">
          Framework
          <select
            value={framework}
            onChange={(e) => setFramework(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
          >
            <option value="fastapi">FastAPI</option>
            <option value="flask">Flask</option>
            <option value="express">Express</option>
          </select>
        </label>
        <div className="text-xs text-slate-400">
          Max QA Retries
          <div className="mt-1 flex h-[34px] items-center justify-between overflow-hidden rounded-lg border border-slate-700 bg-slate-950 focus-within:border-indigo-500">
            <button
              type="button"
              onClick={() => setMaxRetries((n) => Math.max(1, n - 1))}
              disabled={maxRetries <= 1}
              aria-label="Decrease max QA retries"
              className="flex h-full w-9 items-center justify-center border-r border-slate-800 text-slate-300 transition hover:bg-slate-800 hover:text-white disabled:cursor-not-allowed disabled:opacity-35"
            >
              <Minus className="h-3.5 w-3.5" />
            </button>
            <input
              type="number"
              min={1}
              max={10}
              value={maxRetries}
              onChange={(e) => {
                const parsed = Number(e.target.value);
                if (!Number.isNaN(parsed)) {
                  setMaxRetries(Math.max(1, Math.min(10, Math.round(parsed))));
                }
              }}
              aria-label="Max QA retries"
              className="w-full bg-transparent text-center font-mono text-sm font-semibold tabular-nums text-white focus:outline-none"
            />
            <button
              type="button"
              onClick={() => setMaxRetries((n) => Math.min(10, n + 1))}
              disabled={maxRetries >= 10}
              aria-label="Increase max QA retries"
              className="flex h-full w-9 items-center justify-center border-l border-slate-800 text-slate-300 transition hover:bg-slate-800 hover:text-white disabled:cursor-not-allowed disabled:opacity-35"
            >
              <Plus className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>

      {error && (
        <p className="mt-3 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
          {error}
        </p>
      )}

      <div className="mt-4 flex justify-end">
        <button
          type="submit"
          disabled={submitting}
          className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white shadow transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
        >
          <Play className="h-4 w-4" />
          {submitting ? "Starting Run..." : "Run Multi-Agent Pipeline"}
        </button>
      </div>
    </form>
  );
};
