"""Background run manager tracking live status, events, and persisted artifacts."""

from __future__ import annotations

import logging
import threading
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import Settings, get_settings
from crew.artifacts import RunArtifactStore
from crew.orchestrator import SoftwareEngineeringOrchestrator

logger = logging.getLogger(__name__)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


OrchestratorFactory = Callable[[Callable[[str, dict[str, Any]], None]], SoftwareEngineeringOrchestrator]


class RunManager:
    """Starts CrewAI runs on background threads and serves live + persisted run state."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        artifact_store: RunArtifactStore | None = None,
        orchestrator_factory: OrchestratorFactory | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.artifact_store = artifact_store or RunArtifactStore(self.settings.runs_path)
        self._orchestrator_factory = orchestrator_factory
        self._lock = threading.Lock()
        self._active_threads: dict[str, threading.Thread] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._pause_events: dict[str, threading.Event] = {}
        self._live_status: dict[str, dict[str, Any]] = {}

    def _build_orchestrator(
        self,
        on_event: Callable[[str, dict[str, Any]], None],
        cancel_event: threading.Event | None = None,
        pause_event: threading.Event | None = None,
    ) -> SoftwareEngineeringOrchestrator:
        if self._orchestrator_factory is not None:
            try:
                return self._orchestrator_factory(on_event, cancel_event, pause_event)  # type: ignore[call-arg]
            except TypeError:
                try:
                    return self._orchestrator_factory(on_event, cancel_event)  # type: ignore[call-arg]
                except TypeError:
                    return self._orchestrator_factory(on_event)
        return SoftwareEngineeringOrchestrator(
            settings=self.settings,
            artifact_store=self.artifact_store,
            on_event=on_event,
            cancel_event=cancel_event,
            pause_event=pause_event,
        )

    def _launch_worker(
        self,
        *,
        run_id: str,
        initial: dict[str, Any],
        prompt: str,
        project_name: str,
        target_language: str,
        target_framework: str,
        max_retries: int,
        resume: bool = False,
        initial_steps: list[dict[str, Any]] | None = None,
        initial_graph_commits: dict[str, int] | None = None,
        initial_duration_seconds: float = 0.0,
    ) -> None:
        cancel_event = threading.Event()
        pause_event = threading.Event()

        def _on_event(event_type: str, payload: dict[str, Any]) -> None:
            with self._lock:
                state = self._live_status.setdefault(run_id, {"run_id": run_id})
                state["last_event"] = event_type
                state["last_event_at"] = _utc_now()
                if event_type in {"run_started", "run_resumed"}:
                    state["status"] = "running"
                elif event_type == "run_paused":
                    state["status"] = "paused"
                elif event_type == "run_finished":
                    state["status"] = payload.get("status", "completed")
                    state["passed"] = payload.get("passed", False)
                    state["metrics"] = payload.get("metrics", {})

        def _worker() -> None:
            try:
                orchestrator = self._build_orchestrator(_on_event, cancel_event, pause_event)
                result = orchestrator.run(
                    prompt,
                    run_id=run_id,
                    project_name=project_name,
                    target_language=target_language,
                    target_framework=target_framework,
                    max_retries=max_retries,
                    resume=resume,
                    initial_steps=initial_steps,
                    initial_graph_commits=initial_graph_commits,
                    initial_duration_seconds=initial_duration_seconds,
                )
                with self._lock:
                    self._live_status[run_id] = result.model_dump()
            except Exception as exc:
                logger.exception("Background run %s crashed", run_id)
                error_meta = {
                    **initial,
                    "status": "error",
                    "error": str(exc),
                    "finished_at": _utc_now(),
                }
                self.artifact_store.save_metadata(run_id, error_meta)
                self.artifact_store.append_event(
                    run_id, "run_finished", {"status": "error", "error": str(exc)}
                )
                with self._lock:
                    self._live_status[run_id] = error_meta
            finally:
                with self._lock:
                    self._active_threads.pop(run_id, None)
                    self._cancel_events.pop(run_id, None)
                    self._pause_events.pop(run_id, None)

        thread = threading.Thread(target=_worker, name=f"mas-run-{run_id}", daemon=True)
        with self._lock:
            self._cancel_events[run_id] = cancel_event
            self._pause_events[run_id] = pause_event
            self._active_threads[run_id] = thread
        thread.start()

    def start_run(
        self,
        *,
        prompt: str,
        project_name: str = "generated-service",
        target_language: str = "python",
        target_framework: str = "fastapi",
        max_retries: int | None = None,
    ) -> dict[str, Any]:
        """Queue a new run on a background daemon thread and return immediately."""
        run_id = f"run-{uuid.uuid4().hex[:10]}"
        retries = max_retries if max_retries is not None else self.settings.max_qa_retries
        initial = {
            "run_id": run_id,
            "status": "pending",
            "prompt": prompt,
            "project_name": project_name,
            "target_language": target_language,
            "target_framework": target_framework,
            "started_at": _utc_now(),
            "finished_at": "",
            "duration_seconds": 0.0,
            "iterations": 0,
            "max_retries": retries,
            "passed": False,
            "error": "",
            "steps": [],
            "generated_files": [],
            "graph_commits": {"nodes": 0, "edges": 0},
            "metrics": {},
        }
        self.artifact_store.save_metadata(run_id, initial)
        with self._lock:
            self._live_status[run_id] = initial

        self._launch_worker(
            run_id=run_id,
            initial=initial,
            prompt=prompt,
            project_name=project_name,
            target_language=target_language,
            target_framework=target_framework,
            max_retries=retries,
        )
        return initial

    def pause_run(self, run_id: str) -> dict[str, Any]:
        """Request cooperative pause after the current agent step finishes."""
        disk = self.artifact_store.load_metadata(run_id)
        if disk is None:
            raise FileNotFoundError(f"Run '{run_id}' not found.")

        with self._lock:
            thread = self._active_threads.get(run_id)
            pause_event = self._pause_events.get(run_id)
            is_alive = thread is not None and thread.is_alive()

        if is_alive and pause_event is not None:
            if disk.get("status") == "paused":
                return {"run_id": run_id, "status": "paused"}
            if disk.get("status") in {"stopping", "stopped", "completed", "failed_qa", "error"}:
                raise RuntimeError(f"Cannot pause run in status '{disk.get('status')}'.")
            pause_event.set()
            disk["status"] = "pausing"
            self.artifact_store.save_metadata(run_id, disk)
            with self._lock:
                self._live_status[run_id] = {**disk}
            self.artifact_store.append_event(
                run_id,
                "pause_requested",
                {"message": "Pause requested — pausing cleanly after the current agent step finishes."},
            )
            return {"run_id": run_id, "status": "pausing"}

        raise RuntimeError(f"Run '{run_id}' is not active (status='{disk.get('status')}').")

    def stop_run(self, run_id: str) -> dict[str, Any]:
        """Request cooperative cancellation for an active (or paused) run."""
        disk = self.artifact_store.load_metadata(run_id)
        if disk is None:
            raise FileNotFoundError(f"Run '{run_id}' not found.")

        with self._lock:
            thread = self._active_threads.get(run_id)
            cancel_event = self._cancel_events.get(run_id)
            pause_event = self._pause_events.get(run_id)
            is_alive = thread is not None and thread.is_alive()

        if is_alive and cancel_event is not None:
            cancel_event.set()
            if pause_event is not None:
                pause_event.clear()  # wake up immediately if waiting in pause loop
            disk["status"] = "stopping"
            self.artifact_store.save_metadata(run_id, disk)
            with self._lock:
                self._live_status[run_id] = {**disk}
            self.artifact_store.append_event(
                run_id,
                "stop_requested",
                {"message": "Stop requested — halting cleanly after the current agent step finishes."},
            )
            return {"run_id": run_id, "status": "stopping"}

        if disk.get("status") in {"pending", "running", "pausing", "paused", "stopping"}:
            disk["status"] = "stopped"
            disk["error"] = "Stopped by user."
            disk["finished_at"] = _utc_now()
            self.artifact_store.save_metadata(run_id, disk)
            self.artifact_store.append_event(
                run_id,
                "run_finished",
                {"status": "stopped", "message": "Run marked stopped."},
            )
            return {"run_id": run_id, "status": "stopped"}

        raise RuntimeError(f"Run '{run_id}' is not active (status='{disk.get('status')}').")

    def resume_run(self, run_id: str) -> dict[str, Any]:
        """Resume a paused run immediately, or resume a stopped/failed run from checkpoint."""
        disk = self.artifact_store.load_metadata(run_id)
        if disk is None:
            raise FileNotFoundError(f"Run '{run_id}' not found.")

        with self._lock:
            thread = self._active_threads.get(run_id)
            pause_event = self._pause_events.get(run_id)
            is_alive = thread is not None and thread.is_alive()

        if is_alive:
            if pause_event is not None and pause_event.is_set():
                pause_event.clear()
                disk["status"] = "running"
                self.artifact_store.save_metadata(run_id, disk)
                with self._lock:
                    self._live_status[run_id] = {**disk}
                return disk
            raise RuntimeError(f"Run '{run_id}' is already running.")

        if disk.get("status") == "completed":
            raise RuntimeError(f"Run '{run_id}' already completed. Use Rebuild to run it again.")

        prompt = str(disk.get("prompt", ""))
        project_name = str(disk.get("project_name", "generated-service"))
        target_language = str(disk.get("target_language", "python"))
        target_framework = str(disk.get("target_framework", "fastapi"))
        max_retries = int(disk.get("max_retries") or self.settings.max_qa_retries)
        prior_steps = list(disk.get("steps") or [])
        prior_commits = dict(disk.get("graph_commits") or {"nodes": 0, "edges": 0})
        prior_duration = float(disk.get("duration_seconds") or 0.0)

        resumed = {
            **disk,
            "status": "running",
            "error": "",
            "finished_at": "",
        }
        self.artifact_store.save_metadata(run_id, resumed)
        with self._lock:
            self._live_status[run_id] = resumed

        self._launch_worker(
            run_id=run_id,
            initial=resumed,
            prompt=prompt,
            project_name=project_name,
            target_language=target_language,
            target_framework=target_framework,
            max_retries=max_retries,
            resume=True,
            initial_steps=prior_steps,
            initial_graph_commits=prior_commits,
            initial_duration_seconds=prior_duration,
        )
        return resumed

    def rebuild_run(self, run_id: str) -> dict[str, Any]:
        """Start a brand-new run using the exact parameters of an existing run."""
        disk = self.artifact_store.load_metadata(run_id)
        if disk is None:
            raise FileNotFoundError(f"Run '{run_id}' not found.")
        return self.start_run(
            prompt=str(disk.get("prompt", "")),
            project_name=str(disk.get("project_name", "generated-service")),
            target_language=str(disk.get("target_language", "python")),
            target_framework=str(disk.get("target_framework", "fastapi")),
            max_retries=int(disk.get("max_retries") or self.settings.max_qa_retries),
        )

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        """Load persisted metadata (enriched with latest in-memory status if active)."""
        disk = self.artifact_store.load_metadata(run_id)
        with self._lock:
            live = self._live_status.get(run_id)
        if disk is not None:
            return disk
        return dict(live) if live is not None else None

    def list_runs(self) -> list[dict[str, Any]]:
        """List all runs stored on disk, newest first."""
        return self.artifact_store.list_runs()

    def get_events(self, run_id: str) -> list[dict[str, Any]]:
        return self.artifact_store.read_events(run_id)

    def get_artifacts(self, run_id: str) -> list[dict[str, Any]]:
        return self.artifact_store.list_workspace_files(run_id)

    def create_zip(self, run_id: str) -> Path:
        return self.artifact_store.create_run_zip(run_id)

    def delete_run(self, run_id: str) -> bool:
        """Delete a finished run from memory and disk."""
        with self._lock:
            thread = self._active_threads.get(run_id)
            if thread is not None and thread.is_alive():
                raise RuntimeError(f"Run '{run_id}' is currently active and cannot be deleted.")
            self._active_threads.pop(run_id, None)
            had_live = self._live_status.pop(run_id, None) is not None
        deleted_disk = self.artifact_store.delete_run(run_id)
        return deleted_disk or had_live

    def clear_history(self) -> dict[str, int]:
        """Delete all non-active runs from memory and disk."""
        with self._lock:
            active_ids = set(self._active_threads.keys())
        deleted = 0
        skipped = 0
        for row in self.artifact_store.list_runs():
            rid = str(row.get("run_id", "")).strip()
            if not rid:
                continue
            if rid in active_ids:
                skipped += 1
                continue
            if self.artifact_store.delete_run(rid):
                deleted += 1
            with self._lock:
                self._live_status.pop(rid, None)
        return {"deleted": deleted, "skipped_active": skipped}

    def mark_orphaned_runs_failed(self) -> int:
        """Mark persisted pending/running runs with no live thread as errored after restart."""
        updated = 0
        with self._lock:
            active_ids = set(self._active_threads.keys())
        for row in self.artifact_store.list_runs():
            rid = str(row.get("run_id", "")).strip()
            status = str(row.get("status", ""))
            if not rid or rid in active_ids or status not in {"pending", "running", "pausing", "paused", "stopping"}:
                continue
            error_msg = "Server restarted while this run was in progress."
            row["status"] = "error"
            row["error"] = error_msg
            row["finished_at"] = _utc_now()
            steps = row.get("steps")
            if isinstance(steps, list):
                for step in steps:
                    if isinstance(step, dict) and step.get("status") == "running":
                        step["status"] = "failed"
                        step["error"] = error_msg
                        step["finished_at"] = _utc_now()
            self.artifact_store.save_metadata(rid, row)
            self.artifact_store.append_event(
                rid, "run_finished", {"status": "error", "error": error_msg}
            )
            updated += 1
        return updated

    def is_terminal(self, status: str) -> bool:
        return status in {"completed", "failed_qa", "error", "stopped"}
