"""Per-run artifact storage, structured event logging, and ZIP export."""

from __future__ import annotations

import json
import os
import shutil
import threading
import zipfile
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agents.schemas import GeneratedFile
from app.config import get_settings
from sandbox.runner import materialize_files


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class RunArtifactStore:
    """Persists run metadata, agent JSON outputs, event logs, and workspace files."""

    def __init__(self, base_dir: Path | str | None = None) -> None:
        self.base_dir = Path(base_dir).resolve() if base_dir else get_settings().runs_path
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _resolve_run_dir(self, run_id: str) -> Path:
        """Resolve a run directory without creating it, rejecting path traversal."""
        raw = run_id.strip()
        if not raw or "/" in raw or "\\" in raw or raw in {".", ".."} or ".." in raw:
            raise ValueError(f"Invalid run_id: '{run_id}'")
        base_resolved = self.base_dir.resolve()
        target = (base_resolved / raw).resolve()
        if target.parent != base_resolved:
            raise ValueError(f"Unsafe run_id path: '{run_id}'")
        return target

    def run_dir(self, run_id: str) -> Path:
        path = self._resolve_run_dir(run_id)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def workspace_dir(self, run_id: str) -> Path:
        path = self.run_dir(run_id) / "workspace"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _atomic_write_json(self, path: Path, payload: Any) -> Path:
        tmp_path = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        data = json.dumps(payload, indent=2, ensure_ascii=False, default=str)
        tmp_path.write_text(data, encoding="utf-8")
        os.replace(tmp_path, path)
        return path

    def save_metadata(self, run_id: str, metadata: dict[str, Any]) -> Path:
        path = self.run_dir(run_id) / "metadata.json"
        return self._atomic_write_json(path, metadata)

    def load_metadata(self, run_id: str) -> dict[str, Any] | None:
        path = self._resolve_run_dir(run_id) / "metadata.json"
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def list_runs(self) -> list[dict[str, Any]]:
        runs: list[dict[str, Any]] = []
        for entry in sorted(self.base_dir.iterdir(), reverse=True):
            if not entry.is_dir():
                continue
            meta_file = entry / "metadata.json"
            if meta_file.is_file():
                try:
                    runs.append(json.loads(meta_file.read_text(encoding="utf-8")))
                except json.JSONDecodeError:
                    continue
        return runs

    def save_json(self, run_id: str, filename: str, payload: Any) -> Path:
        path = self.run_dir(run_id) / filename
        return self._atomic_write_json(path, payload)

    def load_json(self, run_id: str, filename: str) -> Any | None:
        path = self._resolve_run_dir(run_id) / filename
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def append_event(self, run_id: str, event_type: str, payload: dict[str, Any]) -> None:
        log_path = self.run_dir(run_id) / "events.jsonl"
        entry = {"timestamp": _utc_now(), "event": event_type, **payload}
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")

    def read_events(self, run_id: str) -> list[dict[str, Any]]:
        log_path = self._resolve_run_dir(run_id) / "events.jsonl"
        if not log_path.is_file():
            return []
        events: list[dict[str, Any]] = []
        for line in log_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                events.append(json.loads(line))
        return events

    def save_workspace_files(self, run_id: str, files: Sequence[GeneratedFile]) -> list[Path]:
        return materialize_files(self.workspace_dir(run_id), files)

    def list_workspace_files(self, run_id: str) -> list[dict[str, Any]]:
        ws = self._resolve_run_dir(run_id) / "workspace"
        if not ws.is_dir():
            return []
        items: list[dict[str, Any]] = []
        for path in sorted(ws.rglob("*")):
            if not path.is_file():
                continue
            rel = str(path.relative_to(ws)).replace("\\", "/")
            try:
                content = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                content = "<binary file>"
            items.append({"path": rel, "size": path.stat().st_size, "content": content})
        return items

    def delete_run(self, run_id: str) -> bool:
        """Delete a persisted run directory safely. Returns True if removed."""
        target = self._resolve_run_dir(run_id)
        if not target.is_dir():
            return False
        shutil.rmtree(target)
        return True

    def clear_runs(self) -> int:
        """Remove all persisted run directories containing metadata.json."""
        removed = 0
        for entry in list(self.base_dir.iterdir()):
            if not entry.is_dir():
                continue
            if (entry / "metadata.json").is_file():
                shutil.rmtree(entry)
                removed += 1
        return removed

    def create_run_zip(self, run_id: str) -> Path:
        """Package all generated workspace files and metadata.json into a ZIP archive."""
        rdir = self.run_dir(run_id)
        ws = self.workspace_dir(run_id)
        zip_path = rdir / f"{run_id}.zip"

        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for path in sorted(ws.rglob("*")):
                if path.is_file():
                    arcname = str(path.relative_to(ws)).replace("\\", "/")
                    zf.write(path, arcname=arcname)
            meta_file = rdir / "metadata.json"
            if meta_file.is_file():
                zf.write(meta_file, arcname="_run/metadata.json")
        return zip_path
