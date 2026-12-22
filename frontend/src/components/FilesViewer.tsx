import React, { useEffect, useState } from "react";
import { Check, Copy, Download, FileCode2, FolderOpen } from "lucide-react";
import { getDownloadUrl } from "../api";
import type { WorkspaceFile } from "../types";

interface FilesViewerProps {
  runId: string | null;
  files: WorkspaceFile[];
}

export const FilesViewer: React.FC<FilesViewerProps> = ({ runId, files }) => {
  const [selectedPath, setSelectedPath] = useState<string>("");
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (files.length > 0 && !files.some((f) => f.path === selectedPath)) {
      setSelectedPath(files[0].path);
    }
  }, [files, selectedPath]);

  const activeFile = files.find((f) => f.path === selectedPath);

  const handleCopy = async () => {
    if (!activeFile) return;
    await navigator.clipboard.writeText(activeFile.content);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  if (!runId) {
    return (
      <div className="rounded-xl border border-dashed border-slate-700 bg-slate-900/40 p-10 text-center text-sm text-slate-400">
        Select a run to inspect generated source code, tests, OpenAPI contracts, and DevOps configs.
      </div>
    );
  }

  return (
    <div className="overflow-hidden rounded-xl border border-slate-800 bg-slate-900/70">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 px-4 py-3">
        <div className="flex items-center gap-2 text-sm font-medium text-white">
          <FolderOpen className="h-4 w-4 text-indigo-400" />
          Generated Workspace ({files.length} files)
        </div>
        <a
          href={getDownloadUrl(runId)}
          className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-indigo-500"
        >
          <Download className="h-3.5 w-3.5" />
          Download ZIP
        </a>
      </div>

      {files.length === 0 ? (
        <div className="p-8 text-center text-sm text-slate-400">
          No workspace files generated for this run yet.
        </div>
      ) : (
        <div className="grid min-h-[420px] grid-cols-1 md:grid-cols-4">
          <div className="border-b border-slate-800 bg-slate-950/60 p-2 md:border-b-0 md:border-r">
            {files.map((file) => {
              const active = file.path === selectedPath;
              return (
                <button
                  key={file.path}
                  onClick={() => setSelectedPath(file.path)}
                  className={`flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left text-xs transition ${
                    active
                      ? "bg-indigo-600/20 font-medium text-indigo-200"
                      : "text-slate-300 hover:bg-slate-800/70"
                  }`}
                >
                  <span className="flex items-center gap-2 truncate">
                    <FileCode2 className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                    <span className="truncate">{file.path}</span>
                  </span>
                  <span className="ml-2 shrink-0 text-[10px] text-slate-500">{file.size}B</span>
                </button>
              );
            })}
          </div>

          <div className="flex flex-col md:col-span-3">
            <div className="flex items-center justify-between border-b border-slate-800 bg-slate-900/90 px-4 py-2">
              <span className="font-mono text-xs text-slate-300">{activeFile?.path}</span>
              <button
                onClick={handleCopy}
                className="inline-flex items-center gap-1 rounded border border-slate-700 px-2 py-1 text-[11px] text-slate-300 hover:bg-slate-800"
              >
                {copied ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
                {copied ? "Copied" : "Copy"}
              </button>
            </div>
            <pre className="max-h-[480px] flex-1 overflow-auto bg-slate-950 p-4 font-mono text-xs leading-relaxed text-slate-200">
              <code>{activeFile?.content}</code>
            </pre>
          </div>
        </div>
      )}
    </div>
  );
};
